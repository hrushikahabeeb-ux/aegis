"""StateGraph assembly and the strict SQLite checkpointer."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import aiosqlite
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.graph import END, START, StateGraph

from app.agent.nodes import act_node, approval_node, diagnose_node, escalate_node, observe_node, patch_node, verify_node
from app.agent.state import AegisState, AgentContext


def _next_or_escalate(target: str):
    def route(state: AegisState) -> str:
        return "escalate" if state.get("escalation_reason") else target

    route.__name__ = f"route_to_{target}"
    return route


def build_graph() -> StateGraph:
    graph = StateGraph(AegisState, context_schema=AgentContext)
    graph.add_node("observe", observe_node)
    graph.add_node("diagnose", diagnose_node)
    graph.add_node("patch", patch_node)
    graph.add_node("approval", approval_node)
    graph.add_node("act", act_node)
    graph.add_node("verify", verify_node)
    graph.add_node("escalate", escalate_node)

    graph.add_edge(START, "observe")
    graph.add_conditional_edges("observe", _next_or_escalate("diagnose"), ["diagnose", "escalate"])
    graph.add_conditional_edges("diagnose", _next_or_escalate("patch"), ["patch", "escalate"])
    graph.add_conditional_edges("patch", _next_or_escalate("approval"), ["approval", "escalate"])
    graph.add_conditional_edges("approval", _next_or_escalate("act"), ["act", "escalate"])
    graph.add_conditional_edges("act", _next_or_escalate("verify"), ["verify", "escalate"])
    graph.add_conditional_edges("verify", _next_or_escalate(END), [END, "escalate"])
    graph.add_edge("escalate", END)
    return graph


def strict_serializer() -> JsonPlusSerializer:
    """Checkpoint serde that only revives LangGraph's safe built-in msgpack types.

    ``allowed_msgpack_modules=None`` disables reviving arbitrary classes from the
    checkpoint database, and pickle fallback stays off. State is plain JSON
    data, so nothing else is needed.
    """
    return JsonPlusSerializer(pickle_fallback=False, allowed_msgpack_modules=None)


@asynccontextmanager
async def open_checkpointer(path: Path) -> AsyncIterator[AsyncSqliteSaver]:
    """Open the async SQLite checkpointer in WAL mode for the app's lifetime."""
    path.parent.mkdir(parents=True, exist_ok=True)
    async with aiosqlite.connect(str(path)) as conn:
        await conn.execute("PRAGMA journal_mode=WAL;")
        await conn.execute("PRAGMA busy_timeout=5000;")
        saver = AsyncSqliteSaver(conn, serde=strict_serializer())
        await saver.setup()
        yield saver


def compile_graph(checkpointer: Any) -> Any:
    return build_graph().compile(checkpointer=checkpointer, name="aegisci-self-healing")
