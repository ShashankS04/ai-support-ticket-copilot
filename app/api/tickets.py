"""Ticket ingestion endpoint — the full agent pipeline (Phases 1–3).

POST /tickets creates a ticket and its first customer message, runs it through the
LangGraph pipeline (triage → RAG → resolver → supervisor decision), records one
agent_traces row per hop, stores the drafted reply as a message, moves the ticket through
its state machine, and returns the classification, retrieval result, and routing decision.

Auto-send here means the supervisor chose to send (the draft is stored as an `ai_sent`
message and the ticket is `resolved`); the actual outbound email dispatch is wired in
Phase 4. Otherwise the draft is stored as `ai_draft` and the ticket is parked in
`pending_agent_review` for a human.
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

    # 3. Run the full pipeline through the graph (thread_id = ticket_id).
    graph = get_pipeline_graph()
    state = graph.invoke(
        {"subject": payload.subject or "", "body": payload.body},
        config={"configurable": {"thread_id": str(ticket.id)}},
    )
    t = state["triage"]
    r = state["rag"]
    res = state.get("resolver")  # None when RAG wasn't confident
    dec = state["decision"]

    # 4. Apply the classification.
    ticket.category = t["category"]
    ticket.priority = t["urgency"]

    # 5. Store the drafted reply (if any) and set the ticket state from the routing decision.
    draft_message: Message | None = None
    if res is not None and res["draft_reply"]:
        draft_message = Message(
            ticket_id=ticket.id,
            sender_type=SenderType.ai_sent if dec["auto_send"] else SenderType.ai_draft,
            body=res["draft_reply"],
        )
        session.add(draft_message)
        session.flush()
    ticket.status = TicketStatus.resolved if dec["auto_send"] else TicketStatus.pending_agent_review

    # 6. Record one observability trace per agent hop (triage → rag → [resolver] → supervisor).
    draft_message_id = draft_message.id if draft_message else message.id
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
    if res is not None:
        session.add(
            AgentTrace(
                ticket_id=ticket.id,
                message_id=draft_message_id,
                agent_name="resolver",
                input={"category": t["category"], "urgency": t["urgency"], "sources": _sources(r)},
                output={
                    "draft_reply": res["draft_reply"],
                    "confidence": res["confidence"],
                    "reasoning": res["reasoning"],
                    "fallback": res["fallback"],
                },
                confidence_score=res["confidence"],
                latency_ms=res["latency_ms"],
                token_count=res["input_tokens"] + res["output_tokens"],
            )
        )
    session.add(
        AgentTrace(
            ticket_id=ticket.id,
            message_id=draft_message_id,
            agent_name="supervisor",
            input={
                "rag_status": r["status"],
                "resolver_confidence": res["confidence"] if res else None,
            },
            output={"auto_send": dec["auto_send"], "reason": dec["reason"]},
        )
    )
    session.commit()

    log.info(
        "ticket.processed",
        ticket_id=ticket.id,
        category=t["category"],
        urgency=t["urgency"],
        rag_status=r["status"],
        rag_top_similarity=round(r["top_similarity"], 3),
        resolver_confidence=round(res["confidence"], 3) if res else None,
        auto_send=dec["auto_send"],
        routing=dec["reason"],
    )

    return TicketResponse(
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
