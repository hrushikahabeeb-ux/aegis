"""Static catalog shared with the dashboard: pipeline stages, agent steps and demo scenarios.

``data/scenarios.json`` is exported verbatim from the dashboard's
``src/data/scenarios.ts`` so log counts, stage timings and step titles match
the UI one-to-one. Regenerate it with ``scripts/export_scenarios.sh`` if the
frontend data changes.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

DATA_FILE = Path(__file__).resolve().parent / "data" / "scenarios.json"


@lru_cache(maxsize=1)
def _load() -> dict[str, Any]:
    with DATA_FILE.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def stages() -> list[dict[str, Any]]:
    return _load()["stages"]


def stage_ids() -> list[str]:
    return [s["id"] for s in stages()]


def stage(stage_id: str) -> dict[str, Any]:
    for s in stages():
        if s["id"] == stage_id:
            return s
    raise KeyError(stage_id)


def agent_steps() -> list[dict[str, Any]]:
    return _load()["agentSteps"]


def agent_step_title(step_id: str) -> str:
    for s in agent_steps():
        if s["id"] == step_id:
            return s["title"]
    return step_id


def passing_logs() -> dict[str, list[dict[str, str]]]:
    return _load()["passingLogs"]


def scenarios() -> list[dict[str, Any]]:
    return _load()["scenarios"]


def scenario(scenario_id: str) -> dict[str, Any]:
    for s in scenarios():
        if s["id"] == scenario_id:
            return s
    raise KeyError(f"unknown scenario: {scenario_id}")


#: Failing stage of a real GitHub run -> closest dashboard scenario, so the UI
#: picks matching visuals while the WebSocket channel carries the real data.
STAGE_TO_SCENARIO: dict[str, str] = {
    "commit": "missing-dep",
    "build": "missing-dep",
    "test": "unit-test",
    "docker": "dockerfile",
    "deploy": "dockerfile",
}
