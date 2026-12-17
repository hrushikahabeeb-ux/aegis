"""FastAPI application: lifespan wiring, CORS, routers and error handling."""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app import __version__
from app.agent.graph import compile_graph, open_checkpointer
from app.agent.runner import AgentRunner, RunConflict
from app.agent.state import AgentContext
from app.config import Settings, get_settings
from app.database import Database
from app.routes import health, runs, simulate, stream, webhooks
from app.services.github_service import GitHubService
from app.services.llm_service import LLMService
from app.services.simulator_service import SimulatorService
from app.services.validator_service import PatchValidator
from app.ws_manager import EventHub

logger = logging.getLogger("aegisci")


def configure_logging(level: str) -> None:
    logging.basicConfig(
        level=level.upper(),
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        settings.ensure_dirs()
        db = Database(settings)
        await db.init()
        hub = EventHub(settings.replay_buffer_size, settings.replay_runs_kept)
        hub.bind_loop(asyncio.get_running_loop())
        github = GitHubService(settings) if settings.github_enabled else None
        llm = LLMService(settings)
        validator = PatchValidator(
            settings.protected_paths,
            allow_workflow_patches=settings.allow_workflow_patches,
            max_file_bytes=settings.max_file_bytes,
            max_changed_lines=settings.max_changed_lines,
            max_change_ratio=settings.max_change_ratio,
        )
        simulator = SimulatorService()

        async with open_checkpointer(settings.resolved_checkpoint_path) as checkpointer:
            graph = compile_graph(checkpointer)
            ctx = AgentContext(
                settings=settings, db=db, hub=hub, llm=llm, validator=validator, simulator=simulator, github=github
            )
            runner = AgentRunner(ctx, graph, checkpointer)
            app.state.settings = settings
            app.state.db = db
            app.state.hub = hub
            app.state.llm = llm
            app.state.github = github
            app.state.simulator = simulator
            app.state.checkpointer = checkpointer
            app.state.graph = graph
            app.state.runner = runner
            await runner.recover()
            logger.info(
                "AegisCI %s ready · mode=%s · llm=%s · github=%s",
                __version__, settings.mode, llm.describe, "on" if github else "off",
            )
            try:
                yield
            finally:
                await runner.shutdown()
                await hub.close()
                if github is not None:
                    await github.close()
                app.state.checkpointer = None
        await db.dispose()

    app = FastAPI(
        title="AegisCI",
        version=__version__,
        description="Autonomous self-healing CI/CD agent (PS-3): GitHub webhooks, LangGraph, HITL, live streaming.",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_origin_regex=r"https?://(localhost|127\.0\.0\.1|\[::1\])(:\d+)?",
        allow_credentials=False,
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=["*"],
    )

    @app.exception_handler(RunConflict)
    async def _conflict(_: Request, exc: RunConflict) -> JSONResponse:
        return JSONResponse({"error": "conflict", "detail": str(exc)}, status_code=409)

    @app.exception_handler(LookupError)
    async def _not_found(_: Request, exc: LookupError) -> JSONResponse:
        return JSONResponse({"error": "not_found", "detail": str(exc)}, status_code=404)

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception) -> JSONResponse:
        if isinstance(exc, (HTTPException, RequestValidationError)):
            raise exc
        error_id = uuid.uuid4().hex[:12]
        logger.exception("unhandled error %s on %s %s", error_id, request.method, request.url.path)
        return JSONResponse({"error": "internal_error", "error_id": error_id}, status_code=500)

    app.include_router(health.router)
    app.include_router(webhooks.router)
    app.include_router(runs.router)
    app.include_router(simulate.router)
    app.include_router(stream.router)

    @app.get("/", include_in_schema=False)
    async def root() -> dict[str, str]:
        return {"name": "AegisCI", "version": __version__, "docs": "/docs", "health": "/health"}

    return app


app = create_app()
