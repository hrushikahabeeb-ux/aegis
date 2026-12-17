"""Static validation of agent patches before a human ever sees them.

Checks: path safety and protected files, size and surgical-change limits,
syntax per file type (Python, YAML, JSON, TOML, Dockerfile, requirements),
Dockerfile multi-stage semantics, and secrets introduced by added lines.
Also builds the unified diff and the dashboard's ``DiffLine`` list.
"""

from __future__ import annotations

import ast
import difflib
import json
import posixpath
import re
import tomllib
from collections.abc import Iterable

import yaml

from app.schemas import DiffLine, ValidationCheck, ValidationResult
from app.security import PathSecurityError, find_secrets, guard_patch_path

DOCKERFILE_INSTRUCTIONS = {
    "FROM", "RUN", "CMD", "LABEL", "MAINTAINER", "EXPOSE", "ENV", "ADD", "COPY", "ENTRYPOINT",
    "VOLUME", "USER", "WORKDIR", "ARG", "ONBUILD", "STOPSIGNAL", "HEALTHCHECK", "SHELL",
}
_REQ_OPTION_RE = re.compile(r"^--?[a-zA-Z][\w-]*(?:[ =]\S+)?\s*\\?\s*$")
_REQ_LINE_RE = re.compile(
    r"^(?:"
    r"[A-Za-z0-9][A-Za-z0-9._-]*(?:\[[A-Za-z0-9_,.\- ]+\])?\s*(?:(?:==|>=|<=|~=|!=|>|<|===)\s*[^\s;\\]+\s*,?\s*)*"
    r"(?:;[^\\]*)?|[a-z+]+://\S+|\.?\.?/\S+)\s*\\?\s*$"
)
_HASH_LINE_RE = re.compile(r"^--hash=(?:sha256|sha384|sha512):[0-9a-f]{64,128}\s*\\?\s*$")

LANGUAGE_BY_EXT = {
    ".py": "python", ".yml": "yaml", ".yaml": "yaml", ".json": "json", ".toml": "toml",
    ".txt": "text", ".cfg": "ini", ".ini": "ini", ".sh": "shell", ".js": "javascript",
    ".ts": "typescript", ".tsx": "typescript", ".md": "markdown",
}


def detect_language(path: str) -> str:
    base = posixpath.basename(path).lower()
    if base == "dockerfile" or base.startswith("dockerfile.") or base.endswith(".dockerfile"):
        return "dockerfile"
    if base.startswith("requirements") and base.endswith((".txt", ".in")):
        return "requirements"
    return LANGUAGE_BY_EXT.get(posixpath.splitext(base)[1], "text")


# ---------------------------------------------------------------------------
# Diff helpers
# ---------------------------------------------------------------------------


def build_unified_diff(path: str, original: str, new: str, context: int = 3) -> str:
    diff = difflib.unified_diff(
        original.splitlines(keepends=True),
        new.splitlines(keepends=True),
        fromfile=f"a/{path}",
        tofile=f"b/{path}",
        n=context,
    )
    out = []
    for line in diff:
        out.append(line if line.endswith("\n") else line + "\n\\ No newline at end of file\n")
    return "".join(out)


_HUNK_RE = re.compile(r"^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@(.*)$")


def diff_to_lines(unified: str) -> tuple[list[DiffLine], int, int]:
    """Convert a unified diff into the dashboard's ``DiffLine`` list plus add/del counts."""
    lines: list[DiffLine] = []
    additions = deletions = 0
    old_no = new_no = 0
    for raw in unified.splitlines():
        if raw.startswith(("--- ", "+++ ", "\\ No newline")):
            continue
        match = _HUNK_RE.match(raw)
        if match:
            old_no, new_no = int(match.group(1)), int(match.group(2))
            lines.append(DiffLine(kind="hunk", text=raw))
        elif raw.startswith("+"):
            lines.append(DiffLine(kind="add", newNo=new_no, text=raw[1:]))
            new_no += 1
            additions += 1
        elif raw.startswith("-"):
            lines.append(DiffLine(kind="del", oldNo=old_no, text=raw[1:]))
            old_no += 1
            deletions += 1
        else:
            lines.append(DiffLine(kind="ctx", oldNo=old_no, newNo=new_no, text=raw[1:] if raw else ""))
            old_no += 1
            new_no += 1
    return lines, additions, deletions


# ---------------------------------------------------------------------------
# Syntax checks
# ---------------------------------------------------------------------------


def check_python(content: str) -> ValidationCheck:
    try:
        ast.parse(content)
        return ValidationCheck(name="python_syntax", ok=True, detail="ast.parse succeeded")
    except SyntaxError as exc:
        return ValidationCheck(
            name="python_syntax", ok=False, detail=f"SyntaxError line {exc.lineno}: {exc.msg}"
        )


def check_yaml(content: str, path: str) -> ValidationCheck:
    try:
        docs = list(yaml.safe_load_all(content))
    except yaml.YAMLError as exc:
        return ValidationCheck(name="yaml_syntax", ok=False, detail=str(exc).splitlines()[0])
    if path.startswith(".github/workflows/"):
        doc = docs[0] if docs else None
        if not isinstance(doc, dict) or "jobs" not in doc:
            return ValidationCheck(name="workflow_schema", ok=False, detail="workflow has no 'jobs' mapping")
        # PyYAML parses the bare key ``on`` as boolean True.
        if "on" not in doc and True not in doc:
            return ValidationCheck(name="workflow_schema", ok=False, detail="workflow has no 'on' trigger")
    return ValidationCheck(name="yaml_syntax", ok=True, detail="yaml.safe_load succeeded")


def check_json(content: str) -> ValidationCheck:
    try:
        json.loads(content)
        return ValidationCheck(name="json_syntax", ok=True, detail="valid JSON")
    except json.JSONDecodeError as exc:
        return ValidationCheck(name="json_syntax", ok=False, detail=f"line {exc.lineno}: {exc.msg}")


def check_toml(content: str) -> ValidationCheck:
    try:
        tomllib.loads(content)
        return ValidationCheck(name="toml_syntax", ok=True, detail="valid TOML")
    except tomllib.TOMLDecodeError as exc:
        return ValidationCheck(name="toml_syntax", ok=False, detail=str(exc))


def _dockerfile_instructions(content: str) -> list[tuple[int, str, str]]:
    """Return ``(line_no, INSTRUCTION, args)`` with continuation lines joined."""
    result: list[tuple[int, str, str]] = []
    buffer = ""
    start = 0
    in_heredoc: str | None = None
    for idx, raw in enumerate(content.splitlines(), start=1):
        if in_heredoc is not None:
            if raw.strip() == in_heredoc:
                in_heredoc = None
            continue
        line = raw.rstrip()
        stripped = line.strip()
        if not buffer and (not stripped or stripped.startswith("#")):
            continue
        if buffer and stripped.startswith("#"):
            continue
        if not buffer:
            start = idx
        if line.endswith("\\"):
            buffer += line[:-1] + " "
            continue
        buffer += line
        parts = buffer.strip().split(None, 1)
        heredoc = re.search(r"<<-?\s*['\"]?([A-Za-z_][A-Za-z0-9_]*)['\"]?", buffer)
        if heredoc:
            in_heredoc = heredoc.group(1)
        result.append((start, parts[0].upper(), parts[1] if len(parts) > 1 else ""))
        buffer = ""
    if buffer:
        parts = buffer.strip().split(None, 1)
        result.append((start, parts[0].upper(), parts[1] if len(parts) > 1 else ""))
    return result


def check_dockerfile(content: str) -> list[ValidationCheck]:
    checks: list[ValidationCheck] = []
    instructions = _dockerfile_instructions(content)
    unknown = [(n, ins) for n, ins, _ in instructions if ins not in DOCKERFILE_INSTRUCTIONS]
    if unknown:
        n, ins = unknown[0]
        checks.append(ValidationCheck(name="dockerfile_syntax", ok=False, detail=f"line {n}: unknown instruction {ins}"))
        return checks
    non_arg = [ins for _, ins, _ in instructions if ins != "ARG"]
    if not non_arg or non_arg[0] != "FROM":
        checks.append(ValidationCheck(name="dockerfile_syntax", ok=False, detail="first instruction must be FROM"))
        return checks
    checks.append(ValidationCheck(name="dockerfile_syntax", ok=True, detail=f"{len(instructions)} instructions parsed"))

    # Multi-stage semantics: COPY --from must reference a defined earlier stage, and
    # absolute sources should live under that stage's WORKDIR (catches stale paths).
    stages: dict[str, dict[str, object]] = {}
    order: list[str] = []
    current: str | None = None
    problems: list[str] = []
    warnings: list[str] = []
    for line_no, ins, args in instructions:
        if ins == "FROM":
            match = re.search(r"\bAS\s+([A-Za-z0-9_.-]+)", args, re.IGNORECASE)
            current = match.group(1).lower() if match else str(len(order))
            stages[current] = {"workdirs": [], "line": line_no}
            order.append(current)
        elif ins == "WORKDIR" and current is not None:
            workdir = args.strip().strip("\"'")
            wds = stages[current]["workdirs"]
            assert isinstance(wds, list)
            wds.append(workdir if workdir.startswith("/") else posixpath.join(wds[-1] if wds else "/", workdir))
        elif ins in ("COPY", "ADD"):
            match = re.search(r"--from=([^\s]+)", args)
            if not match:
                continue
            ref = match.group(1).lower()
            if ref not in stages:
                if ref.isdigit() or ref in order:
                    problems.append(f"line {line_no}: COPY --from={ref} references a later or unknown stage")
                elif "/" not in ref and ":" not in ref:
                    problems.append(f"line {line_no}: COPY --from={ref} is not a defined stage")
                continue
            tokens = [t for t in args.split() if not t.startswith("--")]
            if len(tokens) < 2:
                continue
            source = tokens[0].strip("\"'")
            workdirs = stages[ref]["workdirs"]
            assert isinstance(workdirs, list)
            if source.startswith("/") and workdirs:
                final_wd = workdirs[-1].rstrip("/")
                app_like = any(seg in source for seg in (".venv", "node_modules", "dist", "build", "site-packages"))
                if app_like and not source.startswith(final_wd + "/"):
                    warnings.append(
                        f"line {line_no}: COPY --from={ref} source {source} is outside that stage's WORKDIR {final_wd}"
                    )
    if problems:
        checks.append(ValidationCheck(name="dockerfile_stages", ok=False, detail="; ".join(problems)))
    else:
        checks.append(ValidationCheck(name="dockerfile_stages", ok=True, detail=f"{len(order)} stage(s) resolved"))
    if warnings:
        checks.append(
            ValidationCheck(name="dockerfile_copy_paths", ok=False, severity="warning", detail="; ".join(warnings))
        )
    else:
        checks.append(ValidationCheck(name="dockerfile_copy_paths", ok=True, severity="warning", detail="COPY sources consistent"))
    return checks


def check_requirements(content: str) -> ValidationCheck:
    for idx, raw in enumerate(content.splitlines(), start=1):
        line = raw.split(" #", 1)[0].strip() if not raw.lstrip().startswith("#") else ""
        if not line:
            continue
        if _HASH_LINE_RE.match(line) or _REQ_OPTION_RE.match(line) or _REQ_LINE_RE.match(line):
            continue
        return ValidationCheck(name="requirements_syntax", ok=False, detail=f"line {idx}: cannot parse {line!r}")
    return ValidationCheck(name="requirements_syntax", ok=True, detail="all requirement lines parse")


def syntax_checks(path: str, content: str) -> list[ValidationCheck]:
    language = detect_language(path)
    if language == "python":
        return [check_python(content)]
    if language == "yaml":
        return [check_yaml(content, path)]
    if language == "json":
        return [check_json(content)]
    if language == "toml":
        return [check_toml(content)]
    if language == "dockerfile":
        return check_dockerfile(content)
    if language == "requirements":
        return [check_requirements(content)]
    return [ValidationCheck(name="syntax", ok=True, severity="info", detail=f"no parser for {language}; skipped")]


# ---------------------------------------------------------------------------
# Full patch validation
# ---------------------------------------------------------------------------


class PatchValidator:
    def __init__(
        self,
        protected_paths: Iterable[str],
        *,
        allow_workflow_patches: bool = False,
        max_file_bytes: int = 200_000,
        max_changed_lines: int = 60,
        max_change_ratio: float = 0.5,
    ) -> None:
        self.protected_paths = list(protected_paths)
        self.allow_workflow_patches = allow_workflow_patches
        self.max_file_bytes = max_file_bytes
        self.max_changed_lines = max_changed_lines
        self.max_change_ratio = max_change_ratio

    def validate(self, path: str, original: str, new: str) -> ValidationResult:
        checks: list[ValidationCheck] = []
        try:
            safe_path = guard_patch_path(path, self.protected_paths, self.allow_workflow_patches)
            checks.append(ValidationCheck(name="path_guard", ok=True, detail=f"{safe_path} is inside the repo and not protected"))
        except PathSecurityError as exc:
            checks.append(ValidationCheck(name="path_guard", ok=False, detail=str(exc)))
            return ValidationResult(ok=False, checks=checks)

        if new == original:
            checks.append(ValidationCheck(name="non_empty_change", ok=False, detail="patch does not change the file"))
            return ValidationResult(ok=False, checks=checks)
        size = len(new.encode("utf-8"))
        checks.append(
            ValidationCheck(
                name="size_limit", ok=size <= self.max_file_bytes, detail=f"{size} bytes (limit {self.max_file_bytes})"
            )
        )

        unified = build_unified_diff(safe_path, original, new)
        lines, additions, deletions = diff_to_lines(unified)
        changed = additions + deletions
        original_lines = max(1, original.count("\n") + 1)
        ratio = max(additions, deletions) / original_lines
        surgical = changed <= self.max_changed_lines and (ratio <= self.max_change_ratio or original_lines < 12)
        checks.append(
            ValidationCheck(
                name="surgical_scope",
                ok=surgical,
                detail=f"+{additions} -{deletions} lines ({ratio:.0%} of file; limits {self.max_changed_lines} lines, {self.max_change_ratio:.0%})",
            )
        )

        checks.extend(syntax_checks(safe_path, new))

        added_text = "\n".join(line.text for line in lines if line.kind == "add")
        leaked = find_secrets(added_text)
        checks.append(
            ValidationCheck(
                name="secrets_scan",
                ok=not leaked,
                detail="clean" if not leaked else f"added lines contain: {', '.join(sorted(set(leaked)))}",
            )
        )

        ok = all(c.ok for c in checks if c.severity == "error")
        return ValidationResult(
            ok=ok, checks=checks, unified_diff=unified, lines=lines, additions=additions, deletions=deletions
        )
