"""End-to-end simulation: inject -> awaiting_approval -> approve/reject, streaming, durability."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app import catalog
from app.main import create_app
from tests.conftest import make_settings, wait_for


async def test_scenarios_and_health(app_client) -> None:
    _, client = app_client
    scenarios = (await client.get("/api/scenarios")).json()
    assert [s["id"] for s in scenarios] == ["unit-test", "missing-dep", "dockerfile"]
    health = (await client.get("/health")).json()
    assert health["status"] == "ok"
    assert health["mode"] == "simulation"
    assert health["github_token_present"] is False


@pytest.mark.parametrize("scenario_id", ["unit-test", "missing-dep", "dockerfile"])
async def test_simulate_approve_heals(app_client, scenario_id: str) -> None:
    _, client = app_client
    started = await client.post("/api/simulate", json={"scenario_id": scenario_id})
    assert started.status_code == 202
    run_id = started.json()["run_id"]
    assert run_id == 4829

    run = await wait_for(client, run_id, lambda r: r["status"] == "awaiting_approval")
    scenario = catalog.scenario(scenario_id)
    stages = {s["stage_id"]: s["status"] for s in run["stages"]}
    assert stages[scenario["failingStage"]] == "failed"
    steps = {s["step_id"]: s for s in run["steps"]}
    for step_id in ("webhook", "parse", "diagnose", "patch"):
        assert steps[step_id]["status"] == "done"
        assert len(steps[step_id]["logs"]) == len(scenario["agentLogs"][step_id])
    assert steps["approval"]["status"] == "active"
    assert run["risk"]["level"] == scenario["risk"]["level"]
    assert run["validation"]["ok"] is True
    client_diff = [(d["kind"], d.get("oldNo"), d.get("newNo"), d["text"]) for d in scenario["patch"]["diff"] if d["kind"] in ("add", "del")]
    backend_diff = [(d["kind"], d.get("oldNo"), d.get("newNo"), d["text"]) for d in run["patch"]["lines"] if d["kind"] in ("add", "del")]
    assert backend_diff == client_diff

    logs = (await client.get(f"/api/runs/{run_id}/logs")).json()
    assert logs["stages"][scenario["failingStage"]][-1]["text"] == scenario["failLog"][-1]["text"]

    approved = await client.post(f"/api/runs/{run_id}/approval", json={"decision": "approve", "actor": "tester"})
    assert approved.status_code == 202
    run = await wait_for(client, run_id, lambda r: r["status"] == "healed")
    assert run["phase"] == "healed"
    assert run["pr_number"] == scenario["patch"]["pr"]
    assert run["mttr_ms"] and run["mttr_ms"] > 0
    stages = {s["stage_id"]: s["status"] for s in run["stages"]}
    assert stages[scenario["failingStage"]] == "healed"
    assert stages["deploy"] == "healed"
    assert all(s["status"] == "done" for s in run["steps"])

    audit = [a["action"] for a in (await client.get(f"/api/runs/{run_id}/audit")).json()]
    assert "approval.approve" in audit and "pr.merged" in audit and "run.healed" in audit


async def test_reject_rolls_back(app_client) -> None:
    _, client = app_client
    run_id = (await client.post("/api/simulate", json={"scenario_id": "missing-dep"})).json()["run_id"]
    await wait_for(client, run_id, lambda r: r["status"] == "awaiting_approval")
    response = await client.post(f"/api/runs/{run_id}/reject", json={"actor": "reviewer", "comment": "not today"})
    assert response.status_code == 202
    run = await wait_for(client, run_id, lambda r: r["status"] == "rolledback")
    assert run["escalation_reason"] == "rejected"
    steps = {s["step_id"]: s["status"] for s in run["steps"]}
    assert steps["approval"] == steps["merge"] == steps["verify"] == "skipped"
    stages = {s["stage_id"]: s["status"] for s in run["stages"]}
    assert stages["build"] == "rolledback" and stages["deploy"] == "rolledback"
    assert run["pr_number"] is None


async def test_decision_conflicts_and_id_drift(app_client) -> None:
    _, client = app_client
    run_id = (await client.post("/api/simulate", json={"scenario_id": "unit-test"})).json()["run_id"]
    early = await client.post(f"/api/runs/{run_id}/approve")
    assert early.status_code == 409
    await wait_for(client, run_id, lambda r: r["status"] == "awaiting_approval")
    # The dashboard's local run counter can drift; an unknown id resolves to the awaiting run.
    drifted = await client.post("/api/runs/99999/approval", json={"decision": "approve"})
    assert drifted.status_code == 202 and drifted.json()["run_id"] == run_id
    duplicate = await client.post(f"/api/runs/{run_id}/approve")
    assert duplicate.status_code == 409
    await wait_for(client, run_id, lambda r: r["status"] == "healed")
    assert (await client.post("/api/runs/12345/approve")).status_code == 404


async def test_rollback_after_heal(app_client) -> None:
    _, client = app_client
    run_id = (await client.post("/api/inject", json={"scenario": "dockerfile"})).json()["run_id"]
    await wait_for(client, run_id, lambda r: r["status"] == "awaiting_approval")
    await client.post(f"/api/runs/{run_id}/approve")
    await wait_for(client, run_id, lambda r: r["status"] == "healed")
    response = await client.post(f"/api/runs/{run_id}/rollback", json={"actor": "sre"})
    assert response.status_code == 202
    run = (await client.get(f"/api/runs/{run_id}")).json()
    assert run["status"] == "rolledback"
    assert run["escalation_reason"] == "manual_rollback"
    again = await client.post(f"/api/runs/{run_id}/rollback")
    assert again.status_code == 409


async def test_new_simulation_supersedes_and_reset_purges(app_client) -> None:
    app, client = app_client
    first = (await client.post("/api/simulate", json={"scenario_id": "unit-test"})).json()["run_id"]
    second = (await client.post("/api/simulate", json={"scenario_id": "dockerfile"})).json()["run_id"]
    assert second == first + 1
    assert (await client.get(f"/api/runs/{first}")).json()["status"] == "cancelled"
    await wait_for(client, second, lambda r: r["status"] == "awaiting_approval")

    reset = await client.post("/api/simulate/reset")
    assert reset.json()["cancelled"] == 1
    assert (await client.get(f"/api/runs/{second}")).json()["status"] == "cancelled"

    purged = await client.request("DELETE", "/api/runs")
    assert purged.json()["runs_deleted"] == 2
    assert (await client.get("/api/runs")).json()["total"] == 0
    fresh = (await client.post("/api/simulate", json={"scenario_id": "unit-test"})).json()["run_id"]
    assert fresh == 4829


async def test_sse_replay_reconstructs_current_run(app_client) -> None:
    app, client = app_client
    run_id = (await client.post("/api/simulate", json={"scenario_id": "unit-test"})).json()["run_id"]
    await wait_for(client, run_id, lambda r: r["status"] == "awaiting_approval")
    subscriber = await app.state.hub.subscribe_sse()
    actions = []
    while not subscriber.queue.empty():
        actions.append(subscriber.queue.get_nowait())
    await app.state.hub.unsubscribe_sse(subscriber)

    assert actions[0]["type"] == "start" and actions[0]["scenarioId"] == "unit-test"
    reducer = {"start", "stage", "phase", "step", "patchReady", "select", "selectScenario", "reset"}
    detail = {"run", "agentLog", "logs", "diagnosis", "patch", "pr"}
    assert {a["type"] for a in actions} <= reducer | detail
    assert actions[1]["type"] == "run" and actions[1]["runId"] == run_id and actions[1]["source"] == "simulation"
    # Every revealed agent-log index is preceded by its text, so the dashboard can render real logs.
    texts = [a["text"] for a in actions if a["type"] == "agentLog" and a["id"] == "diagnose"]
    assert texts == [entry["text"] for entry in catalog.scenario("unit-test")["agentLogs"]["diagnose"]]
    assert {"type": "patchReady"} in actions
    assert actions[-1] == {"type": "phase", "phase": "awaiting"}
    failing_logs = next(a for a in actions if a["type"] == "logs" and a["stage"] == "test")
    assert failing_logs["total"] == catalog.scenario("unit-test")["rawLogLines"]
    stage_ids = set(catalog.stage_ids())
    assert all(a["id"] in stage_ids for a in actions if a["type"] == "stage")
    revealed = max(a["patch"].get("revealed", 0) for a in actions if a["type"] == "step" and a["id"] == "diagnose")
    assert revealed == len(catalog.scenario("unit-test")["agentLogs"]["diagnose"])


def test_websocket_streams_and_replays(tmp_path: Path) -> None:
    app = create_app(make_settings(tmp_path))
    with TestClient(app) as client:
        run_id = client.post("/api/simulate", json={"scenario_id": "unit-test"}).json()["run_id"]
        with client.websocket_connect("/ws/live") as ws:
            hello = ws.receive_json()
            assert hello["event"] == "hello"
            seen: list[str] = []
            while "approval.requested" not in seen:
                message = ws.receive_json()
                seen.append(message["event"])
                assert message["run_id"] == run_id
            assert {"run.created", "stage.update", "agent.step", "agent.log", "diagnosis", "patch", "validation"} <= set(seen)
            ws.send_json({"type": "ping"})
            while (message := ws.receive_json())["event"] != "pong":
                pass

        with client.websocket_connect(f"/ws/runs/{run_id}") as ws:
            hello = ws.receive_json()
            assert hello["data"]["replaying"] > 10
            first = ws.receive_json()
            assert first["replay"] is True and first["event"] == "run.created"


async def test_paused_run_survives_restart(tmp_path: Path) -> None:
    """The HITL checkpoint lives in SQLite: approve after a full process restart."""
    settings = make_settings(tmp_path)
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as client:
            run_id = (await client.post("/api/simulate", json={"scenario_id": "missing-dep"})).json()["run_id"]
            await wait_for(client, run_id, lambda r: r["status"] == "awaiting_approval")

    restarted = create_app(make_settings(tmp_path))
    async with restarted.router.lifespan_context(restarted):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=restarted), base_url="http://t") as client:
            assert (await client.get(f"/api/runs/{run_id}")).json()["status"] == "awaiting_approval"
            assert (await client.post(f"/api/runs/{run_id}/approve")).status_code == 202
            run = await wait_for(client, run_id, lambda r: r["status"] == "healed")
            assert run["pr_number"] == catalog.scenario("missing-dep")["patch"]["pr"]
