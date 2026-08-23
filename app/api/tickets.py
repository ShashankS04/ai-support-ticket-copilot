"""Ticket ingestion + triage endpoint (Phase 1).

POST /tickets creates a ticket and its first customer message, runs the triage
agent through the LangGraph pipeline, records an agent_traces row, and returns the
classification. Auto-send/resolution arrives in Phase 3; for now every triaged
ticket is parked in `pending_agent_review`.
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

    # 4. Apply the classification to the ticket. No resolver yet -> park for review.
    ticket.category = t["category"]
    ticket.priority = t["urgency"]
    ticket.status = TicketStatus.pending_agent_review

    # 5. Record the observability trace for this agent hop.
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
    session.commit()

    log.info(
        "ticket.triaged",
        ticket_id=ticket.id,
        category=t["category"],
        urgency=t["urgency"],
        confidence=t["confidence"],
        fallback=t["fallback"],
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
    )
