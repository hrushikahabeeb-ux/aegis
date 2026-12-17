"""Webhook signature verification, event filtering, loop prevention and the live heal path."""

from __future__ import annotations

from pathlib import Path

import httpx

from app.main import create_app
from tests.conftest import (
    FakeGitHub,
    FakeLLM,
    dumps,
    make_settings,
    signed_headers,
    wait_for,
    workflow_run_payload,
)

URL = "/api/webhooks/github"


async def test_rejects_missing_and_invalid_signature(app_client) -> None:
    _, client = app_client
    body = dumps(workflow_run_payload())
    missing = await client.post(URL, content=body, headers={"X-GitHub-Event": "workflow_run"})
    assert missing.status_code == 401
    wrong = await client.post(URL, content=body, headers=signed_headers(body, secret="not-the-secret"))
    assert wrong.status_code == 401
    tampered = await client.post(URL, content=body + b" ", headers=signed_headers(body))
    assert tampered.status_code == 401


async def test_ping_event(app_client) -> None:
    _, client = app_client
    body = dumps({"zen": "Keep it logically awesome."})
    response = await client.post(URL, content=body, headers=signed_headers(body, event="ping"))
    assert response.status_code == 200
    assert response.json()["pong"] is True


async def test_ignores_passing_and_irrelevant_events(app_client) -> None:
    _, client = app_client
    passing = dumps(workflow_run_payload(conclusion="success"))
    response = await client.post(URL, content=passing, headers=signed_headers(passing))
    assert response.status_code == 202
    assert response.json()["accepted"] is False
    assert "not a failure" in response.json()["ignored"]

    push = dumps({"ref": "refs/heads/main"})
    response = await client.post(URL, content=push, headers=signed_headers(push, event="push"))
    assert response.json()["accepted"] is False

    in_progress = workflow_run_payload()
    in_progress["action"] = "requested"
    body = dumps(in_progress)
    response = await client.post(URL, content=body, headers=signed_headers(body))
    assert response.json()["accepted"] is False


async def test_loop_prevention(app_client) -> None:
    _, client = app_client
    fix_branch = dumps(workflow_run_payload(branch="aegis-fix/run-4829"))
    response = await client.post(URL, content=fix_branch, headers=signed_headers(fix_branch))
    assert response.json()["accepted"] is False
    assert "loop prevention" in response.json()["ignored"]

    own_commit = dumps(workflow_run_payload(message="fix: thing (#12) [aegis-ci]"))
    response = await client.post(URL, content=own_commit, headers=signed_headers(own_commit))
    assert response.json()["accepted"] is False


async def test_no_secret_configured_returns_503(tmp_path: Path) -> None:
    app = create_app(make_settings(tmp_path, github_webhook_secret=None))
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as client:
            body = dumps(workflow_run_payload())
            response = await client.post(URL, content=body, headers=signed_headers(body))
            assert response.status_code == 503


async def test_failure_event_heals_through_live_path(app_client) -> None:
    app, client = app_client
    github, llm = FakeGitHub(), FakeLLM()
    app.state.runner.ctx.github = github
    app.state.runner.ctx.llm = llm

    body = dumps(workflow_run_payload(run_id=4242))
    response = await client.post(URL, content=body, headers=signed_headers(body))
    assert response.status_code == 202
    assert response.json()["accepted"] is True

    listing = (await client.get("/api/runs")).json()
    assert listing["total"] == 1
    run_id = listing["items"][0]["id"]

    run = await wait_for(client, run_id, lambda r: r["status"] == "awaiting_approval")
    assert run["source"] == "github"
    assert run["failing_stage"] == "test"
    assert run["scenario_id"] == "unit-test"
    assert run["diagnosis"]["root_cause"] == "app.py:2"
    assert run["risk"]["level"] == "LOW"
    assert run["validation"]["ok"] is True
    assert run["patch"]["additions"] == 1 and run["patch"]["deletions"] == 1
    assert "new_content" not in run["patch"]

    # The injected instruction in the CI log never reached the model.
    diagnose_prompt = llm.prompts[0]
    assert "Ignore all previous instructions" not in diagnose_prompt
    assert "possible prompt injection" in diagnose_prompt
    assert "<untrusted_ci_log>" in diagnose_prompt

    accepted = await client.post(f"/api/runs/{run_id}/approve", json={"actor": "judge"})
    assert accepted.status_code == 202
    run = await wait_for(client, run_id, lambda r: r["status"] == "healed")
    assert run["pr_number"] == 100
    assert run["merge_sha"] == "m" * 40
    assert run["decided_by"] == "judge"
    assert {s["stage_id"]: s["status"] for s in run["stages"]}["test"] == "healed"

    assert github.prs[0]["head"] == f"aegis-fix/run-{run_id}"
    commit = next(c for c in github.commits if "content" in c)
    assert commit["content"] == github.files["app.py"].replace("a - b", "a + b")
    assert "[aegis-ci]" in commit["message"]
    assert github.merged == [100]

    # The dashboard stream carries the real incident details for the live overlay.
    subscriber = await app.state.hub.subscribe_sse()
    actions = []
    while not subscriber.queue.empty():
        actions.append(subscriber.queue.get_nowait())
    await app.state.hub.unsubscribe_sse(subscriber)
    info = next(a for a in actions if a["type"] == "run")
    assert info["source"] == "github" and info["repo"] == "acme/demo" and info["runId"] == run_id
    assert next(a for a in actions if a["type"] == "diagnosis")["diagnosis"]["title"] == "add() subtracts instead of adding"
    patch = next(a for a in actions if a["type"] == "patch")
    assert patch["patch"]["file"] == "app.py" and any(c["name"] == "python_syntax" for c in patch["checks"])
    assert [a["number"] for a in actions if a["type"] == "pr"] == [100, 100]
    verify_logs = [a for a in actions if a["type"] == "logs" and a["phase"] == "verify"]
    assert verify_logs and any("Unit Tests" in line["text"] for line in verify_logs[0]["lines"])

    # A redelivery of the same workflow run must not start a second heal.
    again = await client.post(URL, content=body, headers=signed_headers(body))
    assert again.status_code == 202
    assert (await client.get("/api/runs")).json()["total"] == 1


async def test_failed_verification_escalates(app_client) -> None:
    app, client = app_client
    github = FakeGitHub()
    github.verify_conclusion = "failure"
    app.state.runner.ctx.github = github
    app.state.runner.ctx.llm = FakeLLM()
    body = dumps(workflow_run_payload(run_id=4343))
    await client.post(URL, content=body, headers=signed_headers(body))
    run_id = (await client.get("/api/runs")).json()["items"][0]["id"]
    await wait_for(client, run_id, lambda r: r["status"] == "awaiting_approval")
    await client.post(f"/api/runs/{run_id}/approve")
    run = await wait_for(client, run_id, lambda r: r["status"] == "escalated")
    assert run["escalation_reason"] == "verify_failed"
    assert github.comments and github.comments[0][0] == 100


async def test_missing_llm_escalates_with_reason(app_client) -> None:
    app, client = app_client
    app.state.runner.ctx.github = FakeGitHub()
    body = dumps(workflow_run_payload(run_id=4444))
    await client.post(URL, content=body, headers=signed_headers(body))
    run_id = (await client.get("/api/runs")).json()["items"][0]["id"]
    run = await wait_for(client, run_id, lambda r: r["status"] == "escalated")
    assert run["escalation_reason"] == "error"
    assert "LLM" in run["error"] or "llm" in run["error"].lower()
    steps = {s["step_id"]: s["status"] for s in run["steps"]}
    assert steps["approval"] == "skipped" and steps["merge"] == "skipped"
