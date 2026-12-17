"""Start the backend (offline GitHub/LLM fakes) and the dashboard, then hand pytest a browser page."""

from __future__ import annotations

import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from playwright.sync_api import Browser, Page, sync_playwright

ROOT = Path(__file__).resolve().parent.parent
BACKEND = ROOT / "backend"
FRONTEND = ROOT / "frontend"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _wait_http(url: str, timeout: float = 60.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=2):
                return
        except Exception:
            time.sleep(0.3)
    raise RuntimeError(f"{url} did not come up")


def _python() -> str:
    for candidate in (BACKEND / ".venv" / "bin" / "python", BACKEND / ".venv" / "Scripts" / "python.exe"):
        if candidate.exists():
            return str(candidate)
    return sys.executable


def _spawn(cmd: list[str], *, cwd: Path, env: dict[str, str], quiet: bool = False) -> subprocess.Popen[bytes]:
    """Start a child in its own process group so teardown also stops its children."""
    return subprocess.Popen(
        cmd,
        cwd=cwd,
        env=env,
        stdout=subprocess.DEVNULL if quiet else None,
        stderr=subprocess.DEVNULL if quiet else None,
        start_new_session=os.name != "nt",
    )


def _stop(proc: subprocess.Popen[bytes]) -> None:
    try:
        if os.name != "nt":
            os.killpg(proc.pid, signal.SIGTERM)
        else:
            proc.terminate()
        proc.wait(timeout=10)
    except (ProcessLookupError, subprocess.TimeoutExpired):
        if os.name != "nt":
            os.killpg(proc.pid, signal.SIGKILL)


class Backend:
    def __init__(self, url: str) -> None:
        self.url = url

    def get(self, path: str) -> Any:
        with urllib.request.urlopen(self.url + path, timeout=5) as r:
            return json.load(r)

    def post(self, path: str, body: bytes, headers: dict[str, str]) -> int:
        req = urllib.request.Request(self.url + path, data=body, headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status

    def latest(self) -> dict[str, Any] | None:
        items = self.get("/api/runs?limit=1")["items"]
        return items[0] if items else None

    def wait_status(self, status: str, timeout: float = 45.0) -> dict[str, Any]:
        deadline = time.monotonic() + timeout
        run = None
        while time.monotonic() < deadline:
            run = self.latest()
            if run and run["status"] == status:
                return run
            time.sleep(0.25)
        raise AssertionError(f"latest run never reached {status}; last={run and run['status']}")


@pytest.fixture(scope="session")
def backend() -> Iterator[Backend]:
    port = _free_port()
    data_dir = Path(tempfile.mkdtemp(prefix="aegis-e2e-"))
    env = {**os.environ, "PYTHONPATH": str(BACKEND)}
    for key in ("GITHUB_TOKEN", "GEMINI_API_KEY", "GOOGLE_API_KEY", "OPENAI_API_KEY"):
        env.pop(key, None)
    proc = _spawn(
        [_python(), "scripts/fake_live_server.py", "--port", str(port), "--data-dir", str(data_dir), "--sim-speed", "4"],
        cwd=BACKEND,
        env=env,
    )
    try:
        _wait_http(f"http://127.0.0.1:{port}/health")
        yield Backend(f"http://127.0.0.1:{port}")
    finally:
        _stop(proc)
        shutil.rmtree(data_dir, ignore_errors=True)


@pytest.fixture(scope="session")
def dashboard(backend: Backend) -> Iterator[str]:
    port = _free_port()
    env = {**os.environ, "VITE_AEGIS_API_URL": backend.url}
    vite = FRONTEND / "node_modules" / "vite" / "bin" / "vite.js"
    if not vite.exists():
        raise RuntimeError("run `npm install` in frontend/ first")
    # --bypass-lock lets the suite run while you also have `npm run dev` open.
    proc = _spawn(
        ["node", str(vite), "--port", str(port), "--strictPort", "--host", "127.0.0.1", "--bypass-lock"],
        cwd=FRONTEND,
        env=env,
        quiet=True,
    )
    try:
        _wait_http(f"http://127.0.0.1:{port}/")
        yield f"http://127.0.0.1:{port}"
    finally:
        _stop(proc)


@pytest.fixture(scope="session")
def browser() -> Iterator[Browser]:
    with sync_playwright() as p:
        chrome = os.environ.get("AEGIS_E2E_CHROME")
        b = p.chromium.launch(executable_path=chrome, args=["--no-sandbox"]) if chrome else p.chromium.launch()
        yield b
        b.close()


SHOTS = Path(__file__).resolve().parent / "screenshots"


@pytest.fixture
def page(browser: Browser, dashboard: str, backend: Backend) -> Iterator[Page]:
    backend.post("/api/simulate/reset", b"{}", {"Content-Type": "application/json"})
    context = browser.new_context(viewport={"width": 1600, "height": 1000})
    pg = context.new_page()
    errors: list[str] = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    pg.goto(dashboard, wait_until="networkidle")
    pg.errors = errors  # type: ignore[attr-defined]
    yield pg
    context.close()
    assert not [e for e in errors if "favicon" not in e], errors


def go_live(page: Page) -> None:
    page.get_by_title("Stream real events from the FastAPI backend").click()
    page.get_by_text("Live backend connected").wait_for(timeout=10_000)


def hold_to_merge(page: Page) -> None:
    button = page.get_by_text("Hold to Merge & Deploy")
    button.wait_for(timeout=15_000)
    button.scroll_into_view_if_needed()
    box = button.bounding_box()
    assert box
    cx, cy = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    # Toasts can sit over the button for a few seconds; wait until it is the topmost element.
    page.wait_for_function(
        "([x, y]) => !!document.elementFromPoint(x, y)?.closest('[data-cursor=\"HOLD\"]')",
        arg=[cx, cy],
        timeout=12_000,
    )
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.mouse.down()
    page.wait_for_timeout(1600)
    page.mouse.up()


def shot(page: Page, name: str) -> None:
    SHOTS.mkdir(exist_ok=True)
    page.screenshot(path=str(SHOTS / f"{name}.png"))
