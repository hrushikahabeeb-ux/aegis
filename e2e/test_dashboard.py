"""Browser tests: the real dashboard driven against the real backend (offline fakes for GitHub/LLM)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from playwright.sync_api import Page, expect

from conftest import Backend, go_live, hold_to_merge, shot

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
from tests.fakes import signed_headers, workflow_run_payload  # noqa: E402


def test_simulated_mode_works_without_backend_connection(page: Page) -> None:
    page.keyboard.press("1")
    expect(page.get_by_text("Hold to Merge & Deploy")).to_be_visible(timeout=30_000)
    hold_to_merge(page)
    expect(page.get_by_text("Recovered in")).to_be_visible(timeout=20_000)


def test_live_unit_test_heal(page: Page, backend: Backend) -> None:
    go_live(page)
    page.keyboard.press("1")
    run = backend.wait_status("awaiting_approval")
    expect(page.get_by_text(f"#run-{run['id']}")).to_be_visible()
    expect(page.get_by_text("datetime.now(timezone.utc)").first).to_be_visible(timeout=10_000)
    expect(page.get_by_text("Naive vs. aware datetime comparison")).to_be_visible()
    shot(page, "live-unit-test-awaiting")
    hold_to_merge(page)
    run = backend.wait_status("healed")
    assert run["pr_number"] == 142
    expect(page.get_by_text("Recovered in")).to_be_visible(timeout=15_000)
    expect(page.get_by_text("PR #142 Merged • Pipeline Healed")).to_be_visible(timeout=10_000)
    shot(page, "live-unit-test-healed")


def test_live_reject_rolls_back(page: Page, backend: Backend) -> None:
    go_live(page)
    page.keyboard.press("2")
    backend.wait_status("awaiting_approval")
    page.get_by_role("button", name="Reject").click()
    run = backend.wait_status("rolledback")
    assert run["pr_number"] is None
    expect(page.get_by_text("Patch rejected · prod stays on last green release")).to_be_visible(timeout=10_000)
    shot(page, "live-missing-dep-rejected")


def test_refresh_mid_run_replays_and_command_palette_approves(page: Page, backend: Backend) -> None:
    go_live(page)
    page.keyboard.press("3")
    run = backend.wait_status("awaiting_approval")
    page.reload(wait_until="networkidle")
    go_live(page)
    expect(page.get_by_text(f"#run-{run['id']}")).to_be_visible()
    expect(page.get_by_text("COPY --from=builder /srv/app/.venv /app/.venv").first).to_be_visible(timeout=10_000)
    expect(page.get_by_text("Hold to Merge & Deploy")).to_be_visible()
    page.keyboard.press("Control+k")
    page.keyboard.type("Approve")
    page.keyboard.press("Enter")
    backend.wait_status("healed")
    expect(page.get_by_text("Recovered in")).to_be_visible(timeout=15_000)


def test_live_reset_cancels_backend_run(page: Page, backend: Backend) -> None:
    go_live(page)
    page.keyboard.press("1")
    backend.wait_status("awaiting_approval")
    page.get_by_role("button", name="Reset simulation").click()
    backend.wait_status("cancelled")


def test_github_incident_renders_real_diagnosis_and_diff(page: Page, backend: Backend) -> None:
    go_live(page)
    payload = workflow_run_payload(run_id=5150, message="feat(math): faster add")
    body = json.dumps(payload).encode()
    assert backend.post("/api/webhooks/github", body, signed_headers(body)) == 202

    expect(page.get_by_text("Unit Tests failed · acme/demo")).to_be_visible(timeout=15_000)
    run = backend.wait_status("awaiting_approval")
    assert run["source"] == "github"
    expect(page.get_by_text("acme/demo").first).to_be_visible()
    expect(page.get_by_text("add() subtracts instead of adding")).to_be_visible(timeout=10_000)
    expect(page.get_by_text("app.py:2")).to_be_visible()
    expect(page.get_by_text("return a + b").first).to_be_visible()
    detail = backend.get(f"/api/runs/{run['id']}")
    parse_logs = next(step["logs"] for step in detail["steps"] if step["step_id"] == "parse")
    assert any("github.get_job_logs" in entry["text"] for entry in parse_logs)
    assert any("prompt injection" in entry["text"] for entry in parse_logs)
    expect(page.get_by_text("new PR · LOW risk")).to_be_visible()
    # The scripted demo content must not leak into a real incident.
    expect(page.get_by_text("Naive vs. aware datetime comparison")).to_have_count(0)
    shot(page, "github-incident-awaiting")

    hold_to_merge(page)
    run = backend.wait_status("healed")
    assert run["pr_number"] == 100
    expect(page.get_by_text("PR #100 merged", exact=True)).to_be_visible(timeout=15_000)
    expect(page.get_by_text("PR #100 Merged • Pipeline Healed")).to_be_visible(timeout=10_000)
    shot(page, "github-incident-healed")
