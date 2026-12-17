"""Liveness and configuration report."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from app import __version__
from app.agent.runner import AgentRunner
from app.config import Settings
from app.database import Database
from app.deps import get_app_settings, get_db, get_hub, get_runner
from app.schemas import HealthResponse
from app.ws_manager import EventHub

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse)
@router.get("/api/health", response_model=HealthResponse, include_in_schema=False)
async def health(
    request: Request,
    settings: Settings = Depends(get_app_settings),
    db: Database = Depends(get_db),
    hub: EventHub = Depends(get_hub),
    runner: AgentRunner = Depends(get_runner),
) -> HealthResponse:
    db_ok = await db.ping()
    checkpointer_ok = getattr(request.app.state, "checkpointer", None) is not None
    return HealthResponse(
        status="ok" if db_ok and checkpointer_ok else "degraded",
        mode=settings.mode,
        version=__version__,
        database=db_ok,
        checkpointer=checkpointer_ok,
        llm_provider=request.app.state.llm.describe,
        llm_key_present=settings.llm_enabled,
        github_token_present=settings.github_enabled,
        webhook_secret_present=bool(settings.github_webhook_secret),
        active_runs=runner.active_count(),
        subscribers=hub.counts(),
    )
