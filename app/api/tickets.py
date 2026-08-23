"""Ticket ingestion + triage endpoint (Phase 1).

POST /tickets creates a ticket and its first customer message, runs it through the
LangGraph pipeline (triage → RAG), records one agent_traces row per hop, and returns the
classification plus the retrieval result + relevance gate. Resolver drafting and the
auto-send decision arrive in Phase 3; for now every ticket is parked in
`pending_agent_review`.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.agents.graph import get_pipeline_graph
from app.config import get_settings
from app.db.base import get_session
from app.db.models import AgentTrace, Message, SenderType, Ticket, TicketStatus
from app.logging import get_logger

log = get_logger(__name__)
router = APIRouter(prefix="/tickets", tags=["tickets"])


class TicketCreate(BaseModel):
    customer_email: str
    subject: str | None = None
    body: str = Field(min_length=1)


class RetrievalSummary(BaseModel):
    status: str  # confident | low_confidence | no_good_match
    top_similarity: float
    num_results: int
    sources: list[str]
    latency_ms: int


class TriageResponse(BaseModel):
    ticket_id: int
    reply_to_alias: str
    status: str
    category: str
    urgency: str
    confidence: float
    reasoning: str
    fallback: bool
    latency_ms: int
    token_count: int
    retrieval: RetrievalSummary


@router.post("", response_model=TriageResponse, status_code=201)
def create_ticket(payload: TicketCreate, session: Session = Depends(get_session)) -> TriageResponse:
    settings = get_settings()

    # 1. Create the ticket, then mint its reply-to alias from the generated id.
    ticket = Ticket(
        customer_email=payload.customer_email,
        reply_to_alias="pending",
        status=TicketStatus.open,
        subject=payload.subject,
    )
    session.add(ticket)
    session.flush()
    ticket.reply_to_alias = f"ticket+{ticket.id}@{settings.support_domain}"

    # 2. Store the inbound customer message.
    message = Message(
        ticket_id=ticket.id,
        sender_type=SenderType.customer,
        body=payload.body,
    )
    session.add(message)
    session.flush()

    # 3. Run triage through the pipeline graph (thread_id = ticket_id).
    graph = get_pipeline_graph()
    state = graph.invoke(
        {"subject": payload.subject or "", "body": payload.body},
        config={"configurable": {"thread_id": str(ticket.id)}},
    )
    t = state["triage"]
    r = state["rag"]

    # 4. Apply the classification to the ticket. No resolver yet -> park for review.
    ticket.category = t["category"]
    ticket.priority = t["urgency"]
    ticket.status = TicketStatus.pending_agent_review

    # 5. Record one observability trace per agent hop (triage, then rag).
    session.add(
        AgentTrace(
            ticket_id=ticket.id,
            message_id=message.id,
            agent_name="triage",
            input={"subject": payload.subject, "body": payload.body},
            output={
                "category": t["category"],
                "urgency": t["urgency"],
                "confidence": t["confidence"],
                "reasoning": t["reasoning"],
                "fallback": t["fallback"],
            },
            confidence_score=t["confidence"],
            latency_ms=t["latency_ms"],
            token_count=t["input_tokens"] + t["output_tokens"],
        )
    )
    session.add(
        AgentTrace(
            ticket_id=ticket.id,
            message_id=message.id,
            agent_name="rag",
            input={"subject": payload.subject, "body": payload.body},
            output={
                "status": r["status"],
                "top_similarity": r["top_similarity"],
                "num_results": r["num_results"],
                "chunks": r["chunks"],
            },
            # Gate confidence == best-chunk dense similarity.
            confidence_score=r["top_similarity"],
            latency_ms=r["latency_ms"],
        )
    )
    session.commit()

    retrieval = _retrieval_summary(r)
    log.info(
        "ticket.triaged",
        ticket_id=ticket.id,
        category=t["category"],
        urgency=t["urgency"],
        confidence=t["confidence"],
        fallback=t["fallback"],
        rag_status=r["status"],
        rag_top_similarity=round(r["top_similarity"], 3),
    )

    return TriageResponse(
        ticket_id=ticket.id,
        reply_to_alias=ticket.reply_to_alias,
        status=ticket.status.value,
        category=t["category"],
        urgency=t["urgency"],
        confidence=t["confidence"],
        reasoning=t["reasoning"],
        fallback=t["fallback"],
        latency_ms=t["latency_ms"],
        token_count=t["input_tokens"] + t["output_tokens"],
        retrieval=retrieval,
    )


def _retrieval_summary(rag: dict) -> RetrievalSummary:
    """Collapse the RAG node's state dict into the API's retrieval summary."""
    sources: list[str] = []
    for chunk in rag["chunks"]:
        if chunk["source"] not in sources:
            sources.append(chunk["source"])
    return RetrievalSummary(
        status=rag["status"],
        top_similarity=rag["top_similarity"],
        num_results=rag["num_results"],
        sources=sources,
        latency_ms=rag["latency_ms"],
    )
