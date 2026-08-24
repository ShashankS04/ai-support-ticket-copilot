"""LangGraph pipeline graph.

Phase 3 completes the multi-agent shape: `triage → rag → [resolver] → decision → END`.
A conditional edge after RAG skips the resolver entirely when the relevance gate wasn't
`confident`, so no drafting LLM call is spent on ungrounded context. It is a real
StateGraph with a checkpointer keyed by thread_id (= ticket_id). Phase 4 feeds prior thread
messages in via `history` for multi-turn follow-ups, and swaps the checkpointer to Postgres
(see app/agents/checkpointer.py) now that the worker runs the graph in its own process.
"""

from __future__ import annotations

from dataclasses import asdict
from functools import lru_cache
from typing import NotRequired, TypedDict

from langgraph.graph import END, START, StateGraph

from app.agents.checkpointer import get_checkpointer
from app.agents.rag import CONFIDENT, run_rag
from app.agents.resolver import run_resolver
from app.agents.supervisor import decide_routing
from app.agents.triage import run_triage
from app.config import get_settings
from app.db.base import SessionLocal
from app.logging import get_logger
from app.taxonomy.loader import load_active_taxonomy
from app.taxonomy.schema import TaxonomyConfig

log = get_logger(__name__)


class PipelineState(TypedDict):
    # ticket_id is carried purely so per-stage logs can be correlated to a ticket.
    ticket_id: NotRequired[int]
    subject: NotRequired[str]
    body: str
    # Prior thread messages for multi-turn follow-ups: [{"sender_type": str, "body": str}].
    history: NotRequired[list]
    triage: NotRequired[dict]
    rag: NotRequired[dict]
    resolver: NotRequired[dict]
    decision: NotRequired[dict]


def _triage_node(state: PipelineState) -> dict:
    tid = state.get("ticket_id")
    log.info("stage.triage.start", ticket_id=tid)
    with SessionLocal() as session:
        taxonomy = load_active_taxonomy(session)
    if taxonomy is None:
        raise RuntimeError("No active taxonomy loaded — run `ticket-taxonomy load` first.")

    outcome = run_triage(state.get("subject"), state["body"], taxonomy)
    log.info(
        "stage.triage.done",
        ticket_id=tid,
        category=outcome.category,
        urgency=outcome.urgency,
        confidence=round(outcome.confidence, 3),
        fallback=outcome.fallback,
        latency_ms=outcome.latency_ms,
        tokens=outcome.token_count,
    )
    return {"triage": asdict(outcome)}


def _rag_node(state: PipelineState) -> dict:
    """Retrieve KB context for the ticket and gate it on relevance (PRD 5.2, 5.8)."""
    tid = state.get("ticket_id")
    log.info("stage.rag.start", ticket_id=tid)
    subject = state.get("subject") or ""
    query = f"{subject}\n\n{state['body']}".strip()
    with SessionLocal() as session:
        outcome = run_rag(query, session)
    log.info(
        "stage.rag.done",
        ticket_id=tid,
        status=outcome.status,
        top_similarity=round(outcome.top_similarity, 3),
        num_results=outcome.num_results,
        sources=outcome.sources,
        latency_ms=outcome.latency_ms,
    )
    return {"rag": asdict(outcome)}


def _resolver_node(state: PipelineState) -> dict:
    """Draft a grounded reply. Only reached when RAG was confident (see conditional edge)."""
    tid = state.get("ticket_id")
    triage = state["triage"]
    log.info("stage.resolver.start", ticket_id=tid)
    outcome = run_resolver(
        state.get("subject"),
        state["body"],
        triage["category"],
        triage["urgency"],
        state["rag"]["chunks"],
        history=state.get("history"),
    )
    log.info(
        "stage.resolver.done",
        ticket_id=tid,
        confidence=round(outcome.confidence, 3),
        drafted=bool(outcome.draft_reply),
        fallback=outcome.fallback,
        latency_ms=outcome.latency_ms,
        tokens=outcome.token_count,
    )
    return {"resolver": asdict(outcome)}


def _urgency_escalates(taxonomy: TaxonomyConfig | None, urgency_id: str) -> bool:
    """Whether the triaged urgency requires a human. Unknown/unclassified => escalate."""
    if taxonomy is None:
        return True
    for level in taxonomy.urgency_levels:
        if level.id == urgency_id:
            return level.escalation_required
    return True


def _decision_node(state: PipelineState) -> dict:
    """Supervisor's final auto-send-vs-review decision (PRD 5.2)."""
    tid = state.get("ticket_id")
    resolver = state.get("resolver")
    resolver_confidence = resolver["confidence"] if resolver else None
    with SessionLocal() as session:
        taxonomy = load_active_taxonomy(session)
    escalation = _urgency_escalates(taxonomy, state["triage"]["urgency"])

    decision = decide_routing(
        state["rag"]["status"],
        resolver_confidence,
        escalation,
        confidence_threshold=get_settings().resolver_confidence_threshold,
    )
    log.info(
        "stage.decision.done",
        ticket_id=tid,
        auto_send=decision.auto_send,
        reason=decision.reason,
        escalation_required=escalation,
        resolver_confidence=resolver_confidence,
    )
    return {"decision": asdict(decision)}


def _route_after_rag(state: PipelineState) -> str:
    """Draft only on confident grounding; otherwise go straight to the decision."""
    branch = "resolver" if state["rag"]["status"] == CONFIDENT else "decision"
    log.info("stage.route", ticket_id=state.get("ticket_id"), next=branch)
    return branch


@lru_cache
def get_pipeline_graph():
    """Build and compile the triage → rag → [resolver] → decision graph, cached per process."""
    graph = StateGraph(PipelineState)
    graph.add_node("triage", _triage_node)
    graph.add_node("rag", _rag_node)
    graph.add_node("resolver", _resolver_node)
    graph.add_node("decision", _decision_node)

    graph.add_edge(START, "triage")
    graph.add_edge("triage", "rag")
    graph.add_conditional_edges(
        "rag", _route_after_rag, {"resolver": "resolver", "decision": "decision"}
    )
    graph.add_edge("resolver", "decision")
    graph.add_edge("decision", END)

    # Postgres-backed by default (shared across the API and the worker process); see
    # app/agents/checkpointer.py.
    return graph.compile(checkpointer=get_checkpointer())
