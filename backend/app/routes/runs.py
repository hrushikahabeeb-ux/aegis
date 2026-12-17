"""Run history, logs and human-in-the-loop actions."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import selectinload

from app.agent.runner import AgentRunner, RunConflict
from app.database import AuditLog, Database, LogLine, PipelineRun
from app.deps import get_db, get_hub, get_runner
from app.schemas import (
    FRONTEND_PHASE,
    ActionAccepted,
    ActorComment,
    AgentStepOut,
    ApprovalDecision,
    LogLineOut,
    RunDetail,
    RunList,
    RunLogs,
    RunSummary,
    StageOut,
)
from app.ws_manager import EventHub

router = APIRouter(prefix="/api/runs", tags=["runs"])


def _summary_fields(run: PipelineRun) -> dict[str, Any]:
    return {
        "id": run.id,
        "source": run.source,
        "scenario_id": run.scenario_id,
        "status": run.status,
        "phase": FRONTEND_PHASE.get(run.status, run.status),
        "repo": run.repo,
        "head_branch": run.head_branch,
        "head_sha": run.head_sha,
        "failing_stage": run.failing_stage,
        "pr_number": run.pr_number,
        "pr_url": run.pr_url,
        "created_at": run.created_at,
        "updated_at": run.updated_at,
        "completed_at": run.completed_at,
        "mttr_ms": run.mttr_ms,
    }


def _public_patch(patch: dict[str, Any] | None) -> dict[str, Any] | None:
    if not patch:
        return patch
    return {k: v for k, v in patch.items() if k not in ("original_content", "new_content")}


@router.get("", response_model=RunList)
async def list_runs(
    limit: int = Query(25, ge=1, le=200),
    offset: int = Query(0, ge=0),
    status_filter: str | None = Query(None, alias="status"),
    source: str | None = None,
    db: Database = Depends(get_db),
) -> RunList:
    async with db.sessionmaker() as session:
        query = select(PipelineRun)
        count = select(func.count()).select_from(PipelineRun)
        if status_filter:
            query = query.where(PipelineRun.status == status_filter)
            count = count.where(PipelineRun.status == status_filter)
        if source:
            query = query.where(PipelineRun.source == source)
            count = count.where(PipelineRun.source == source)
        rows = (await session.execute(query.order_by(PipelineRun.id.desc()).limit(limit).offset(offset))).scalars().all()
        total = (await session.execute(count)).scalar_one()
    return RunList(items=[RunSummary(**_summary_fields(r)) for r in rows], total=total)


@router.get("/{run_id}", response_model=RunDetail)
async def get_run(run_id: int, db: Database = Depends(get_db)) -> RunDetail:
    async with db.sessionmaker() as session:
        run = (
            await session.execute(
                select(PipelineRun)
                .where(PipelineRun.id == run_id)
                .options(selectinload(PipelineRun.stages), selectinload(PipelineRun.steps))
            )
        ).scalar_one_or_none()
        if run is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"run {run_id} not found")
        return RunDetail(
            **_summary_fields(run),
            commit_message=run.commit_message,
            author=run.author,
            github_run_id=run.github_run_id,
            github_run_url=run.github_run_url,
            failing_job=run.failing_job,
            exit_code=run.exit_code,
            diagnosis=run.diagnosis,
            risk=run.risk,
            patch=_public_patch(run.patch),
            validation=run.validation,
            fix_branch=run.fix_branch,
            merge_sha=run.merge_sha,
            escalation_reason=run.escalation_reason,
            error=run.error,
            decided_by=run.decided_by,
            stages=[StageOut.model_validate(s) for s in run.stages],
            steps=[AgentStepOut.model_validate(s) for s in run.steps],
        )


@router.get("/{run_id}/logs", response_model=RunLogs)
async def get_run_logs(
    run_id: int, stage: str | None = None, phase: str | None = None, db: Database = Depends(get_db)
) -> RunLogs:
    async with db.sessionmaker() as session:
        if await session.get(PipelineRun, run_id) is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"run {run_id} not found")
        query = select(LogLine).where(LogLine.run_id == run_id)
        if stage:
            query = query.where(LogLine.stage_id == stage)
        if phase:
            query = query.where(LogLine.phase == phase)
        rows = (await session.execute(query.order_by(LogLine.id))).scalars().all()
    grouped: dict[str, list[LogLineOut]] = defaultdict(list)
    for row in rows:
        grouped[row.stage_id].append(LogLineOut.model_validate(row))
    return RunLogs(run_id=run_id, stages=dict(grouped))


@router.get("/{run_id}/audit")
async def get_run_audit(run_id: int, db: Database = Depends(get_db)) -> list[dict[str, Any]]:
    async with db.sessionmaker() as session:
        rows = (
            await session.execute(select(AuditLog).where(AuditLog.run_id == run_id).order_by(AuditLog.id))
        ).scalars().all()
    return [
        {"actor": r.actor, "action": r.action, "detail": r.detail, "created_at": r.created_at.isoformat()} for r in rows
    ]


@router.get("/{run_id}/events")
async def get_run_events(run_id: int, hub: EventHub = Depends(get_hub)) -> list[dict[str, Any]]:
    """In-memory replay buffer of WebSocket envelopes for the run (most recent runs only)."""
    return hub.run_buffer(run_id)


async def _decide(runner: AgentRunner, run_id: int, decision: str, actor: str, comment: str | None) -> ActionAccepted:
    try:
        run = await runner.decide(run_id, decision, actor, comment)
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except RunConflict as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    return ActionAccepted(run_id=run.id, status="resuming", message=f"{decision} recorded for run {run.id}")


@router.post("/{run_id}/approval", response_model=ActionAccepted, status_code=status.HTTP_202_ACCEPTED)
async def approval(run_id: int, body: ApprovalDecision, runner: AgentRunner = Depends(get_runner)) -> ActionAccepted:
    """Dashboard Hold-to-Merge / Reject. Falls back to the latest awaiting run if the id has drifted."""
    return await _decide(runner, run_id, body.decision, body.actor, body.comment)


@router.post("/{run_id}/approve", response_model=ActionAccepted, status_code=status.HTTP_202_ACCEPTED)
async def approve(run_id: int, body: ActorComment | None = None, runner: AgentRunner = Depends(get_runner)) -> ActionAccepted:
    body = body or ActorComment()
    return await _decide(runner, run_id, "approve", body.actor, body.comment)


@router.post("/{run_id}/reject", response_model=ActionAccepted, status_code=status.HTTP_202_ACCEPTED)
async def reject(run_id: int, body: ActorComment | None = None, runner: AgentRunner = Depends(get_runner)) -> ActionAccepted:
    body = body or ActorComment()
    return await _decide(runner, run_id, "reject", body.actor, body.comment)


@router.post("/{run_id}/rollback", response_model=ActionAccepted, status_code=status.HTTP_202_ACCEPTED)
async def rollback(run_id: int, body: ActorComment | None = None, runner: AgentRunner = Depends(get_runner)) -> ActionAccepted:
    body = body or ActorComment()
    try:
        run = await runner.rollback(run_id, body.actor, body.comment)
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except RunConflict as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    return ActionAccepted(run_id=run.id, status=run.status, message="rollback recorded")


@router.delete("", status_code=status.HTTP_200_OK)
async def reset_all(runner: AgentRunner = Depends(get_runner), hub: EventHub = Depends(get_hub)) -> dict[str, Any]:
    """Delete every run, log, audit entry and LangGraph checkpoint. Irreversible."""
    deleted = await runner.purge_all()
    await hub.reset(clear_buffers=True)
    return {"ok": True, "runs_deleted": deleted}
