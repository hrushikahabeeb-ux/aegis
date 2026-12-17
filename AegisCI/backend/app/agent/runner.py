"""Orchestrates agent runs: starts, resumes, cancels and recovers LangGraph threads.

Each run executes in a tracked background task so HTTP handlers return
immediately. The approval interrupt is answered with ``Command(resume=...)``
on the run's checkpointed thread, which also survives server restarts.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from datetime import datetime, timezone
from typing import Any

from langgraph.types import Command
from sqlalchemy import delete, func, select

from app import catalog
from app.agent.state import AegisState, AgentContext, Mode
from app.database import AgentStepRecord, AuditLog, LogLine, PipelineRun, StageRun
from app.schemas import TERMINAL_STATUSES, HITLResume, RunStatus
from app.services.github_service import GitHubError, JobInfo
from app.services.run_reporter import RunReporter

logger = logging.getLogger(__name__)

FAILED_CONCLUSIONS = {"failure", "timed_out", "startup_failure"}


class RunConflict(RuntimeError):
    """The requested action is not valid in the run's current state."""


class AgentRunner:
    def __init__(self, ctx: AgentContext, graph: Any, checkpointer: Any) -> None:
        self.ctx = ctx
        self.graph = graph
        self.checkpointer = checkpointer
        self._tasks: dict[int, asyncio.Task[None]] = {}
        self._deciding: set[int] = set()

    # ------------------------------------------------------------ helpers
    @staticmethod
    def _config(thread_id: str) -> dict[str, Any]:
        return {"configurable": {"thread_id": thread_id}, "recursion_limit": 40}

    def active_count(self) -> int:
        return sum(1 for t in self._tasks.values() if not t.done())

    def _spawn(self, run_id: int, coro: Any) -> None:
        task = asyncio.create_task(self._guard(run_id, coro), name=f"aegis-run-{run_id}")
        self._tasks[run_id] = task
        task.add_done_callback(lambda t, rid=run_id: self._tasks.pop(rid, None) if self._tasks.get(rid) is t else None)

    async def _guard(self, run_id: int, coro: Any) -> None:
        try:
            await coro
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.exception("run %s crashed", run_id)
            reporter = RunReporter(self.ctx.db, self.ctx.hub, run_id, paced=False)
            with contextlib.suppress(Exception):
                await reporter.set_phase(RunStatus.ERROR, error=f"{type(exc).__name__}: {exc}")
                await reporter.event("run.error", {"error": str(exc)})

    async def _invoke(self, thread_id: str, payload: Any) -> None:
        await self.graph.ainvoke(payload, config=self._config(thread_id), context=self.ctx)

    # ---------------------------------------------------------- simulation
    async def start_simulation(self, scenario_id: str, speed: float | None = None) -> int:
        sim = self.ctx.simulator
        sim.scenario(scenario_id)  # validates id
        speed = speed or self.ctx.settings.sim_speed
        await self.cancel_active(reason="superseded by a new simulation")
        reporter = await RunReporter.create_run(
            self.ctx.db, self.ctx.hub, source=Mode.SIMULATION.value, scenario_id=scenario_id,
            speed=speed, paced=True, **sim.run_fields(scenario_id),
        )
        run = await reporter.get_run()
        state: AegisState = {
            "run_id": run.id, "mode": Mode.SIMULATION.value, "scenario_id": scenario_id, "speed": speed,
            "repo": run.repo, "head_sha": run.head_sha, "head_branch": run.head_branch, "base_branch": run.base_branch,
            "github_run_id": None, "commit_message": run.commit_message,
            "failing_stage": run.failing_stage, "failing_job": run.failing_job,
        }

        async def flow() -> None:
            await sim.play_ci_run(reporter, scenario_id)
            await reporter.set_phase(RunStatus.FAILED)
            await reporter.sleep(700)
            await reporter.set_phase(RunStatus.AGENT)
            await self._invoke(run.thread_id, state)

        self._spawn(run.id, flow())
        return run.id

    # --------------------------------------------------------------- github
    async def start_github(self, payload: dict[str, Any]) -> tuple[int | None, str]:
        """Start healing a failed ``workflow_run``. Returns ``(run_id, reason)``."""
        settings = self.ctx.settings
        gh = self.ctx.github
        if gh is None:
            return None, "GITHUB_TOKEN not configured"
        wr = payload["workflow_run"]
        repo = payload["repository"]["full_name"]
        gh_run_id = int(wr["id"])
        head_sha = wr["head_sha"]

        async with self.ctx.db.sessionmaker() as session:
            duplicate = (
                await session.execute(select(PipelineRun.id).where(PipelineRun.github_run_id == gh_run_id))
            ).first()
            if duplicate:
                return None, f"workflow run {gh_run_id} already handled by run #{duplicate[0]}"
            attempts = (
                await session.execute(
                    select(func.count()).select_from(PipelineRun).where(
                        PipelineRun.head_sha == head_sha, PipelineRun.source == Mode.GITHUB.value
                    )
                )
            ).scalar_one()
            if attempts >= settings.max_heal_attempts_per_sha:
                return None, f"heal attempts for {head_sha[:7]} exhausted ({attempts})"
            ours = (await session.execute(select(PipelineRun.id).where(PipelineRun.merge_sha == head_sha))).first()
            if ours:
                return None, f"{head_sha[:7]} is an AegisCI merge (run #{ours[0]}); verification handles it"

        jobs = await gh.list_jobs(repo, gh_run_id)
        stage_order = catalog.stage_ids()
        failed_jobs = sorted(
            (j for j in jobs if j.conclusion in FAILED_CONCLUSIONS),
            key=lambda j: stage_order.index(j.stage_id),
        )
        failing = failed_jobs[0] if failed_jobs else None
        failing_stage = failing.stage_id if failing else "build"
        scenario_id = catalog.STAGE_TO_SCENARIO[failing_stage]
        head_commit = wr.get("head_commit") or {}

        reporter = await RunReporter.create_run(
            self.ctx.db, self.ctx.hub, source=Mode.GITHUB.value, scenario_id=scenario_id, paced=False,
            repo=repo, head_branch=wr.get("head_branch"), base_branch=payload["repository"].get("default_branch") or "main",
            head_sha=head_sha, commit_message=(head_commit.get("message") or "")[:2000],
            author=(head_commit.get("author") or {}).get("name"), github_run_id=gh_run_id,
            github_run_url=wr.get("html_url"), workflow_name=wr.get("name"), failing_stage=failing_stage,
            failing_job=failing.name if failing else None, exit_code=1,
        )
        run = await reporter.get_run()
        state: AegisState = {
            "run_id": run.id, "mode": Mode.GITHUB.value, "scenario_id": scenario_id, "speed": 1.0,
            "repo": repo, "head_sha": head_sha, "head_branch": run.head_branch, "base_branch": run.base_branch,
            "github_run_id": gh_run_id, "commit_message": run.commit_message,
            "failing_stage": failing_stage, "failing_job": failing.name if failing else None,
            "failed_job_id": failing.id if failing else None,
        }

        async def flow() -> None:
            await self._play_github_stages(reporter, jobs, failing_stage)
            await reporter.set_phase(RunStatus.FAILED)
            await asyncio.sleep(0.5)
            await reporter.set_phase(RunStatus.AGENT)
            await self._invoke(run.thread_id, state)

        self._spawn(run.id, flow())
        return run.id, "accepted"

    @staticmethod
    async def _play_github_stages(reporter: RunReporter, jobs: list[JobInfo], failing_stage: str) -> None:
        """Replay the finished GitHub run onto the dashboard's five stages."""
        order = catalog.stage_ids()
        fail_idx = order.index(failing_stage)
        for i, stage_id in enumerate(order):
            stage_jobs = [j for j in jobs if j.stage_id == stage_id]
            ms = sum(j.duration_ms or 0 for j in stage_jobs) or None
            if i < fail_idx:
                status = "passed"
            elif i == fail_idx:
                status = "failed"
            else:
                status = "halted"
            if status != "halted":
                await reporter.set_stage(stage_id, "running")
                await asyncio.sleep(0.15)
            await reporter.set_stage(stage_id, status, ms)

    # ------------------------------------------------------------ decisions
    async def _pending_interrupt(self, thread_id: str) -> bool:
        snapshot = await self.graph.aget_state(self._config(thread_id))
        return any(task.interrupts for task in snapshot.tasks)

    async def resolve_run(self, run_id: int, *, awaiting_only: bool = False) -> PipelineRun:
        """Find a run by id; if it does not exist (dashboard counter drift) fall back to the latest awaiting run."""
        async with self.ctx.db.sessionmaker() as session:
            run = await session.get(PipelineRun, run_id)
            if run is not None and (not awaiting_only or run.status == RunStatus.AWAITING_APPROVAL.value):
                return run
            fallback = (
                await session.execute(
                    select(PipelineRun)
                    .where(PipelineRun.status == RunStatus.AWAITING_APPROVAL.value)
                    .order_by(PipelineRun.id.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
            if fallback is not None and awaiting_only:
                return fallback
            if run is not None:
                return run
        raise LookupError(f"run {run_id} not found")

    async def decide(self, run_id: int, decision: str, actor: str, comment: str | None = None) -> PipelineRun:
        run = await self.resolve_run(run_id, awaiting_only=True)
        if run.status != RunStatus.AWAITING_APPROVAL.value:
            raise RunConflict(f"run {run.id} is {run.status}, not awaiting approval")
        if run.id in self._deciding:
            raise RunConflict(f"run {run.id} already has a decision in progress")
        if not await self._pending_interrupt(run.thread_id):
            raise RunConflict(f"run {run.id} has no pending approval checkpoint")
        self._deciding.add(run.id)
        resume = HITLResume(
            decision=decision, actor=actor, comment=comment, decided_at=datetime.now(timezone.utc).isoformat()  # type: ignore[arg-type]
        ).model_dump()

        async def flow() -> None:
            try:
                await self._invoke(run.thread_id, Command(resume=resume))
            finally:
                self._deciding.discard(run.id)

        self._spawn(run.id, flow())
        return run

    async def rollback(self, run_id: int, actor: str, comment: str | None = None) -> PipelineRun:
        run = await self.resolve_run(run_id)
        if run.status == RunStatus.AWAITING_APPROVAL.value:
            return await self.decide(run.id, "reject", actor, comment)
        if run.status != RunStatus.HEALED.value:
            raise RunConflict(f"run {run.id} is {run.status}; only awaiting or healed runs can be rolled back")

        reporter = RunReporter(self.ctx.db, self.ctx.hub, run.id, paced=False)
        patch = run.patch or {}
        revert: dict[str, Any] = {"simulated": run.source == Mode.SIMULATION.value}
        if run.source == Mode.GITHUB.value:
            gh = self.ctx.github
            if gh is None or not run.repo or not patch.get("original_content"):
                raise RunConflict("cannot revert: GitHub not configured or original content missing")
            base = run.base_branch or "main"
            branch = f"{self.ctx.settings.fix_branch_prefix}revert-run-{run.id}"
            try:
                await gh.create_branch(run.repo, branch, run.merge_sha or run.head_sha)
                message = f"revert: {patch.get('title', 'AegisCI fix')}\n\n{self.ctx.settings.commit_marker} Rollback of run #{run.id} by {actor}."
                await gh.commit_file(run.repo, branch, patch["file"], patch["original_content"], message)
                pr = await gh.open_pull_request(
                    run.repo, branch, base, f"revert: {patch.get('title', 'AegisCI fix')}",
                    f"Rolls back AegisCI run #{run.id} (PR #{run.pr_number}). Requested by @{actor}.\n\n{comment or ''}",
                )
                revert.update(pr)
                if self.ctx.settings.auto_merge:
                    revert["merge_sha"] = await gh.merge_pull_request(
                        run.repo, pr["number"], self.ctx.settings.merge_method,
                        f"revert: {patch.get('title', 'AegisCI fix')} (#{pr['number']}) {self.ctx.settings.commit_marker}",
                    )
            except GitHubError as exc:
                raise RunConflict(f"revert failed: {exc}") from exc

        stages = catalog.stage_ids()
        failing = run.failing_stage or stages[0]
        for stage_id in stages[stages.index(failing):]:
            await reporter.set_stage(stage_id, "rolledback")
        await reporter.set_phase(RunStatus.ROLLEDBACK, escalation_reason="manual_rollback")
        await reporter.event("pr.reverted", revert)
        await reporter.audit("run.rollback", actor=actor, detail={"comment": comment, **revert})
        return await self.resolve_run(run.id)

    # ------------------------------------------------------------- control
    async def cancel_active(self, reason: str = "cancelled") -> int:
        tasks = [(rid, t) for rid, t in self._tasks.items() if not t.done()]
        for _, task in tasks:
            task.cancel()
        for _, task in tasks:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
        async with self.ctx.db.sessionmaker() as session:
            rows = (
                await session.execute(
                    select(PipelineRun).where(PipelineRun.status.not_in([s.value for s in TERMINAL_STATUSES]))
                )
            ).scalars().all()
            for run in rows:
                run.status = RunStatus.CANCELLED.value
                run.error = reason
                run.completed_at = datetime.now(timezone.utc)
                session.add(AuditLog(run_id=run.id, action="run.cancelled", detail={"reason": reason}))
            await session.commit()
        self._deciding.clear()
        return len(rows)

    async def purge_all(self) -> int:
        await self.cancel_active(reason="reset")
        async with self.ctx.db.sessionmaker() as session:
            thread_ids = list((await session.execute(select(PipelineRun.thread_id))).scalars().all())
            for model in (LogLine, AgentStepRecord, StageRun, AuditLog, PipelineRun):
                await session.execute(delete(model))
            await session.commit()
        for thread_id in thread_ids:
            with contextlib.suppress(Exception):
                await self.checkpointer.adelete_thread(thread_id)
        await self.ctx.db.reset_sequence()
        async with self.ctx.db.sessionmaker() as session:
            session.add(AuditLog(action="system.reset", detail={"runs_deleted": len(thread_ids)}))
            await session.commit()
        return len(thread_ids)

    async def recover(self) -> None:
        """Resume runs interrupted by a restart; awaiting-approval runs simply stay paused."""
        async with self.ctx.db.sessionmaker() as session:
            rows = (
                await session.execute(
                    select(PipelineRun).where(
                        PipelineRun.status.not_in(
                            [s.value for s in TERMINAL_STATUSES] + [RunStatus.AWAITING_APPROVAL.value]
                        )
                    )
                )
            ).scalars().all()
        for run in rows:
            snapshot = await self.graph.aget_state(self._config(run.thread_id))
            if snapshot.values and snapshot.next:
                logger.info("resuming run %s from checkpoint at %s", run.id, snapshot.next)
                self._spawn(run.id, self._invoke(run.thread_id, None))
            else:
                reporter = RunReporter(self.ctx.db, self.ctx.hub, run.id, paced=False)
                await reporter.set_phase(RunStatus.ERROR, error="interrupted by server restart before the agent started")

    async def shutdown(self) -> None:
        tasks = list(self._tasks.values())
        for task in tasks:
            task.cancel()
        for task in tasks:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
