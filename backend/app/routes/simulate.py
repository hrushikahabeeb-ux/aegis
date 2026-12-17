"""Simulation mode endpoints, plus the dashboard's ``/api/inject`` alias."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, status

from app.agent.runner import AgentRunner
from app.deps import get_hub, get_runner, get_simulator
from app.schemas import ActionAccepted, InjectRequest, ScenarioInfo, SimulateRequest
from app.services.simulator_service import SimulatorService
from app.ws_manager import EventHub

router = APIRouter(prefix="/api", tags=["simulation"])


@router.get("/scenarios", response_model=list[ScenarioInfo])
async def list_scenarios(simulator: SimulatorService = Depends(get_simulator)) -> list[ScenarioInfo]:
    return [ScenarioInfo(**s) for s in simulator.list_scenarios()]


@router.post("/simulate", response_model=ActionAccepted, status_code=status.HTTP_202_ACCEPTED)
async def simulate(body: SimulateRequest, runner: AgentRunner = Depends(get_runner)) -> ActionAccepted:
    run_id = await runner.start_simulation(body.scenario_id, body.speed)
    return ActionAccepted(run_id=run_id, status="running", message=f"simulating {body.scenario_id}")


@router.post("/inject", response_model=ActionAccepted, status_code=status.HTTP_202_ACCEPTED)
async def inject(body: InjectRequest, runner: AgentRunner = Depends(get_runner)) -> ActionAccepted:
    """Dashboard 'Inject Failure' button in Live mode."""
    run_id = await runner.start_simulation(body.scenario)
    return ActionAccepted(run_id=run_id, status="running", message=f"simulating {body.scenario}")


@router.post("/simulate/reset")
async def simulate_reset(runner: AgentRunner = Depends(get_runner), hub: EventHub = Depends(get_hub)) -> dict[str, Any]:
    """Cancel in-flight runs and return every connected dashboard to idle. History is kept."""
    cancelled = await runner.cancel_active(reason="reset from dashboard")
    await hub.reset()
    return {"ok": True, "cancelled": cancelled}
