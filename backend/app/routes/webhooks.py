"""GitHub webhook receiver for ``workflow_run`` events."""

from __future__ import annotations

import json
import logging
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Request, status
from fastapi.responses import JSONResponse

from app.agent.runner import FAILED_CONCLUSIONS, AgentRunner
from app.config import Settings
from app.database import AuditLog, Database
from app.deps import get_app_settings, get_db, get_runner
from app.security import verify_github_signature

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/webhooks", tags=["webhooks"])


def ignore_reason(payload: dict[str, Any], settings: Settings) -> str | None:
    """Return why a ``workflow_run`` payload should not start a heal, or ``None`` to accept it."""
    if payload.get("action") != "completed":
        return f"action={payload.get('action')} (only 'completed' is handled)"
    run = payload.get("workflow_run") or {}
    conclusion = run.get("conclusion")
    if conclusion not in FAILED_CONCLUSIONS:
        return f"conclusion={conclusion} (not a failure)"
    branch = run.get("head_branch") or ""
    if branch.startswith(settings.fix_branch_prefix):
        return f"branch {branch} is an AegisCI fix branch (loop prevention)"
    message = ((run.get("head_commit") or {}).get("message")) or ""
    if settings.commit_marker in message:
        return "head commit was authored by AegisCI (loop prevention)"
    if not (payload.get("repository") or {}).get("full_name") or not run.get("id") or not run.get("head_sha"):
        return "payload is missing repository, run id or head sha"
    return None


async def _audit(db: Database, action: str, detail: dict[str, Any]) -> None:
    async with db.sessionmaker() as session:
        session.add(AuditLog(actor="github", action=action, detail=detail))
        await session.commit()


async def _start(runner: AgentRunner, db: Database, payload: dict[str, Any], delivery: str | None) -> None:
    try:
        run_id, reason = await runner.start_github(payload)
    except Exception as exc:  # network/API errors must not crash the worker
        logger.exception("failed to start heal for delivery %s", delivery)
        await _audit(db, "webhook.error", {"delivery": delivery, "error": str(exc)})
        return
    await _audit(db, "webhook.accepted" if run_id else "webhook.skipped", {"delivery": delivery, "run_id": run_id, "reason": reason})


@router.post("/github", status_code=status.HTTP_202_ACCEPTED)
async def github_webhook(
    request: Request,
    background: BackgroundTasks,
    x_github_event: str | None = Header(default=None),
    x_hub_signature_256: str | None = Header(default=None),
    x_github_delivery: str | None = Header(default=None),
    settings: Settings = Depends(get_app_settings),
    runner: AgentRunner = Depends(get_runner),
    db: Database = Depends(get_db),
) -> JSONResponse:
    if not settings.github_webhook_secret:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "GITHUB_WEBHOOK_SECRET is not configured")
    body = await request.body()
    if not verify_github_signature(settings.github_webhook_secret, body, x_hub_signature_256):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid webhook signature")
    try:
        payload = json.loads(body)
    except json.JSONDecodeError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "body is not valid JSON") from exc

    if x_github_event == "ping":
        return JSONResponse({"ok": True, "pong": True, "zen": payload.get("zen")}, status_code=200)
    if x_github_event != "workflow_run":
        return JSONResponse({"accepted": False, "ignored": f"event {x_github_event} is not handled"}, status_code=202)

    reason = ignore_reason(payload, settings)
    if reason:
        return JSONResponse({"accepted": False, "ignored": reason}, status_code=202)
    if runner.ctx.github is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "GITHUB_TOKEN is not configured")

    background.add_task(_start, runner, db, payload, x_github_delivery)
    return JSONResponse(
        {"accepted": True, "delivery": x_github_delivery, "workflow_run": payload["workflow_run"]["id"]},
        status_code=202,
    )
