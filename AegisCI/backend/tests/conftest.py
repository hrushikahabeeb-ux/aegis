"""Shared fixtures: an isolated app per test plus offline fakes for GitHub and the LLM."""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
import pytest_asyncio

from app.main import create_app
from tests.fakes import (  # noqa: F401  (re-exported for test modules)
    FAILING_LOG,
    FIXED_APP,
    WEBHOOK_SECRET,
    FakeGitHub,
    FakeLLM,
    dumps,
    make_settings,
    signed_headers,
    workflow_run_payload,
)


@pytest.fixture(autouse=True)
def _isolate_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in ("GITHUB_TOKEN", "GEMINI_API_KEY", "GOOGLE_API_KEY", "OPENAI_API_KEY", "GITHUB_WEBHOOK_SECRET"):
        monkeypatch.delenv(key, raising=False)


@pytest_asyncio.fixture
async def app_client(tmp_path: Path) -> AsyncIterator[tuple[Any, httpx.AsyncClient]]:
    app = create_app(make_settings(tmp_path))
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            yield app, client


async def wait_for(
    client: httpx.AsyncClient, run_id: int, predicate: Callable[[dict[str, Any]], bool], timeout: float = 20.0
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    last: dict[str, Any] = {}
    while time.monotonic() < deadline:
        response = await client.get(f"/api/runs/{run_id}")
        if response.status_code == 200:
            last = response.json()
            if predicate(last):
                return last
        await asyncio.sleep(0.05)
    raise AssertionError(f"timed out waiting on run {run_id}; last status={last.get('status')}")
