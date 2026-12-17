"""Run the backend with in-memory GitHub and LLM fakes.

Used by the end-to-end browser tests to exercise the *live GitHub* code path
(webhook -> diagnose -> patch -> PR -> merge -> verify) without network access
or API keys. Never use this for a real demo.

    python scripts/fake_live_server.py --port 8000 --data-dir /tmp/aegis-fake
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import uvicorn  # noqa: E402

from app.main import create_app  # noqa: E402
from tests.fakes import FakeGitHub, FakeLLM, make_settings  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--data-dir", type=Path, default=Path("/tmp/aegis-fake-live"))
    parser.add_argument("--sim-speed", type=float, default=2.0)
    args = parser.parse_args()

    settings = make_settings(args.data_dir, sim_speed=args.sim_speed, verify_poll_interval_s=1, log_level="INFO")
    app = create_app(settings)
    original = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(application):  # type: ignore[no-untyped-def]
        async with original(application) as state:
            application.state.runner.ctx.github = FakeGitHub()
            application.state.runner.ctx.llm = FakeLLM()
            yield state

    app.router.lifespan_context = lifespan
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
