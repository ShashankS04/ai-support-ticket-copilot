"""Shared pipeline runner (Phase 4).

The single place that runs a ticket through the graph and persists the result. Called by
BOTH the async worker (the email path) and the synchronous `POST /tickets` endpoint (used
for testing, the Phase 6 evals, and the Phase 7 MCP server), so persistence and routing
behave identically no matter how a ticket is triggered.

For multi-turn follow-ups it loads the ticket's prior messages from the `messages` table
(our source of truth) and passes them as `history` into the graph; the graph is keyed by
`thread_id = ticket_id`. On auto-send it dispatches the reply through the outbound
`EmailSender` and records the sent `Message-ID` so the customer's replies keep threading.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.graph import get_pipeline_graph
from app.db.base import SessionLocal
from app.db.models import AgentTrace, Message, SenderType, Ticket, TicketStatus
from app.email.sender import get_email_sender
from app.logging import get_logger

log = get_logger(__name__)


@dataclass
class PipelineResult:
    triage: dict
    rag: dict
    resolver: dict | None  # None when RAG wasn't confident (resolver skipped)
    decision: dict
    draft_message_id: int | None
    auto_sent: bool
    status: str


def _sources(rag: dict) -> list[str]:
    seen: list[str] = []
    for chunk in rag["chunks"]:
        if chunk["source"] not in seen:
            seen.append(chunk["source"])
    return seen


def _load_history(session: Session, ticket_id: int, exclude_message_id: int) -> list[dict]:
    """Prior thread turns (all but the triggering message), oldest first."""
    messages = session.execute(
        select(Message)
        .where(Message.ticket_id == ticket_id, Message.id != exclude_message_id)
        .order_by(Message.created_at, Message.id)
    ).scalars().all()
    return [{"sender_type": m.sender_type.value, "body": m.body} for m in messages]


def _send_outbound(ticket: Ticket, customer_message: Message, body: str) -> str:
    """Dispatch the auto-send reply and return its Message-ID for thread continuity."""
    meta = customer_message.email_meta or {}
    in_reply_to = meta.get("message_id")
    subject = f"Re: {ticket.subject}" if ticket.subject else "Re: your LearnForge support request"
    sent = get_email_sender().send(
        to=ticket.customer_email,
        subject=subject,
        body=body,
        reply_to=ticket.reply_to_alias,
        in_reply_to=in_reply_to,
        references=[in_reply_to] if in_reply_to else None,
    )
    return sent.message_id


def process_ticket(session: Session, ticket_id: int, message_id: int) -> PipelineResult:
    """Run the pipeline for a triggering customer message and persist everything."""
    ticket = session.get(Ticket, ticket_id)
    message = session.get(Message, message_id)
    if ticket is None or message is None:
        raise ValueError(f"ticket {ticket_id} / message {message_id} not found")

    history = _load_history(session, ticket_id, message_id)
    log.info(
        "pipeline.start",
        ticket_id=ticket_id,
        message_id=message_id,
        status=ticket.status.value,
        history_turns=len(history),
    )

    graph = get_pipeline_graph()
    state = graph.invoke(
        {
            "ticket_id": ticket_id,
            "subject": ticket.subject or "",
            "body": message.body,
            "history": history,
        },
        config={"configurable": {"thread_id": str(ticket_id)}},
    )
    t = state["triage"]
    r = state["rag"]
    res = state.get("resolver")  # None when RAG wasn't confident
    dec = state["decision"]

    ticket.category = t["category"]
    ticket.priority = t["urgency"]

    # Store the drafted reply (if any) and, on auto-send, actually dispatch it.
    draft_message: Message | None = None
    if res is not None and res["draft_reply"]:
        draft_message = Message(
            ticket_id=ticket.id,
            sender_type=SenderType.ai_sent if dec["auto_send"] else SenderType.ai_draft,
            body=res["draft_reply"],
        )
        session.add(draft_message)
        session.flush()
        if dec["auto_send"]:
            sent_message_id = _send_outbound(ticket, message, res["draft_reply"])
            draft_message.email_meta = {"message_id": sent_message_id}
    ticket.status = TicketStatus.resolved if dec["auto_send"] else TicketStatus.pending_agent_review

    _write_traces(session, ticket, message, draft_message, t, r, res, dec)
    session.commit()

    return PipelineResult(
        triage=t,
        rag=r,
        resolver=res,
        decision=dec,
        draft_message_id=draft_message.id if draft_message else None,
        auto_sent=dec["auto_send"],
        status=ticket.status.value,
    )


def _write_traces(
    session: Session,
    ticket: Ticket,
    message: Message,
    draft_message: Message | None,
    t: dict,
    r: dict,
    res: dict | None,
    dec: dict,
) -> None:
    """One AgentTrace row per agent hop — the observability backbone (PRD 5.10)."""
    draft_message_id = draft_message.id if draft_message else message.id
    session.add(
        AgentTrace(
            ticket_id=ticket.id,
            message_id=message.id,
            agent_name="triage",
            input={"subject": ticket.subject, "body": message.body},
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
            input={"body": message.body},
            output={
                "status": r["status"],
                "top_similarity": r["top_similarity"],
                "num_results": r["num_results"],
                "chunks": r["chunks"],
            },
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


def run_pipeline_job(ticket_id: int, message_id: int) -> None:
    """RQ job entry point — the worker calls this with its own DB session."""
    with SessionLocal() as session:
        result = process_ticket(session, ticket_id, message_id)
    log.info(
        "pipeline.job_done",
        ticket_id=ticket_id,
        status=result.status,
        auto_sent=result.auto_sent,
        routing=result.decision["reason"],
    )
