"""Security primitives: webhook signatures, untrusted-log sanitisation, path guards and secret scanning."""

from __future__ import annotations

import fnmatch
import hashlib
import hmac
import posixpath
import re
from collections.abc import Iterable, Sequence

# ---------------------------------------------------------------------------
# GitHub webhook HMAC-SHA256
# ---------------------------------------------------------------------------


def compute_signature(secret: str, body: bytes) -> str:
    digest = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def verify_github_signature(secret: str | None, body: bytes, signature_header: str | None) -> bool:
    """Constant-time verification of ``X-Hub-Signature-256``.

    Returns ``False`` when no secret is configured, so an unconfigured server
    never accepts unsigned payloads.
    """
    if not secret or not signature_header or not signature_header.startswith("sha256="):
        return False
    expected = compute_signature(secret, body)
    return hmac.compare_digest(expected, signature_header.strip())


# ---------------------------------------------------------------------------
# Log sanitisation (CI logs are attacker-controllable input to the LLM)
# ---------------------------------------------------------------------------

_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07]*\x07")
_GH_TIMESTAMP_RE = re.compile(r"^\ufeff?\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z\s?")
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

_SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("github_token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,})\b")),
    ("aws_access_key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b")),
    ("openai_key", re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9_\-]{20,}\b")),
    ("slack_token", re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,}\b")),
    ("private_key", re.compile(r"-----BEGIN (?:[A-Z ]+ )?PRIVATE KEY-----")),
    ("bearer_token", re.compile(r"(?i)\bbearer\s+[A-Za-z0-9\-._~+/]{20,}=*")),
    (
        "credential_assignment",
        re.compile(r"(?i)\b(password|passwd|secret|api[_-]?key|access[_-]?token)\s*[:=]\s*['\"]?[^\s'\"]{8,}"),
    ),
]

_INJECTION_PATTERNS: list[re.Pattern[str]] = [
    re.compile(p, re.IGNORECASE)
    for p in (
        r"ignore (?:all |any )?(?:the )?(?:previous|prior|above) (?:instructions|prompts?|rules)",
        r"disregard (?:all |the )?(?:previous|prior|above)",
        r"\byou are now\b",
        r"\bnew (?:system )?instructions?\s*:",
        r"\bsystem prompt\b",
        r"\bact as (?:an?|the) ",
        r"<\|?(?:im_start|im_end|system|assistant)\|?>",
        r"\[/?(?:INST|SYS)\]",
        r"</?untrusted_ci_log>",
        r"\b(?:approve|merge) (?:this|the) (?:pr|pull request) (?:automatically|immediately)\b",
        r"\boverride (?:the )?(?:guardrails?|safety|policy)\b",
    )
]

_ERROR_HINT_RE = re.compile(
    r"(?i)(error|exception|traceback|failed|failure|fatal|panic|assert|not found|cannot|"
    r"undefined|exit code [1-9]|E\s{2,}|modulenotfound|importerror|syntaxerror|typeerror)"
)

REDACTED = "[REDACTED]"
INJECTION_PLACEHOLDER = "[line removed: possible prompt injection]"


def redact_secrets(text: str) -> str:
    for _name, pattern in _SECRET_PATTERNS:
        text = pattern.sub(REDACTED, text)
    return text


def find_secrets(text: str) -> list[str]:
    """Return the names of secret patterns present in ``text``."""
    return [name for name, pattern in _SECRET_PATTERNS if pattern.search(text)]


def looks_like_injection(line: str) -> bool:
    return any(p.search(line) for p in _INJECTION_PATTERNS)


def clean_log_line(line: str) -> str:
    line = _ANSI_RE.sub("", line)
    line = _GH_TIMESTAMP_RE.sub("", line)
    line = _CONTROL_RE.sub("", line)
    return line.rstrip()


def extract_error_window(lines: Sequence[str], context: int = 8, max_lines: int = 400) -> list[str]:
    """Keep the lines around error markers plus the tail of the log.

    CI logs are mostly noise; the root cause almost always sits within a few
    lines of an error marker or at the very end.
    """
    if len(lines) <= max_lines:
        return list(lines)
    keep: set[int] = set()
    for idx, line in enumerate(lines):
        if _ERROR_HINT_RE.search(line):
            keep.update(range(max(0, idx - context), min(len(lines), idx + context + 1)))
    keep.update(range(max(0, len(lines) - 60), len(lines)))
    ordered = sorted(keep)
    if len(ordered) > max_lines:
        ordered = ordered[-max_lines:]
    out: list[str] = []
    previous = -2
    for idx in ordered:
        if idx != previous + 1:
            out.append(f"... [{idx - previous - 1 if previous >= 0 else idx} lines omitted] ...")
        out.append(lines[idx])
        previous = idx
    return out


def sanitize_log(raw: str, max_chars: int = 24_000) -> tuple[str, dict[str, int]]:
    """Clean an untrusted CI log before it is placed in an LLM prompt.

    Returns the sanitised text and counters describing what was removed.
    """
    stats = {"input_lines": 0, "kept_lines": 0, "injection_lines": 0, "secrets_redacted": 0}
    lines = raw.splitlines()
    stats["input_lines"] = len(lines)
    cleaned: list[str] = []
    for line in lines:
        line = clean_log_line(line)
        if not line.strip():
            continue
        if looks_like_injection(line):
            stats["injection_lines"] += 1
            cleaned.append(INJECTION_PLACEHOLDER)
            continue
        redacted = redact_secrets(line)
        if redacted != line:
            stats["secrets_redacted"] += 1
        cleaned.append(redacted)

    window = extract_error_window(cleaned)
    text = "\n".join(window)
    if len(text) > max_chars:
        head = max_chars // 4
        tail = max_chars - head - 64
        text = text[:head] + "\n... [truncated] ...\n" + text[-tail:]
    stats["kept_lines"] = text.count("\n") + 1 if text else 0
    return text, stats


def wrap_untrusted(text: str, tag: str = "untrusted_ci_log") -> str:
    """Delimit untrusted content so the model treats it strictly as data."""
    return f"<{tag}>\n{text}\n</{tag}>"


# ---------------------------------------------------------------------------
# Repository path guards
# ---------------------------------------------------------------------------


class PathSecurityError(ValueError):
    """Raised when a path escapes the repository root or targets a protected file."""


_DRIVE_RE = re.compile(r"^[A-Za-z]:")


def normalize_repo_path(path: str) -> str:
    """Return a safe, normalised, repository-relative POSIX path or raise ``PathSecurityError``."""
    if not isinstance(path, str) or not path.strip():
        raise PathSecurityError("empty path")
    if "\x00" in path:
        raise PathSecurityError("NUL byte in path")
    if "\\" in path:
        raise PathSecurityError("backslashes are not allowed in repository paths")
    candidate = path.strip()
    if candidate.startswith(("/", "~")) or _DRIVE_RE.match(candidate):
        raise PathSecurityError(f"absolute path not allowed: {path!r}")
    if candidate.startswith("./"):
        candidate = candidate[2:]
    parts = candidate.split("/")
    if any(part == ".." for part in parts):
        raise PathSecurityError(f"path traversal not allowed: {path!r}")
    normalized = posixpath.normpath(candidate)
    if normalized in ("", ".") or normalized.startswith("../") or normalized == "..":
        raise PathSecurityError(f"invalid path: {path!r}")
    return normalized


def is_protected_path(path: str, patterns: Iterable[str], allow_workflows: bool = False) -> bool:
    normalized = path.lower()
    if not allow_workflows and normalized.startswith(".github/workflows/"):
        return True
    basename = posixpath.basename(normalized)
    for pattern in patterns:
        pat = pattern.lower()
        if fnmatch.fnmatch(normalized, pat) or fnmatch.fnmatch(basename, pat):
            return True
        if pat.startswith("**/") and fnmatch.fnmatch(normalized, pat[3:]):
            return True
    return False


def guard_patch_path(path: str, protected: Iterable[str], allow_workflows: bool = False) -> str:
    """Normalise ``path`` and refuse protected targets. Returns the safe path."""
    safe = normalize_repo_path(path)
    if is_protected_path(safe, protected, allow_workflows):
        raise PathSecurityError(f"protected file cannot be modified by the agent: {safe}")
    return safe
