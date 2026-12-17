"""LangGraph state schema and runtime context.

State holds only JSON-native values (str, int, bool, list, dict, None) so the
checkpointer can run with strict msgpack deserialisation (no arbitrary class
revival from the database).
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Any, TypedDict

if TYPE_CHECKING:
    from app.config import Settings
    from app.database import Database
    from app.services.github_service import GitHubService
    from app.services.llm_service import LLMService
    from app.services.simulator_service import SimulatorService
    from app.services.validator_service import PatchValidator
    from app.ws_manager import EventHub


class Stage(StrEnum):
    COMMIT = "commit"
    BUILD = "build"
    TEST = "test"
    DOCKER = "docker"
    DEPLOY = "deploy"


class Step(StrEnum):
    WEBHOOK = "webhook"
    PARSE = "parse"
    DIAGNOSE = "diagnose"
    PATCH = "patch"
    APPROVAL = "approval"
    MERGE = "merge"
    VERIFY = "verify"


class Mode(StrEnum):
    SIMULATION = "simulation"
    GITHUB = "github"


class EscalationReason(StrEnum):
    REJECTED = "rejected"
    LOW_CONFIDENCE = "low_confidence"
    NOT_CODE_FIXABLE = "not_code_fixable"
    VALIDATION_FAILED = "validation_failed"
    ACTION_FAILED = "action_failed"
    VERIFY_FAILED = "verify_failed"
    ERROR = "error"


class AegisState(TypedDict, total=False):
    # identity
    run_id: int
    mode: str
    scenario_id: str
    speed: float
    # source event
    repo: str | None
    head_sha: str | None
    head_branch: str | None
    base_branch: str | None
    github_run_id: int | None
    commit_message: str | None
    # observe
    failing_stage: str | None
    failing_job: str | None
    failed_job_id: int | None
    log_excerpt: str
    log_stats: dict[str, int]
    changed_files: list[dict[str, Any]]
    # diagnose
    diagnosis: dict[str, Any] | None
    risk: dict[str, Any] | None
    llm_model: str | None
    # patch
    patch: dict[str, Any] | None
    validation: dict[str, Any] | None
    # gate + act + verify
    decision: dict[str, Any] | None
    pr: dict[str, Any] | None
    verification: dict[str, Any] | None
    # outcome
    outcome: str | None
    escalation_reason: str | None
    error: str | None


@dataclass(slots=True)
class AgentContext:
    """Per-invocation runtime dependencies (never checkpointed)."""

    settings: Settings
    db: Database
    hub: EventHub
    llm: LLMService
    validator: PatchValidator
    simulator: SimulatorService
    github: GitHubService | None = None
