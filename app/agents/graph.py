"""LangGraph pipeline graph.

Phase 1 is a single `triage` node, but it is a real StateGraph with a checkpointer
keyed by thread_id (= ticket_id), so Phase 3 grows it into the full supervisor graph
(triage → RAG → resolver → decision) without changing how callers invoke it.
"""

from __future__ import annotations

from dataclasses import asdict
from functools import lru_cache
from typing import NotRequired, TypedDict

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph

from app.agents.triage import run_triage
from app.db.base import SessionLocal
from app.taxonomy.loader import load_active_taxonomy


class PipelineState(TypedDict):
    subject: NotRequired[str]
    body: str
    triage: NotRequired[dict]


def _triage_node(state: PipelineState) -> dict:
    with SessionLocal() as session:
        taxonomy = load_active_taxonomy(session)
    if taxonomy is None:
        raise RuntimeError("No active taxonomy loaded — run `ticket-taxonomy load` first.")

    outcome = run_triage(state.get("subject"), state["body"], taxonomy)
    return {"triage": asdict(outcome)}


@lru_cache
def get_pipeline_graph():
    """Build and compile the (currently triage-only) pipeline graph, cached per process."""
    graph = StateGraph(PipelineState)
    graph.add_node("triage", _triage_node)
    graph.add_edge(START, "triage")
    graph.add_edge("triage", END)
    # In-memory checkpointer for now; swapped for a Postgres checkpointer in Phase 3/4
    # when multi-turn thread persistence across restarts is required.
    return graph.compile(checkpointer=MemorySaver())
