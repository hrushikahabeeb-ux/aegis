"""LangGraph nodes for the self-healing loop.

observe -> diagnose -> patch -> approval (interrupt) -> act -> verify, with
escalate as the exit for rejections, low confidence, failed validation,
failed actions and failed verification.

Every node has a simulation branch (deterministic fixtures, scenario pacing)
and a GitHub branch (real logs, real LLM, real PRs). Both report through the
same :class:`RunReporter`, so database rows and events are identical.
"""

from __future__ import annotations

import asyncio
import functools
import logging
import re
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
from typing import Any

from langgraph.errors import GraphBubbleUp
from langgraph.runtime import Runtime
from langgraph.types import interrupt

from app import catalog
from app.agent import prompts
from app.agent.state import AegisState, AgentContext, EscalationReason, Mode, Step
from app.schemas import (
    Diagnosis,
    HITLResume,
    LabelValue,
    LLMDiagnosis,
    LLMPatch,
    PatchProposal,
    RiskAssessment,
    RunStatus,
)
from app.security import PathSecurityError, guard_patch_path, normalize_repo_path, sanitize_log
from app.services.github_service import GitHubError
from app.services.llm_service import LLMError
from app.services.run_reporter import RunReporter
from app.services.validator_service import detect_language

logger = logging.getLogger(__name__)

NodeFn = Callable[[AegisState, Runtime[AgentContext]], Awaitable[dict[str, Any]]]


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def reporter_for(state: AegisState, ctx: AgentContext) -> RunReporter:
    simulated = state.get("mode") == Mode.SIMULATION
    return RunReporter(ctx.db, ctx.hub, state["run_id"], speed=state.get("speed", 1.0), paced=simulated)


def guarded(name: str) -> Callable[[NodeFn], NodeFn]:
    """Turn unexpected exceptions into an ``error`` escalation instead of a crashed graph."""

    def decorator(fn: NodeFn) -> NodeFn:
        @functools.wraps(fn)
        async def wrapper(state: AegisState, runtime: Runtime[AgentContext]) -> dict[str, Any]:
            try:
                return await fn(state, runtime)
            except GraphBubbleUp:
                raise
            except Exception as exc:
                logger.exception("node %s failed for run %s", name, state.get("run_id"))
                return {"escalation_reason": EscalationReason.ERROR.value, "error": f"{name}: {type(exc).__name__}: {exc}"}

        return wrapper

    return decorator


def _short(sha: str | None) -> str:
    return (sha or "")[:7]


def _risk_level(score: int) -> str:
    return "LOW" if score < 34 else "MEDIUM" if score < 67 else "HIGH"


def _classify_log_line(text: str) -> str:
    lowered = text.lower()
    if text.startswith("$ ") or text.startswith("##[group]run") or lowered.startswith("run "):
        return "cmd"
    if re.search(r"(error|failed|exception|traceback|fatal|exit code [1-9])", lowered):
        return "error"
    if "warn" in lowered:
        return "warn"
    if re.search(r"(passed|success|✓|done)", lowered):
        return "ok"
    return "dim"


_PATH_PATTERNS = [
    re.compile(r'File "(?P<path>[^"]+)", line (?P<line>\d+)'),
    re.compile(r"(?P<path>(?:[\w.\-]+/)*[\w.\-]+\.(?:py|js|ts|tsx|jsx|go|rb|java|kt|rs|yml|yaml|toml|cfg|json|txt|sh)):(?P<line>\d+)"),
    re.compile(r"\b(?P<path>(?:[\w.\-]+/)*Dockerfile[\w.\-]*):(?P<line>\d+)"),
]


def candidate_paths(log_text: str, changed: list[dict[str, Any]]) -> list[str]:
    """Repository-relative files mentioned in the log, best guesses first."""
    changed_names = [f["filename"] for f in changed if f.get("status") != "removed"]
    found: list[str] = []

    def add(path: str) -> None:
        if path not in found:
            found.append(path)

    for pattern in _PATH_PATTERNS:
        for match in pattern.finditer(log_text):
            raw = match.group("path")
            if "site-packages" in raw or raw.startswith("<"):
                continue
            parts = raw.strip("/").split("/")
            resolved = None
            for i in range(len(parts)):
                suffix = "/".join(parts[i:])
                hit = next((c for c in changed_names if c == suffix or c.endswith("/" + suffix)), None)
                if hit:
                    resolved = hit
                    break
            if resolved is None and "/work/" in raw:
                tail = raw.split("/work/", 1)[1].split("/", 2)
                resolved = tail[2] if len(tail) == 3 else None
            if resolved is None and not raw.startswith("/"):
                resolved = raw
            if resolved:
                try:
                    add(normalize_repo_path(resolved))
                except PathSecurityError:
                    continue
    for name in changed_names:
        add(name)
    return found


# ---------------------------------------------------------------------------
# observe
# ---------------------------------------------------------------------------


@guarded("observe")
async def observe_node(state: AegisState, runtime: Runtime[AgentContext]) -> dict[str, Any]:
    ctx = runtime.context
    rep = reporter_for(state, ctx)

    if state["mode"] == Mode.SIMULATION:
        sc = ctx.simulator.scenario(state["scenario_id"])
        fx = ctx.simulator.fixture(state["scenario_id"])
        await rep.stream_step(Step.WEBHOOK, sc["agentLogs"]["webhook"], sc["agentLatencyMs"]["webhook"])
        await rep.stream_step(Step.PARSE, sc["agentLogs"]["parse"], sc["agentLatencyMs"]["parse"])
        excerpt, stats = sanitize_log("\n".join(line["text"] for line in sc["failLog"]), ctx.settings.max_log_chars)
        return {
            "log_excerpt": excerpt,
            "log_stats": {**stats, "input_lines": sc["rawLogLines"]},
            "changed_files": [{"filename": f, "status": "modified"} for f in fx["changed_files"]],
        }

    gh = ctx.github
    if gh is None:
        return {"escalation_reason": EscalationReason.ERROR.value, "error": "GitHub integration is not configured"}
    repo, sha, gh_run = state["repo"], state["head_sha"], state["github_run_id"]
    job_name = state.get("failing_job") or "unknown"

    await rep.step_start(Step.WEBHOOK)
    await rep.step_log(Step.WEBHOOK, "tool", "POST /api/webhooks/github  event=workflow_run  action=completed")
    await rep.step_log(Step.WEBHOOK, "result", f"conclusion=failure  run_id={gh_run}  job={job_name}  sha={_short(sha)}")
    await rep.step_log(Step.WEBHOOK, "ok", "HMAC-SHA256 signature verified · graph state hydrated")
    await rep.step_done(Step.WEBHOOK)

    await rep.step_start(Step.PARSE)
    await rep.step_log(Step.PARSE, "tool", f'github.get_job_logs(run_id={gh_run}, job="{job_name}")')
    raw = ""
    try:
        if state.get("failed_job_id"):
            raw = await gh.get_job_logs(repo, state["failed_job_id"])
    except (GitHubError, Exception) as exc:  # noqa: BLE001 - fall back to the archive
        await rep.step_log(Step.PARSE, "warn", f"job log unavailable ({exc}); downloading run archive")
    if not raw:
        archive = await gh.download_run_logs_archive(repo, gh_run)
        wanted = [text for name, text in archive.items() if job_name.lower() in name.lower()]
        raw = "\n".join(wanted or archive.values())
    await rep.step_log(Step.PARSE, "result", f"{raw.count(chr(10)) + 1:,} lines · {len(raw.encode()) // 1024} KB")

    excerpt, stats = sanitize_log(raw, ctx.settings.max_log_chars)
    await rep.step_log(
        Step.PARSE, "think", f"Stripped ANSI and timestamps; kept {stats['kept_lines']:,} of {stats['input_lines']:,} lines around error markers"
    )
    if stats["injection_lines"]:
        await rep.step_log(Step.PARSE, "warn", f"Neutralised {stats['injection_lines']} log line(s) that looked like prompt injection")
    if stats["secrets_redacted"]:
        await rep.step_log(Step.PARSE, "warn", f"Redacted {stats['secrets_redacted']} line(s) containing credentials")

    tail = [line for line in excerpt.splitlines() if line.strip()][-40:]
    await rep.log_lines(
        state.get("failing_stage") or "build",
        [{"level": _classify_log_line(t), "text": t} for t in tail],
        total=stats["input_lines"],
    )

    changed: list[dict[str, Any]] = []
    parent = await gh.parent_sha(repo, sha)
    if parent:
        await rep.step_log(Step.PARSE, "tool", f'github.compare(base="{_short(parent)}", head="{_short(sha)}")')
        changed = await gh.compare(repo, parent, sha)
        names = ", ".join(f["filename"] for f in changed[:3])
        await rep.step_log(Step.PARSE, "result", f"{len(changed)} file(s) · {names}{' …' if len(changed) > 3 else ''}")
    await rep.step_done(Step.PARSE)
    return {"log_excerpt": excerpt, "log_stats": stats, "changed_files": changed}


# ---------------------------------------------------------------------------
# diagnose
# ---------------------------------------------------------------------------


def score_risk(llm_score: int, file_path: str, factors: list[LabelValue]) -> RiskAssessment:
    """Blend the model's estimate with deterministic blast-radius rules."""
    score = max(0, min(100, int(llm_score)))
    lowered = file_path.lower()
    extra: list[LabelValue] = []
    if "dockerfile" in lowered or (lowered.endswith((".tf", ".yaml", ".yml")) and "deploy" in lowered):
        score = max(score, 67)
        extra.append(LabelValue(label="Container / deploy", value="yes"))
    elif lowered.startswith(".github/workflows/"):
        score = max(score, 60)
        extra.append(LabelValue(label="Workflow change", value="yes"))
    elif lowered.endswith(("requirements.txt", "pyproject.toml", "package.json", "poetry.lock", "uv.lock")):
        score = max(score, 34)
        extra.append(LabelValue(label="Dependency change", value="yes"))
    elif "/test" in lowered or lowered.startswith("test"):
        score = max(0, score - 5)
    merged = [LabelValue(label="Files touched", value="1"), *factors[:3], *extra]
    return RiskAssessment(level=_risk_level(score), score=score, factors=merged[:4])  # type: ignore[arg-type]


@guarded("diagnose")
async def diagnose_node(state: AegisState, runtime: Runtime[AgentContext]) -> dict[str, Any]:
    ctx = runtime.context
    rep = reporter_for(state, ctx)

    if state["mode"] == Mode.SIMULATION:
        sc = ctx.simulator.scenario(state["scenario_id"])
        fx = ctx.simulator.fixture(state["scenario_id"])
        await rep.stream_step(Step.DIAGNOSE, sc["agentLogs"]["diagnose"], sc["agentLatencyMs"]["diagnose"])
        diagnosis = Diagnosis(
            title=sc["diagnosis"]["title"],
            summary=sc["diagnosis"]["summary"],
            root_cause=sc["diagnosis"]["rootCause"],
            error_category=fx["error_category"],
            evidence=[LabelValue(**e) for e in sc["diagnosis"]["evidence"]],
            confidence=sc["confidence"],
        ).model_dump()
        diagnosis["root_cause_file"] = fx["file"]
        risk = RiskAssessment(
            level=sc["risk"]["level"], score=sc["risk"]["score"], factors=[LabelValue(**f) for f in sc["risk"]["factors"]]
        ).model_dump()
        await rep.set_diagnosis(diagnosis, risk)
        return {"diagnosis": diagnosis, "risk": risk, "llm_model": "simulation"}

    gh = ctx.github
    assert gh is not None
    repo, sha = state["repo"], state["head_sha"]
    await rep.step_start(Step.DIAGNOSE)

    candidates: dict[str, str] = {}
    for path in candidate_paths(state.get("log_excerpt", ""), state.get("changed_files", []))[:6]:
        if len(candidates) >= 4:
            break
        try:
            content, _ = await gh.get_file(repo, path, sha)
        except (GitHubError, UnicodeDecodeError, PathSecurityError):
            continue
        await rep.step_log(Step.DIAGNOSE, "tool", f'github.get_file("{path}", ref="{_short(sha)}")')
        candidates[path] = content[:60_000]

    await rep.step_log(Step.DIAGNOSE, "tool", f"llm.diagnose(model={ctx.llm.describe})")
    prompt = prompts.diagnose_prompt(
        repo=repo,
        failing_job=state.get("failing_job") or "unknown",
        failing_stage=state.get("failing_stage") or "unknown",
        failed_steps=[],
        commit_message=state.get("commit_message"),
        log_excerpt=state.get("log_excerpt", ""),
        changed_files=state.get("changed_files", []),
        candidate_files=candidates,
    )
    try:
        result, model = await ctx.llm.generate(prompts.DIAGNOSE_SYSTEM, prompt, LLMDiagnosis)
    except LLMError as exc:
        await rep.step_log(Step.DIAGNOSE, "warn", f"LLM unavailable: {str(exc)[:160]}")
        await rep.step_done(Step.DIAGNOSE)
        return {"escalation_reason": EscalationReason.ERROR.value, "error": f"diagnosis failed: {exc}"}

    await rep.step_log(Step.DIAGNOSE, "think", result.summary[:280])
    root_file = result.root_cause_file.strip()
    try:
        root_file = normalize_repo_path(root_file) if root_file else ""
    except PathSecurityError:
        root_file = ""
    if not root_file and candidates:
        root_file = next(iter(candidates))
    root = f"{root_file}:{result.root_cause_line}" if root_file and result.root_cause_line > 0 else root_file or "unknown"
    confidence = max(0, min(100, int(result.confidence)))
    risk = score_risk(result.risk_score, root_file, result.risk_factors)
    diagnosis = Diagnosis(
        title=result.title,
        summary=result.summary,
        root_cause=root,
        error_category=result.error_category,
        evidence=result.evidence[:4],
        confidence=confidence,
    ).model_dump()
    diagnosis["root_cause_file"] = root_file
    diagnosis["fixable_by_code_change"] = result.fixable_by_code_change
    await rep.step_log(Step.DIAGNOSE, "ok", f"Risk score {risk.score}/100 · {risk.level} · confidence {confidence}%")
    await rep.step_done(Step.DIAGNOSE)
    await rep.set_diagnosis(diagnosis, risk.model_dump())

    update: dict[str, Any] = {"diagnosis": diagnosis, "risk": risk.model_dump(), "llm_model": model}
    if not result.fixable_by_code_change:
        update["escalation_reason"] = EscalationReason.NOT_CODE_FIXABLE.value
    elif confidence < ctx.settings.min_confidence:
        update["escalation_reason"] = EscalationReason.LOW_CONFIDENCE.value
    elif not root_file:
        update["escalation_reason"] = EscalationReason.VALIDATION_FAILED.value
        update["error"] = "diagnosis did not identify a file to change"
    return update


# ---------------------------------------------------------------------------
# patch
# ---------------------------------------------------------------------------


def _failed_checks(validation: dict[str, Any]) -> str:
    return "; ".join(
        f"{c['name']}: {c['detail']}" for c in validation["checks"] if not c["ok"] and c["severity"] == "error"
    )


@guarded("patch")
async def patch_node(state: AegisState, runtime: Runtime[AgentContext]) -> dict[str, Any]:
    ctx = runtime.context
    rep = reporter_for(state, ctx)
    branch = f"{ctx.settings.fix_branch_prefix}run-{state['run_id']}"

    if state["mode"] == Mode.SIMULATION:
        sc = ctx.simulator.scenario(state["scenario_id"])
        fx = ctx.simulator.fixture(state["scenario_id"])
        await rep.stream_step(Step.PATCH, sc["agentLogs"]["patch"], sc["agentLatencyMs"]["patch"])
        result = ctx.validator.validate(fx["file"], fx["before"], fx["after"])
        patch = PatchProposal(
            file=fx["file"],
            language=sc["patch"]["language"],
            title=sc["patch"]["title"],
            explanation=sc["diagnosis"]["summary"],
            test_plan="Re-run the failed stage and every downstream stage.",
            original_content=fx["before"],
            new_content=fx["after"],
            unified_diff=result.unified_diff,
            lines=result.lines,
            additions=result.additions,
            deletions=result.deletions,
            branch=branch,
        ).model_dump()
        validation = result.model_dump()
        await rep.set_patch(patch, validation)
        if not result.ok:
            return {"patch": patch, "validation": validation, "escalation_reason": EscalationReason.VALIDATION_FAILED.value}
        return {"patch": patch, "validation": validation}

    gh = ctx.github
    assert gh is not None
    diagnosis = state.get("diagnosis") or {}
    target = diagnosis.get("root_cause_file") or ""
    await rep.step_start(Step.PATCH)
    try:
        target = guard_patch_path(target, ctx.settings.protected_paths, ctx.settings.allow_workflow_patches)
    except PathSecurityError as exc:
        await rep.step_log(Step.PATCH, "warn", f"Guardrail: {exc}")
        await rep.step_done(Step.PATCH)
        return {"escalation_reason": EscalationReason.VALIDATION_FAILED.value, "error": str(exc)}

    await rep.step_log(Step.PATCH, "think", f"Minimal fix confined to {target}; public API unchanged.")
    await rep.step_log(Step.PATCH, "tool", f'github.get_file("{target}", ref="{_short(state["head_sha"])}")')
    original, _ = await gh.get_file(state["repo"], target, state["head_sha"])

    feedback: str | None = None
    validation: dict[str, Any] = {}
    proposal: LLMPatch | None = None
    for attempt in (1, 2):
        await rep.step_log(Step.PATCH, "tool", f"llm.generate_patch(file=\"{target}\", attempt={attempt})")
        try:
            proposal, _model = await ctx.llm.generate(
                prompts.PATCH_SYSTEM,
                prompts.patch_prompt(
                    file_path=target,
                    file_content=original,
                    diagnosis=diagnosis,
                    log_excerpt=state.get("log_excerpt", ""),
                    feedback=feedback,
                ),
                LLMPatch,
            )
        except LLMError as exc:
            await rep.step_log(Step.PATCH, "warn", f"LLM unavailable: {str(exc)[:160]}")
            await rep.step_done(Step.PATCH)
            return {"escalation_reason": EscalationReason.ERROR.value, "error": f"patch generation failed: {exc}"}
        if proposal.file_path.strip().lstrip("./") != target:
            feedback = f"You changed {proposal.file_path!r}; only {target!r} may be changed."
            await rep.step_log(Step.PATCH, "warn", feedback)
            continue
        new_content = proposal.new_content
        if original.endswith("\n") and not new_content.endswith("\n"):
            new_content += "\n"
        await rep.step_log(Step.PATCH, "tool", f'validator.check("{target}")')
        result = ctx.validator.validate(target, original, new_content)
        validation = result.model_dump()
        passed = sum(1 for c in result.checks if c.ok)
        await rep.step_log(Step.PATCH, "result", f"{passed}/{len(result.checks)} checks passed · +{result.additions} −{result.deletions}")
        if result.ok:
            patch = PatchProposal(
                file=target,
                language=detect_language(target),
                title=proposal.pr_title[:72],
                explanation=proposal.explanation,
                test_plan=proposal.test_plan,
                original_content=original,
                new_content=new_content,
                unified_diff=result.unified_diff,
                lines=result.lines,
                additions=result.additions,
                deletions=result.deletions,
                branch=branch,
            ).model_dump()
            await rep.step_log(Step.PATCH, "ok", "Static validation passed · CI will verify after merge")
            await rep.step_done(Step.PATCH)
            await rep.set_patch(patch, validation)
            return {"patch": patch, "validation": validation}
        feedback = _failed_checks(validation)
        await rep.step_log(Step.PATCH, "warn", f"Rejected by validator: {feedback[:200]}")

    await rep.step_done(Step.PATCH)
    if validation:
        await rep.update_run(validation=validation)
        await rep.event("validation", validation)
    return {
        "validation": validation or None,
        "escalation_reason": EscalationReason.VALIDATION_FAILED.value,
        "error": feedback or "no valid patch produced",
    }


# ---------------------------------------------------------------------------
# approval (human-in-the-loop interrupt)
# ---------------------------------------------------------------------------


async def approval_node(state: AegisState, runtime: Runtime[AgentContext]) -> dict[str, Any]:
    ctx = runtime.context
    rep = reporter_for(state, ctx)

    # Everything before interrupt() re-executes on resume, so it must be idempotent.
    run = await rep.get_run()
    if run.status != RunStatus.AWAITING_APPROVAL.value:
        await rep.step_start(Step.APPROVAL)
        await rep.set_phase(RunStatus.AWAITING_APPROVAL)
        patch = state.get("patch") or {}
        await rep.event(
            "approval.requested",
            {
                "risk": state.get("risk"),
                "diagnosis_title": (state.get("diagnosis") or {}).get("title"),
                "file": patch.get("file"),
                "additions": patch.get("additions"),
                "deletions": patch.get("deletions"),
                "actions": ["approve", "reject"],
            },
        )
        await rep.audit("approval.requested", detail={"risk": state.get("risk")})

    raw = interrupt(
        {
            "kind": "approval",
            "run_id": state["run_id"],
            "risk": state.get("risk"),
            "file": (state.get("patch") or {}).get("file"),
        }
    )
    decision = HITLResume.model_validate(raw)
    latency = await rep.step_elapsed_ms(Step.APPROVAL)
    await rep.audit(
        f"approval.{decision.decision}", actor=decision.actor, detail={"comment": decision.comment}
    )
    await rep.update_run(decided_by=decision.actor)
    await rep.event("approval.decided", decision.model_dump())

    if decision.decision == "reject":
        return {"decision": decision.model_dump(), "escalation_reason": EscalationReason.REJECTED.value}
    await rep.step_done(Step.APPROVAL, latency)
    await rep.set_phase(RunStatus.MERGING)
    return {"decision": decision.model_dump()}


# ---------------------------------------------------------------------------
# act
# ---------------------------------------------------------------------------


def _pr_body(state: AegisState, actor: str) -> str:
    diagnosis = state.get("diagnosis") or {}
    risk = state.get("risk") or {}
    patch = state.get("patch") or {}
    validation = state.get("validation") or {}
    checks = "\n".join(
        f"- {'PASS' if c['ok'] else ('WARN' if c['severity'] != 'error' else 'FAIL')} `{c['name']}`: {c['detail']}"
        for c in validation.get("checks", [])
    )
    evidence = "\n".join(f"- **{e['label']}:** {e['value']}" for e in diagnosis.get("evidence", []))
    return f"""## AegisCI automated fix for run #{state['run_id']}

**Root cause:** {diagnosis.get('title', 'n/a')} (`{diagnosis.get('root_cause', 'n/a')}`)

{diagnosis.get('summary', '')}

{evidence}

**Risk:** {risk.get('level', '?')} ({risk.get('score', '?')}/100) · **Confidence:** {diagnosis.get('confidence', '?')}%
**Approved by:** @{actor} via the AegisCI human-in-the-loop gate

### Change
{patch.get('explanation', '')}

```diff
{patch.get('unified_diff', '')[:6000]}
```

### Validation
{checks}

### Test plan
{patch.get('test_plan', '')}

<sub>{state.get('mode')} · failing workflow run {state.get('github_run_id')}</sub>
"""


@guarded("act")
async def act_node(state: AegisState, runtime: Runtime[AgentContext]) -> dict[str, Any]:
    ctx = runtime.context
    rep = reporter_for(state, ctx)
    patch = state.get("patch") or {}
    actor = (state.get("decision") or {}).get("actor", "dashboard-user")

    if state["mode"] == Mode.SIMULATION:
        sc = ctx.simulator.scenario(state["scenario_id"])
        fx = ctx.simulator.fixture(state["scenario_id"])
        number = sc["patch"]["pr"]
        url = f"https://github.com/{ctx.simulator.run_fields(state['scenario_id'])['repo']}/pull/{number}"
        logs = sc["agentLogs"]["merge"]
        per = sc["agentLatencyMs"]["merge"] / (len(logs) + 1)
        await rep.step_start(Step.MERGE)
        for i, entry in enumerate(logs):
            await rep.sleep(per)
            await rep.step_log(Step.MERGE, entry["kind"], entry["text"])
            if i == 1:
                await rep.update_run(pr_number=number, pr_url=url, fix_branch=patch.get("branch"))
                await rep.pr_event("pr.opened", {"number": number, "url": url, "branch": patch.get("branch"), "title": patch.get("title")})
        await rep.sleep(per)
        await rep.update_run(merge_sha=fx["merge_sha"])
        await rep.pr_event("pr.merged", {"number": number, "url": url, "merge_sha": fx["merge_sha"], "method": ctx.settings.merge_method})
        await rep.step_done(Step.MERGE, sc["agentLatencyMs"]["merge"])
        await rep.audit("pr.merged", actor=actor, detail={"number": number, "sha": fx["merge_sha"]})
        return {"pr": {"number": number, "url": url, "merge_sha": fx["merge_sha"], "verify_sha": fx["merge_sha"], "merged": True}}

    gh = ctx.github
    assert gh is not None
    repo, base = state["repo"], state.get("base_branch") or state.get("head_branch") or "main"
    branch = patch["branch"]
    existing = await rep.get_run()  # idempotency after a crash/resume
    await rep.step_start(Step.MERGE)
    try:
        number, url = existing.pr_number, existing.pr_url
        commit_sha: str | None = None
        if number is None:
            await rep.step_log(Step.MERGE, "tool", f'github.create_branch("{branch}", from="{_short(state["head_sha"])}")')
            await gh.create_branch(repo, branch, state["head_sha"])
            message = f"{patch['title']}\n\n{ctx.settings.commit_marker} Automated fix for AegisCI run #{state['run_id']}, approved by {actor}."
            commit_sha = await gh.commit_file(repo, branch, patch["file"], patch["new_content"], message)
            await rep.step_log(Step.MERGE, "tool", f'github.create_pull_request(head="{branch}", base="{base}")')
            pr = await gh.open_pull_request(repo, branch, base, patch["title"], _pr_body(state, actor))
            number, url = pr["number"], pr["url"]
            await rep.update_run(pr_number=number, pr_url=url, fix_branch=branch)
            await rep.pr_event("pr.opened", {"number": number, "url": url, "branch": branch, "title": patch["title"]})
            await rep.audit("pr.opened", actor=actor, detail={"number": number, "url": url})
        await rep.step_log(Step.MERGE, "result", f"PR #{number} opened · approved by @{actor} via HITL gate")

        if not ctx.settings.auto_merge:
            await rep.step_log(Step.MERGE, "warn", "AUTO_MERGE=false · PR left open; verifying the fix branch")
            await rep.step_done(Step.MERGE)
            return {"pr": {"number": number, "url": url, "merged": False, "verify_sha": commit_sha or existing.head_sha}}

        merge_sha = existing.merge_sha
        if merge_sha is None:
            await rep.step_log(Step.MERGE, "tool", f'github.merge_pull_request({number}, method="{ctx.settings.merge_method}")')
            merge_sha = await gh.merge_pull_request(
                repo, number, ctx.settings.merge_method, f"{patch['title']} (#{number}) {ctx.settings.commit_marker}"
            )
            await rep.update_run(merge_sha=merge_sha)
            await rep.pr_event("pr.merged", {"number": number, "url": url, "merge_sha": merge_sha, "method": ctx.settings.merge_method})
            await rep.audit("pr.merged", actor=actor, detail={"number": number, "sha": merge_sha})
        await rep.step_log(Step.MERGE, "ok", f"merged as {_short(merge_sha)} · workflow re-dispatched")
        await rep.step_done(Step.MERGE)
        return {"pr": {"number": number, "url": url, "merge_sha": merge_sha, "verify_sha": merge_sha, "merged": True}}
    except GitHubError as exc:
        await rep.step_log(Step.MERGE, "warn", str(exc)[:200])
        await rep.step_done(Step.MERGE)
        return {"escalation_reason": EscalationReason.ACTION_FAILED.value, "error": str(exc)}


# ---------------------------------------------------------------------------
# verify
# ---------------------------------------------------------------------------


@guarded("verify")
async def verify_node(state: AegisState, runtime: Runtime[AgentContext]) -> dict[str, Any]:
    ctx = runtime.context
    rep = reporter_for(state, ctx)
    await rep.set_phase(RunStatus.RERUNNING)

    if state["mode"] == Mode.SIMULATION:
        sc = ctx.simulator.scenario(state["scenario_id"])
        await rep.step_start(Step.VERIFY)
        await ctx.simulator.play_verification(rep, state["scenario_id"])
        await rep.step_done(Step.VERIFY, sc["agentLatencyMs"]["verify"])
        await rep.sleep(250)
        await rep.set_phase(RunStatus.HEALED)
        await rep.audit("run.healed")
        await rep.event("run.completed", {"outcome": "healed"})
        return {"outcome": "healed", "verification": {"conclusion": "success"}}

    gh = ctx.github
    assert gh is not None
    repo = state["repo"]
    sha = (state.get("pr") or {}).get("verify_sha")
    stage_ids = catalog.stage_ids()
    failing = state.get("failing_stage") or "build"
    rerun = stage_ids[stage_ids.index(failing):] if failing in stage_ids else stage_ids

    await rep.step_start(Step.VERIFY)
    await rep.step_log(Step.VERIFY, "tool", f"github.watch_workflow_run(head_sha={_short(sha)})")
    for stage_id in rerun:
        await rep.set_stage(stage_id, "rerunning")

    deadline = asyncio.get_running_loop().time() + ctx.settings.verify_timeout_s
    runs: list[dict[str, Any]] = []
    last_status = ""
    while asyncio.get_running_loop().time() < deadline:
        runs = await gh.find_runs_for_sha(repo, sha)
        status = ",".join(f"{r['name']}:{r['status']}" for r in runs)
        if status != last_status and runs:
            await rep.step_log(Step.VERIFY, "result", " · ".join(f"{r['name']} {r['status']}" for r in runs))
            last_status = status
        if runs and all(r["status"] == "completed" for r in runs):
            break
        await asyncio.sleep(ctx.settings.verify_poll_interval_s)
    else:
        await rep.step_log(Step.VERIFY, "warn", f"No completed workflow run for {_short(sha)} after {ctx.settings.verify_timeout_s}s")
        await rep.step_done(Step.VERIFY)
        return {"escalation_reason": EscalationReason.VERIFY_FAILED.value, "error": "verification timed out"}

    success = all(r["conclusion"] in ("success", "skipped", "neutral") for r in runs)
    verify_run = runs[0]
    await rep.update_run(verify_run_id=verify_run["id"])
    jobs = await gh.list_jobs(repo, verify_run["id"])
    for stage_id in rerun:
        stage_jobs = [j for j in jobs if j.stage_id == stage_id]
        if not stage_jobs:
            await rep.set_stage(stage_id, "healed" if success else "halted")
            continue
        ok = all(j.conclusion in ("success", "skipped", "neutral") for j in stage_jobs)
        ms = sum(j.duration_ms or 0 for j in stage_jobs) or None
        await rep.set_stage(stage_id, "healed" if ok else "failed", ms)

    passed_jobs = [j.name for j in jobs if j.conclusion in ("success", "skipped", "neutral")]
    await rep.log_lines(
        failing,
        [
            {"level": "cmd", "text": f"$ gh run watch {verify_run['id']}  # head {_short(sha)}"},
            *(
                {"level": "ok" if j.conclusion in ("success", "skipped", "neutral") else "error",
                 "text": f"{'✓' if j.conclusion in ('success', 'skipped', 'neutral') else '✗'} {j.name} · {j.conclusion}"}
                for j in jobs
            ),
        ],
        phase="verify",
    )
    if success:
        await rep.step_log(Step.VERIFY, "result", " · ".join(f"{name} ✓" for name in passed_jobs[:4]) or "all jobs passed")
        await rep.step_log(Step.VERIFY, "ok", "Closed loop complete · incident auto-resolved")
        await rep.step_done(Step.VERIFY)
        await rep.set_phase(RunStatus.HEALED)
        await rep.audit("run.healed", detail={"verify_run": verify_run["id"]})
        await rep.event("run.completed", {"outcome": "healed", "verify_run_url": verify_run["html_url"]})
        return {"outcome": "healed", "verification": {"conclusion": "success", "run_id": verify_run["id"]}}

    await rep.step_log(Step.VERIFY, "warn", f"Verification run {verify_run['id']} concluded {verify_run['conclusion']}")
    await rep.step_done(Step.VERIFY)
    return {
        "escalation_reason": EscalationReason.VERIFY_FAILED.value,
        "error": f"verification run concluded {verify_run['conclusion']}",
        "verification": {"conclusion": verify_run["conclusion"], "run_id": verify_run["id"]},
    }


# ---------------------------------------------------------------------------
# escalate
# ---------------------------------------------------------------------------


@guarded("escalate")
async def escalate_node(state: AegisState, runtime: Runtime[AgentContext]) -> dict[str, Any]:
    ctx = runtime.context
    rep = reporter_for(state, ctx)
    reason = state.get("escalation_reason") or EscalationReason.ERROR.value
    error = state.get("error")

    statuses = await rep.step_statuses()
    for step in catalog.agent_steps():
        if statuses.get(step["id"]) in ("pending", "active"):
            await rep.step_skip(step["id"])

    if reason != EscalationReason.VERIFY_FAILED.value:
        for stage_id, status in (await rep.stage_statuses()).items():
            if status in ("failed", "halted", "running", "rerunning"):
                await rep.set_stage(stage_id, "rolledback")

    if (
        state["mode"] == Mode.GITHUB
        and ctx.github is not None
        and reason != EscalationReason.REJECTED.value
        and state.get("repo")
    ):
        run = await rep.get_run()
        body = (
            f"AegisCI escalated run #{state['run_id']} to a human: **{reason}**.\n\n"
            f"{(state.get('diagnosis') or {}).get('summary', '')}\n\n{error or ''}"
        )
        try:
            if run.pr_number:
                await ctx.github.comment(state["repo"], run.pr_number, body)
            elif ctx.settings.create_issue_on_escalation:
                issue = await ctx.github.create_issue(
                    state["repo"], f"AegisCI: pipeline failure needs attention (run #{state['run_id']})", body, ["aegis-ci"]
                )
                await rep.event("issue.opened", issue)
        except GitHubError as exc:
            logger.warning("could not post escalation to GitHub: %s", exc)

    status = RunStatus.ROLLEDBACK if reason == EscalationReason.REJECTED.value else RunStatus.ESCALATED
    await rep.set_phase(status, escalation_reason=reason, error=error)
    await rep.audit(f"run.{status.value}", detail={"reason": reason, "error": error})
    await rep.event("run.escalated", {"reason": reason, "error": error, "status": status.value})
    return {"outcome": status.value}


def utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()
