"""LangGraph pipeline graph.

Phase 2 grows the graph from a single `triage` node to `triage → rag → END`. It is a real
StateGraph with a checkpointer keyed by thread_id (= ticket_id), so Phase 3 adds the
resolver + supervisor-decision nodes without changing how callers invoke it.
"""

from __future__ import annotations

from dataclasses import asdict
from functools import lru_cache
from typing import NotRequired, TypedDict

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph

from app.agents.rag import run_rag
from app.agents.triage import run_triage
from app.db.base import SessionLocal
from app.taxonomy.loader import load_active_taxonomy


class PipelineState(TypedDict):
    subject: NotRequired[str]
    body: str
    triage: NotRequired[dict]
    rag: NotRequired[dict]


def _triage_node(state: PipelineState) -> dict:
    with SessionLocal() as session:
        taxonomy = load_active_taxonomy(session)
    if taxonomy is None:
        raise RuntimeError("No active taxonomy loaded — run `ticket-taxonomy load` first.")

    outcome = run_triage(state.get("subject"), state["body"], taxonomy)
    return {"triage": asdict(outcome)}


def _rag_node(state: PipelineState) -> dict:
    """Retrieve KB context for the ticket and gate it on relevance (PRD 5.2, 5.8)."""
    subject = state.get("subject") or ""
    query = f"{subject}\n\n{state['body']}".strip()
    with SessionLocal() as session:
        outcome = run_rag(query, session)
    return {"rag": asdict(outcome)}


@lru_cache
def get_pipeline_graph():
    """Build and compile the triage → rag pipeline graph, cached per process."""
    graph = StateGraph(PipelineState)
    graph.add_node("triage", _triage_node)
    graph.add_node("rag", _rag_node)
    graph.add_edge(START, "triage")
    graph.add_edge("triage", "rag")
    graph.add_edge("rag", END)
    # In-memory checkpointer for now; swapped for a Postgres checkpointer in Phase 3/4
    # when multi-turn thread persistence across restarts is required.
    return graph.compile(checkpointer=MemorySaver())
