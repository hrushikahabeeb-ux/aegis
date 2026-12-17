"""Real-time endpoints: SSE for the dashboard reducer, WebSockets for rich envelopes."""

from __future__ import annotations

import asyncio
import contextlib
import json
from collections.abc import AsyncIterator

from fastapi import APIRouter, Depends, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import StreamingResponse

from app.deps import get_hub
from app.ws_manager import EventHub

router = APIRouter(tags=["stream"])

SSE_HEARTBEAT_S = 15.0
WS_HEARTBEAT_S = 25.0


@router.get("/api/events")
async def events(request: Request, hub: EventHub = Depends(get_hub)) -> StreamingResponse:
    """Server-Sent Events: one dashboard reducer action per ``data:`` frame.

    New subscribers first receive every action of the current run, so a
    refreshed tab lands in exactly the same state.
    """
    subscriber = await hub.subscribe_sse()

    async def stream() -> AsyncIterator[str]:
        try:
            yield "retry: 2000\n: connected\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    action = await asyncio.wait_for(subscriber.queue.get(), timeout=SSE_HEARTBEAT_S)
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
                    continue
                if action is None:  # hub closed or subscriber lagged too far behind
                    break
                yield f"data: {json.dumps(action, separators=(',', ':'))}\n\n"
        finally:
            await hub.unsubscribe_sse(subscriber)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no", "Connection": "keep-alive"},
    )


async def _serve_ws(ws: WebSocket, hub: EventHub, run_id: int | None) -> None:
    await hub.connect_ws(ws, run_id)
    try:
        while True:
            try:
                raw = await asyncio.wait_for(ws.receive_text(), timeout=WS_HEARTBEAT_S)
            except asyncio.TimeoutError:
                await ws.send_text(json.dumps({"event": "ping", "run_id": run_id, "seq": 0, "ts": "", "data": {}}))
                continue
            try:
                message = json.loads(raw)
            except json.JSONDecodeError:
                continue
            kind = message.get("type") or message.get("event")
            if kind == "ping":
                await ws.send_text(json.dumps({"event": "pong", "run_id": run_id, "seq": 0, "ts": "", "data": {}}))
            elif kind == "replay":
                target = message.get("run_id", run_id if run_id is not None else hub.current_run_id)
                if isinstance(target, int):
                    for envelope in hub.run_buffer(target):
                        await ws.send_text(json.dumps({**envelope, "replay": True}, default=str))
    except WebSocketDisconnect:
        pass
    except RuntimeError:
        pass
    finally:
        with contextlib.suppress(Exception):
            await hub.disconnect_ws(ws)


@router.websocket("/ws/live")
async def ws_live(ws: WebSocket) -> None:
    await _serve_ws(ws, ws.app.state.hub, None)


@router.websocket("/ws/runs/{run_id}")
async def ws_run(ws: WebSocket, run_id: int) -> None:
    await _serve_ws(ws, ws.app.state.hub, run_id)
