"""Synchronous ticket ingestion endpoint (Phases 1–4).

POST /tickets creates a ticket + its first customer message and runs the full pipeline
INLINE via the shared `process_ticket` service (the same code the async email worker runs),
returning the classification, retrieval result, and routing decision in one response. This
synchronous path is kept for direct testing, the Phase 6 eval harness, and the Phase 7 MCP
server; real customer email flows in asynchronously through POST /inbound/email instead.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.base import get_session
from app.db.models import Message, SenderType, Ticket, TicketStatus
from app.logging import get_logger
from app.services.pipeline import process_ticket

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


class ResolutionSummary(BaseModel):
    drafted: bool  # did the resolver run (i.e. was RAG confident)?
    auto_sent: bool  # did the supervisor auto-send vs route to review?
    routing: str  # auto_send | no_grounding | escalation_required | low_confidence
    confidence: float | None = None  # resolver's self-reported confidence
    draft_reply: str | None = None


class TicketResponse(BaseModel):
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
    resolution: ResolutionSummary


@router.post("", response_model=TicketResponse, status_code=201)
def create_ticket(payload: TicketCreate, session: Session = Depends(get_session)) -> TicketResponse:
    settings = get_settings()

    # Create the ticket, mint its reply-to alias, and store the first customer message.
    ticket = Ticket(
        customer_email=payload.customer_email,
        reply_to_alias="pending",
        status=TicketStatus.open,
        subject=payload.subject,
    )
    session.add(ticket)
    session.flush()
    ticket.reply_to_alias = f"ticket+{ticket.id}@{settings.support_domain}"

    message = Message(ticket_id=ticket.id, sender_type=SenderType.customer, body=payload.body)
    session.add(message)
    session.flush()

    # Run the full pipeline inline (shared with the async worker) and persist everything.
    result = process_ticket(session, ticket.id, message.id)
    t, r, res, dec = result.triage, result.rag, result.resolver, result.decision

    log.info(
        "ticket.processed",
        ticket_id=ticket.id,
        category=t["category"],
        urgency=t["urgency"],
        rag_status=r["status"],
        auto_send=dec["auto_send"],
        routing=dec["reason"],
    )

    return TicketResponse(
        ticket_id=ticket.id,
        reply_to_alias=ticket.reply_to_alias,
        status=result.status,
        category=t["category"],
        urgency=t["urgency"],
        confidence=t["confidence"],
        reasoning=t["reasoning"],
        fallback=t["fallback"],
        latency_ms=t["latency_ms"],
        token_count=t["input_tokens"] + t["output_tokens"],
        retrieval=RetrievalSummary(
            status=r["status"],
            top_similarity=r["top_similarity"],
            num_results=r["num_results"],
            sources=_sources(r),
            latency_ms=r["latency_ms"],
        ),
        resolution=ResolutionSummary(
            drafted=res is not None,
            auto_sent=dec["auto_send"],
            routing=dec["reason"],
            confidence=res["confidence"] if res else None,
            draft_reply=res["draft_reply"] if res else None,
        ),
    )


def _sources(rag: dict) -> list[str]:
    """Distinct source docs backing this retrieval, in rank order."""
    sources: list[str] = []
    for chunk in rag["chunks"]:
        if chunk["source"] not in sources:
            sources.append(chunk["source"])
    return sources
