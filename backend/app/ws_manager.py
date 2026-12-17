"""Real-time fan-out: WebSockets (rich envelopes) and Server-Sent Events (dashboard reducer actions).

Two channels carry the same underlying events:

* ``/ws/live`` and ``/ws/runs/{run_id}`` receive :class:`~app.schemas.WSEvent`
  envelopes with full payloads (diagnosis, diff, validation, PR links).
* ``/api/events`` (SSE) receives the dashboard's reducer ``Action`` objects
  (``start``, ``stage``, ``phase``, ``step``, ``patchReady``, ``reset``).

Both keep replay buffers so a refreshed or late-joining tab reconstructs the
current run exactly.
"""

from __future__ import annotations

import asyncio
import contextlib
import itertools
import json
import logging
from collections import OrderedDict, deque
from datetime import datetime, timezone
from typing import Any

from fastapi import WebSocket
from starlette.websockets import WebSocketState

logger = logging.getLogger(__name__)

SSE_QUEUE_SIZE = 2048
WS_SEND_TIMEOUT_S = 5.0


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class _SSESubscriber:
    __slots__ = ("queue", "lagging")

    def __init__(self) -> None:
        self.queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue(maxsize=SSE_QUEUE_SIZE)
        self.lagging = False


class EventHub:
    """Task-safe publish/subscribe hub with bounded per-run replay buffers."""

    def __init__(self, replay_buffer_size: int = 2000, replay_runs_kept: int = 25) -> None:
        self._seq = itertools.count(1)
        self._lock = asyncio.Lock()
        self._live: set[WebSocket] = set()
        self._per_run: dict[int, set[WebSocket]] = {}
        self._sse: set[_SSESubscriber] = set()
        self._buffers: OrderedDict[int, deque[dict[str, Any]]] = OrderedDict()
        self._buffer_size = replay_buffer_size
        self._runs_kept = replay_runs_kept
        self._action_log: list[dict[str, Any]] = []
        self._current_run: int | None = None
        self._loop: asyncio.AbstractEventLoop | None = None

    # ------------------------------------------------------------ properties
    @property
    def current_run_id(self) -> int | None:
        return self._current_run

    def counts(self) -> dict[str, int]:
        return {
            "ws_live": len(self._live),
            "ws_run": sum(len(s) for s in self._per_run.values()),
            "sse": len(self._sse),
        }

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    # --------------------------------------------------------------- publish
    async def publish(
        self,
        event: str,
        run_id: int | None,
        data: dict[str, Any] | None = None,
        actions: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Broadcast one event on both channels and record it for replay."""
        envelope = {
            "event": event,
            "run_id": run_id,
            "seq": next(self._seq),
            "ts": _now_iso(),
            "data": data or {},
            "replay": False,
        }
        async with self._lock:
            if run_id is not None:
                buf = self._buffers.get(run_id)
                if buf is None:
                    buf = deque(maxlen=self._buffer_size)
                    self._buffers[run_id] = buf
                    while len(self._buffers) > self._runs_kept:
                        self._buffers.popitem(last=False)
                else:
                    self._buffers.move_to_end(run_id)
                buf.append(envelope)
            if actions:
                for action in actions:
                    if action.get("type") == "start":
                        self._action_log = []
                        self._current_run = run_id
                    if action.get("type") == "reset":
                        self._action_log = []
                        self._current_run = None
                        continue
                    if run_id is None or run_id == self._current_run:
                        self._action_log.append(action)
            live = list(self._live)
            scoped = list(self._per_run.get(run_id, ())) if run_id is not None else []
            sse = list(self._sse)

        await self._fanout_ws(live + scoped, envelope)
        if actions:
            for sub in sse:
                for action in actions:
                    self._offer(sub, action)
        return envelope

    def publish_threadsafe(self, event: str, run_id: int | None, data: dict[str, Any] | None = None) -> None:
        """Publish from a worker thread (e.g. inside ``asyncio.to_thread``)."""
        if self._loop is None:
            return
        asyncio.run_coroutine_threadsafe(self.publish(event, run_id, data), self._loop)

    async def _fanout_ws(self, sockets: list[WebSocket], envelope: dict[str, Any]) -> None:
        if not sockets:
            return
        text = json.dumps(envelope, default=str)
        results = await asyncio.gather(*(self._safe_send(ws, text) for ws in sockets), return_exceptions=True)
        dead = [ws for ws, ok in zip(sockets, results) if ok is not True]
        if dead:
            async with self._lock:
                for ws in dead:
                    self._discard_ws(ws)

    @staticmethod
    async def _safe_send(ws: WebSocket, text: str) -> bool:
        if ws.application_state != WebSocketState.CONNECTED:
            return False
        try:
            await asyncio.wait_for(ws.send_text(text), timeout=WS_SEND_TIMEOUT_S)
            return True
        except Exception:
            return False

    @staticmethod
    def _offer(sub: _SSESubscriber, action: dict[str, Any]) -> None:
        if sub.lagging:
            return
        try:
            sub.queue.put_nowait(action)
        except asyncio.QueueFull:
            sub.lagging = True
            with contextlib.suppress(asyncio.QueueFull):
                sub.queue.put_nowait(None)

    # ------------------------------------------------------------ websockets
    async def connect_ws(self, ws: WebSocket, run_id: int | None = None) -> None:
        await ws.accept()
        async with self._lock:
            if run_id is None:
                self._live.add(ws)
                replay_run = self._current_run
            else:
                self._per_run.setdefault(run_id, set()).add(ws)
                replay_run = run_id
            replay = list(self._buffers.get(replay_run, ())) if replay_run is not None else []
        await ws.send_text(
            json.dumps(
                {
                    "event": "hello",
                    "run_id": replay_run,
                    "seq": 0,
                    "ts": _now_iso(),
                    "data": {"replaying": len(replay), "scope": "run" if run_id is not None else "live"},
                    "replay": False,
                }
            )
        )
        for envelope in replay:
            await ws.send_text(json.dumps({**envelope, "replay": True}, default=str))

    async def disconnect_ws(self, ws: WebSocket) -> None:
        async with self._lock:
            self._discard_ws(ws)

    def _discard_ws(self, ws: WebSocket) -> None:
        self._live.discard(ws)
        for run_id in list(self._per_run):
            self._per_run[run_id].discard(ws)
            if not self._per_run[run_id]:
                del self._per_run[run_id]

    def run_buffer(self, run_id: int) -> list[dict[str, Any]]:
        return list(self._buffers.get(run_id, ()))

    # ------------------------------------------------------------------- SSE
    async def subscribe_sse(self) -> _SSESubscriber:
        sub = _SSESubscriber()
        async with self._lock:
            for action in self._action_log:
                sub.queue.put_nowait(action)
            self._sse.add(sub)
        return sub

    async def unsubscribe_sse(self, sub: _SSESubscriber) -> None:
        async with self._lock:
            self._sse.discard(sub)

    # ---------------------------------------------------------------- control
    async def reset(self, clear_buffers: bool = False) -> None:
        await self.publish("reset", None, {"cleared": clear_buffers}, actions=[{"type": "reset"}])
        if clear_buffers:
            async with self._lock:
                self._buffers.clear()

    async def close(self) -> None:
        async with self._lock:
            sockets = list(self._live) + [ws for group in self._per_run.values() for ws in group]
            subs = list(self._sse)
            self._live.clear()
            self._per_run.clear()
            self._sse.clear()
        for ws in sockets:
            with contextlib.suppress(Exception):
                await ws.close(code=1001)
        for sub in subs:
            with contextlib.suppress(asyncio.QueueFull):
                sub.queue.put_nowait(None)
