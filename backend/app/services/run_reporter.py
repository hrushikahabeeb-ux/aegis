"""Single write path for run state.

Every node, the simulator and the webhook pipeline report progress through a
:class:`RunReporter`. Each call (1) persists to SQLite, (2) publishes a rich
WebSocket envelope and (3) emits the dashboard reducer actions over SSE. This
is what guarantees that simulation and live GitHub runs produce identical
database records and event schemas.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select

from app import catalog
from app.database import AgentStepRecord, AuditLog, Database, LogLine, PipelineRun, StageRun, utcnow
from app.schemas import FRONTEND_PHASE, TERMINAL_STATUSES, RunStatus
from app.ws_manager import EventHub

_RUN_LOCKS: dict[int, asyncio.Lock] = {}


def _epoch_ms(dt: datetime | None = None) -> int:
    return int((dt or datetime.now(timezone.utc)).timestamp() * 1000)


def _as_aware(dt: datetime | None) -> datetime | None:
    if dt is not None and dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


class RunReporter:
    """Persist-and-broadcast facade bound to one pipeline run."""

    def __init__(self, db: Database, hub: EventHub, run_id: int, *, speed: float = 1.0, paced: bool = True) -> None:
        self.db = db
        self.hub = hub
        self.run_id = run_id
        self.speed = max(speed, 0.05)
        self.paced = paced
        self._lock = _RUN_LOCKS.setdefault(run_id, asyncio.Lock())
        self._step_log_counts: dict[str, int] = {}
        self._step_started: dict[str, float] = {}

    # --------------------------------------------------------------- creation
    @classmethod
    async def create_run(
        cls,
        db: Database,
        hub: EventHub,
        *,
        source: str,
        scenario_id: str,
        speed: float = 1.0,
        paced: bool = True,
        **fields: Any,
    ) -> RunReporter:
        thread_id = f"run-{uuid.uuid4().hex}"
        async with db.sessionmaker() as session:
            run = PipelineRun(
                source=source,
                scenario_id=scenario_id,
                thread_id=thread_id,
                status=RunStatus.RUNNING.value,
                **fields,
            )
            session.add(run)
            await session.flush()
            for pos, st in enumerate(catalog.stages()):
                session.add(StageRun(run_id=run.id, stage_id=st["id"], label=st["label"], position=pos))
            for pos, step in enumerate(catalog.agent_steps()):
                session.add(
                    AgentStepRecord(run_id=run.id, step_id=step["id"], title=step["title"], position=pos, logs=[])
                )
            session.add(AuditLog(run_id=run.id, actor="system", action="run.created", detail={"source": source}))
            await session.commit()
            run_id = run.id
            created = run.created_at

        reporter = cls(db, hub, run_id, speed=speed, paced=paced)
        await hub.publish(
            "run.created",
            run_id,
            {
                "source": source,
                "scenario_id": scenario_id,
                "thread_id": thread_id,
                "stages": catalog.stages(),
                "steps": catalog.agent_steps(),
                **{k: v for k, v in fields.items() if isinstance(v, (str, int, float, bool, type(None)))},
            },
            actions=[
                {"type": "start", "scenarioId": scenario_id, "now": _epoch_ms(_as_aware(created))},
                {
                    "type": "run",
                    "runId": run_id,
                    "source": source,
                    "repo": fields.get("repo"),
                    "branch": fields.get("head_branch"),
                    "workflowUrl": fields.get("github_run_url"),
                    "commit": {
                        "sha": (fields.get("head_sha") or "")[:7],
                        "message": (fields.get("commit_message") or "").split("\n", 1)[0][:200],
                        "author": fields.get("author") or "",
                    },
                },
            ],
        )
        return reporter

    # ----------------------------------------------------------------- pacing
    async def sleep(self, ms: float) -> None:
        if self.paced and ms > 0:
            await asyncio.sleep(ms / 1000.0 / self.speed)

    # ------------------------------------------------------------------ reads
    async def get_run(self) -> PipelineRun:
        async with self.db.sessionmaker() as session:
            run = await session.get(PipelineRun, self.run_id)
            if run is None:
                raise LookupError(f"run {self.run_id} not found")
            return run

    async def stage_statuses(self) -> dict[str, str]:
        async with self.db.sessionmaker() as session:
            rows = (await session.execute(select(StageRun).where(StageRun.run_id == self.run_id))).scalars().all()
            return {row.stage_id: row.status for row in rows}

    async def step_statuses(self) -> dict[str, str]:
        async with self.db.sessionmaker() as session:
            rows = (
                await session.execute(select(AgentStepRecord).where(AgentStepRecord.run_id == self.run_id))
            ).scalars().all()
            return {row.step_id: row.status for row in rows}

    async def step_elapsed_ms(self, step_id: str) -> int | None:
        async with self.db.sessionmaker() as session:
            row = (
                await session.execute(
                    select(AgentStepRecord).where(
                        AgentStepRecord.run_id == self.run_id, AgentStepRecord.step_id == step_id
                    )
                )
            ).scalar_one_or_none()
            started = _as_aware(row.started_at) if row else None
            if started is None:
                return None
            return int((utcnow() - started).total_seconds() * 1000)

    # ------------------------------------------------------------------ writes
    async def update_run(self, **fields: Any) -> None:
        async with self._lock, self.db.sessionmaker() as session:
            run = await session.get(PipelineRun, self.run_id)
            if run is None:
                return
            for key, value in fields.items():
                setattr(run, key, value)
            await session.commit()

    async def set_stage(self, stage_id: str, status: str, ms: int | None = None) -> None:
        async with self._lock, self.db.sessionmaker() as session:
            row = (
                await session.execute(
                    select(StageRun).where(StageRun.run_id == self.run_id, StageRun.stage_id == stage_id)
                )
            ).scalar_one_or_none()
            if row is not None:
                row.status = status
                if ms is not None:
                    row.duration_ms = ms
                await session.commit()
        action: dict[str, Any] = {"type": "stage", "id": stage_id, "status": status}
        if ms is not None:
            action["ms"] = ms
        await self.hub.publish(
            "stage.update",
            self.run_id,
            {"stage_id": stage_id, "status": status, "duration_ms": ms},
            actions=[action],
        )

    async def set_phase(self, status: RunStatus, **extra: Any) -> None:
        now = utcnow()
        async with self._lock, self.db.sessionmaker() as session:
            run = await session.get(PipelineRun, self.run_id)
            if run is None:
                return
            run.status = status.value
            if status == RunStatus.FAILED and run.failed_at is None:
                run.failed_at = now
            if status in TERMINAL_STATUSES:
                run.completed_at = now
                failed_at = _as_aware(run.failed_at) or now
                run.mttr_ms = int((now - failed_at).total_seconds() * 1000)
            for key, value in extra.items():
                setattr(run, key, value)
            await session.commit()
            mttr = run.mttr_ms
        phase = FRONTEND_PHASE[status]
        action: dict[str, Any] = {"type": "phase", "phase": phase}
        if phase in ("failed", "healed", "rolledback"):
            action["now"] = _epoch_ms(now)
        await self.hub.publish(
            "run.phase",
            self.run_id,
            {"status": status.value, "phase": phase, "mttr_ms": mttr, **{k: v for k, v in extra.items() if k != "error"}},
            actions=[action],
        )

    # ---------------------------------------------------------- agent steps
    async def _update_step(self, step_id: str, **fields: Any) -> list[dict[str, Any]]:
        async with self._lock, self.db.sessionmaker() as session:
            row = (
                await session.execute(
                    select(AgentStepRecord).where(
                        AgentStepRecord.run_id == self.run_id, AgentStepRecord.step_id == step_id
                    )
                )
            ).scalar_one_or_none()
            if row is None:
                return []
            append = fields.pop("_append_log", None)
            if append is not None:
                row.logs = [*(row.logs or []), append]
            for key, value in fields.items():
                setattr(row, key, value)
            await session.commit()
            return list(row.logs or [])

    async def step_start(self, step_id: str) -> None:
        self._step_log_counts[step_id] = 0
        self._step_started[step_id] = time.monotonic()
        await self._update_step(step_id, status="active", started_at=utcnow())
        await self.hub.publish(
            "agent.step",
            self.run_id,
            {"step_id": step_id, "title": catalog.agent_step_title(step_id), "status": "active"},
            actions=[{"type": "step", "id": step_id, "patch": {"status": "active", "revealed": 0}}],
        )

    async def step_log(self, step_id: str, kind: str, text: str) -> None:
        entry = {"kind": kind, "text": text, "ts": utcnow().isoformat()}
        logs = await self._update_step(step_id, _append_log=entry)
        revealed = len(logs)
        self._step_log_counts[step_id] = revealed
        await self.hub.publish(
            "agent.log",
            self.run_id,
            {"step_id": step_id, "kind": kind, "text": text, "index": revealed - 1},
            actions=[
                {"type": "agentLog", "id": step_id, "kind": kind, "text": text},
                {"type": "step", "id": step_id, "patch": {"revealed": revealed}},
            ],
        )

    async def step_done(self, step_id: str, latency_ms: int | None = None) -> None:
        if latency_ms is None:
            started = self._step_started.get(step_id)
            latency_ms = int((time.monotonic() - started) * 1000) if started else 0
        await self._update_step(step_id, status="done", latency_ms=latency_ms, finished_at=utcnow())
        await self.hub.publish(
            "agent.step",
            self.run_id,
            {"step_id": step_id, "status": "done", "latency_ms": latency_ms},
            actions=[{"type": "step", "id": step_id, "patch": {"status": "done", "latencyMs": latency_ms}}],
        )

    async def step_skip(self, step_id: str) -> None:
        await self._update_step(step_id, status="skipped", finished_at=utcnow())
        await self.hub.publish(
            "agent.step",
            self.run_id,
            {"step_id": step_id, "status": "skipped"},
            actions=[{"type": "step", "id": step_id, "patch": {"status": "skipped"}}],
        )

    async def step_reveal(self, step_id: str, revealed: int) -> None:
        """Advance the dashboard reveal counter without adding a log (verify progress)."""
        await self.hub.publish(
            "agent.step",
            self.run_id,
            {"step_id": step_id, "status": "active", "revealed": revealed},
            actions=[{"type": "step", "id": step_id, "patch": {"revealed": revealed}}],
        )

    async def stream_step(self, step_id: str, logs: list[dict[str, str]], total_ms: int) -> None:
        """Replay a scripted step at the same cadence the dashboard's own simulation uses."""
        per = total_ms / (len(logs) + 1)
        await self.step_start(step_id)
        for entry in logs:
            await self.sleep(per)
            await self.step_log(step_id, entry["kind"], entry["text"])
        await self.sleep(per)
        await self.step_done(step_id, total_ms)

    # --------------------------------------------------------------- CI logs
    async def log_lines(
        self, stage_id: str, lines: list[dict[str, str]], phase: str = "original", total: int | None = None
    ) -> None:
        if not lines:
            return
        async with self._lock, self.db.sessionmaker() as session:
            for seq, line in enumerate(lines):
                session.add(
                    LogLine(
                        run_id=self.run_id,
                        stage_id=stage_id,
                        phase=phase,
                        seq=seq,
                        level=line.get("level", "info"),
                        text=line.get("text", ""),
                    )
                )
            await session.commit()
        clean = [{"level": line.get("level", "info"), "text": line.get("text", "")} for line in lines]
        await self.hub.publish(
            "log.line",
            self.run_id,
            {"stage_id": stage_id, "phase": phase, "lines": clean, "total": total},
            actions=[{"type": "logs", "stage": stage_id, "phase": phase, "lines": clean, "total": total}],
        )

    # -------------------------------------------------------- agent payloads
    async def set_diagnosis(self, diagnosis: dict[str, Any], risk: dict[str, Any]) -> None:
        await self.update_run(diagnosis=diagnosis, risk=risk)
        await self.hub.publish(
            "diagnosis",
            self.run_id,
            {"diagnosis": diagnosis, "risk": risk},
            actions=[{"type": "diagnosis", "diagnosis": diagnosis, "risk": risk}],
        )

    async def set_patch(self, patch: dict[str, Any], validation: dict[str, Any]) -> None:
        public_patch = {k: v for k, v in patch.items() if k not in ("original_content", "new_content")}
        await self.update_run(patch=patch, validation=validation)
        await self.hub.publish("validation", self.run_id, validation)
        await self.hub.publish(
            "patch",
            self.run_id,
            public_patch,
            actions=[
                {"type": "patch", "patch": public_patch, "checks": validation.get("checks", [])},
                {"type": "patchReady"},
            ],
        )

    async def pr_event(self, name: str, data: dict[str, Any]) -> None:
        """``pr.opened`` / ``pr.merged``: WebSocket envelope plus a dashboard ``pr`` action."""
        action = {"type": "pr", "number": data.get("number"), "url": data.get("url")}
        if data.get("merge_sha"):
            action["mergeSha"] = data["merge_sha"]
        if data.get("branch"):
            action["branch"] = data["branch"]
        await self.hub.publish(name, self.run_id, data, actions=[action])

    async def audit(self, action: str, actor: str = "system", detail: dict[str, Any] | None = None) -> None:
        async with self.db.sessionmaker() as session:
            session.add(AuditLog(run_id=self.run_id, actor=actor, action=action, detail=detail or {}))
            await session.commit()

    async def event(self, name: str, data: dict[str, Any]) -> None:
        await self.hub.publish(name, self.run_id, data)
