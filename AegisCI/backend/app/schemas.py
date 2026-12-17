"""Pydantic v2 schemas: REST payloads, WebSocket envelopes, LLM structured outputs and HITL resume."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

# ---------------------------------------------------------------------------
# Shared enums (string values match the dashboard's TypeScript unions)
# ---------------------------------------------------------------------------

StageId = Literal["commit", "build", "test", "docker", "deploy"]
ScenarioId = Literal["unit-test", "missing-dep", "dockerfile"]
StageStatus = Literal["idle", "running", "passed", "failed", "halted", "rerunning", "healed", "rolledback"]
StepStatus = Literal["pending", "active", "done", "skipped"]
AgentStepId = Literal["webhook", "parse", "diagnose", "patch", "approval", "merge", "verify"]
RiskLevel = Literal["LOW", "MEDIUM", "HIGH"]


class RunStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    FAILED = "failed"
    AGENT = "agent"
    AWAITING_APPROVAL = "awaiting_approval"
    MERGING = "merging"
    RERUNNING = "rerunning"
    HEALED = "healed"
    ROLLEDBACK = "rolledback"
    ESCALATED = "escalated"
    CANCELLED = "cancelled"
    ERROR = "error"


TERMINAL_STATUSES = {
    RunStatus.HEALED,
    RunStatus.ROLLEDBACK,
    RunStatus.ESCALATED,
    RunStatus.CANCELLED,
    RunStatus.ERROR,
}

#: Backend run status -> dashboard ``Phase``.
FRONTEND_PHASE: dict[str, str] = {
    RunStatus.QUEUED: "running",
    RunStatus.RUNNING: "running",
    RunStatus.FAILED: "failed",
    RunStatus.AGENT: "agent",
    RunStatus.AWAITING_APPROVAL: "awaiting",
    RunStatus.MERGING: "merging",
    RunStatus.RERUNNING: "rerunning",
    RunStatus.HEALED: "healed",
    RunStatus.ROLLEDBACK: "rolledback",
    RunStatus.ESCALATED: "rolledback",
    RunStatus.CANCELLED: "rolledback",
    RunStatus.ERROR: "rolledback",
}


class LabelValue(BaseModel):
    label: str
    value: str


# ---------------------------------------------------------------------------
# LLM structured outputs. Kept free of numeric constraints and free-form dicts
# so both Gemini response_schema and OpenAI structured outputs accept them.
# ---------------------------------------------------------------------------


class LLMDiagnosis(BaseModel):
    title: str = Field(description="Short name of the root cause, max 8 words.")
    summary: str = Field(description="Two or three sentences explaining why the pipeline failed.")
    error_category: Literal[
        "test_failure", "missing_dependency", "syntax_error", "type_error", "config_error",
        "dockerfile_error", "workflow_error", "flaky_or_infra", "unknown",
    ]
    root_cause_file: str = Field(description="Repository-relative path of the file to fix, or empty string.")
    root_cause_line: int = Field(description="1-based line number of the defect, or 0 if unknown.")
    evidence: list[LabelValue] = Field(description="Two to four short facts that support the diagnosis.")
    confidence: int = Field(description="Confidence 0-100 that the root cause is correct.")
    risk_score: int = Field(description="Change risk 0-100 for fixing it automatically.")
    risk_factors: list[LabelValue] = Field(description="Two to four factors behind the risk score.")
    fixable_by_code_change: bool = Field(description="False if the failure is infra/flaky and needs no code change.")


class LLMPatch(BaseModel):
    file_path: str = Field(description="Repository-relative path of the single file being changed.")
    new_content: str = Field(description="The complete new content of that file after the fix.")
    pr_title: str = Field(description="Conventional-commit style PR title, max 72 characters.")
    explanation: str = Field(description="One paragraph explaining the minimal change.")
    test_plan: str = Field(description="How CI will prove the fix.")


# ---------------------------------------------------------------------------
# Domain payloads
# ---------------------------------------------------------------------------


class Diagnosis(BaseModel):
    title: str
    summary: str
    root_cause: str
    error_category: str = "unknown"
    evidence: list[LabelValue] = Field(default_factory=list)
    confidence: int = 0


class RiskAssessment(BaseModel):
    level: RiskLevel
    score: int
    factors: list[LabelValue] = Field(default_factory=list)


class DiffLine(BaseModel):
    """Matches the dashboard's ``DiffLine`` type exactly."""

    kind: Literal["hunk", "ctx", "del", "add"]
    oldNo: int | None = None
    newNo: int | None = None
    text: str


class ValidationCheck(BaseModel):
    name: str
    ok: bool
    severity: Literal["error", "warning", "info"] = "error"
    detail: str = ""


class ValidationResult(BaseModel):
    ok: bool
    checks: list[ValidationCheck]
    unified_diff: str = ""
    lines: list[DiffLine] = Field(default_factory=list)
    additions: int = 0
    deletions: int = 0


class PatchProposal(BaseModel):
    file: str
    language: str
    title: str
    explanation: str = ""
    test_plan: str = ""
    original_content: str
    new_content: str
    unified_diff: str = ""
    lines: list[DiffLine] = Field(default_factory=list)
    additions: int = 0
    deletions: int = 0
    branch: str | None = None


# ---------------------------------------------------------------------------
# REST
# ---------------------------------------------------------------------------


class StageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    stage_id: str
    label: str
    status: str
    duration_ms: int | None = None


class AgentStepOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    step_id: str
    title: str
    status: str
    latency_ms: int | None = None
    logs: list[dict[str, Any]] = Field(default_factory=list)


class RunSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    source: str
    scenario_id: str | None
    status: str
    phase: str
    repo: str | None = None
    head_branch: str | None = None
    head_sha: str | None = None
    failing_stage: str | None = None
    pr_number: int | None = None
    pr_url: str | None = None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None
    mttr_ms: int | None = None


class RunDetail(RunSummary):
    commit_message: str | None = None
    author: str | None = None
    github_run_id: int | None = None
    github_run_url: str | None = None
    failing_job: str | None = None
    exit_code: int | None = None
    diagnosis: dict[str, Any] | None = None
    risk: dict[str, Any] | None = None
    patch: dict[str, Any] | None = None
    validation: dict[str, Any] | None = None
    fix_branch: str | None = None
    merge_sha: str | None = None
    escalation_reason: str | None = None
    error: str | None = None
    decided_by: str | None = None
    stages: list[StageOut] = Field(default_factory=list)
    steps: list[AgentStepOut] = Field(default_factory=list)


class RunList(BaseModel):
    items: list[RunSummary]
    total: int


class LogLineOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    stage_id: str
    phase: str
    seq: int
    level: str
    text: str


class RunLogs(BaseModel):
    run_id: int
    stages: dict[str, list[LogLineOut]]


class ApprovalDecision(BaseModel):
    """Body of ``POST /api/runs/{id}/approval`` (dashboard Hold-to-Merge / Reject)."""

    decision: Literal["approve", "reject"]
    actor: str = Field(default="dashboard-user", max_length=120)
    comment: str | None = Field(default=None, max_length=2000)


class ActorComment(BaseModel):
    actor: str = Field(default="dashboard-user", max_length=120)
    comment: str | None = Field(default=None, max_length=2000)


class HITLResume(BaseModel):
    """Value passed to ``Command(resume=...)`` when the approval interrupt is answered."""

    decision: Literal["approve", "reject"]
    actor: str
    comment: str | None = None
    decided_at: str


class ActionAccepted(BaseModel):
    ok: bool = True
    run_id: int
    status: str
    message: str = ""


class SimulateRequest(BaseModel):
    scenario_id: ScenarioId = "unit-test"
    speed: float | None = Field(default=None, gt=0.05, le=20.0)


class InjectRequest(BaseModel):
    """Dashboard ``Inject Failure`` body: ``{"scenario": "unit-test"}``."""

    scenario: ScenarioId = "unit-test"


class ScenarioInfo(BaseModel):
    id: str
    index: int
    name: str
    short: str
    failing_stage: str
    risk_level: str
    risk_score: int
    confidence: int
    file: str
    manual_mttr_min: int


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    mode: str
    version: str
    database: bool
    checkpointer: bool
    llm_provider: str
    llm_key_present: bool
    github_token_present: bool
    webhook_secret_present: bool
    active_runs: int
    subscribers: dict[str, int]


# ---------------------------------------------------------------------------
# WebSocket envelope
# ---------------------------------------------------------------------------


class WSEvent(BaseModel):
    """Every message on ``/ws/live`` and ``/ws/runs/{run_id}``.

    ``event`` is one of: ``hello``, ``snapshot``, ``run.created``, ``run.phase``,
    ``stage.update``, ``log.line``, ``agent.step``, ``agent.log``, ``diagnosis``,
    ``patch``, ``validation``, ``approval.requested``, ``approval.decided``,
    ``pr.opened``, ``pr.merged``, ``run.completed``, ``run.escalated``,
    ``run.error``, ``reset``, ``pong``.
    """

    event: str
    run_id: int | None = None
    seq: int
    ts: str
    data: dict[str, Any] = Field(default_factory=dict)
    replay: bool = False
