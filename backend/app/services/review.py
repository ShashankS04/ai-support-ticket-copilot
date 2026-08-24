"""Human review service (Phase 5, PRD 5.6).

The logic behind the human-agent dashboard: the review queue, the full thread view, and the
three per-draft actions — approve & send, edit & send, handle manually (full escalation) —
plus a release-back-to-AI action. Every approve/edit action logs a `HumanEdit` row (AI's
original draft vs. the sent text + a similarity score): the real-world "how often does a
human change what the AI wrote" eval signal the Phase 6 harness reads (PRD 5.9).

Endpoints stay thin; all state transitions and the edit-diff bookkeeping live here so the
routing/scoring logic is unit-testable without FastAPI. Pure helpers (`edit_similarity`,
`sort_queue`) are separated from the DB-touching functions so they can be tested directly.
"""

from __future__ import annotations

from dataclasses import dataclass
from difflib import SequenceMatcher

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import (
    AgentTrace,
    HumanEdit,
    Message,
    SenderType,
    TaxonomyEntry,
    TaxonomyKind,
    Ticket,
    TicketStatus,
)
from app.logging import get_logger
from app.services.outbound import send_ticket_reply

log = get_logger(__name__)

# Action labels stored on HumanEdit.action.
APPROVE = "approve"
EDIT_AND_SEND = "edit_and_send"

# Reviewer lifecycle events, recorded on agent_traces (agent_name="reviewer") so the thread
# view can show a durable audit line for actions that don't otherwise leave a message —
# release, resolve, take-over. Rendered as system notes in the timeline.
REVIEWER = "reviewer"

# User-facing status aliases accepted by the queue filter (PRD 5.6 uses "needs_review").
STATUS_ALIASES = {"needs_review": TicketStatus.pending_agent_review.value}

# Genuinely AI-authored messages carry the reasoning panel in the thread view. A
# `human_edited` message is written by a person (an edited draft or a from-scratch reply),
# so it shows no AI reasoning — the AI's own draft still sits above it with its own panel.
_AI_AUTHORED = {SenderType.ai_draft, SenderType.ai_sent}


class ReviewError(Exception):
    """Base class for review-action failures (mapped to HTTP codes by the API)."""


class TicketNotFound(ReviewError):
    pass


class NoPendingDraft(ReviewError):
    pass


class InvalidTicketState(ReviewError):
    pass


# --------------------------------------------------------------------------------------
# Pure helpers (no DB) — directly unit-testable.
# --------------------------------------------------------------------------------------
def edit_similarity(ai_draft: str, final_text: str) -> float:
    """Similarity of the AI draft to the sent text in [0, 1] (1.0 == sent verbatim)."""
    return round(SequenceMatcher(None, ai_draft, final_text).ratio(), 4)


def sort_queue(
    rows: list[dict], rank_map: dict[str, int], sort: str = "urgency"
) -> list[dict]:
    """Order queue rows by urgency (most urgent first) or age (oldest first).

    `rank_map` maps an urgency id to its SLA hours (lower == more urgent); an unknown or
    missing urgency sorts last. `created_at` is the tiebreaker so the oldest waiting ticket
    surfaces first within an urgency band.
    """
    big = float("inf")

    def urgency_key(row: dict) -> tuple:
        rank = rank_map.get(row.get("urgency") or "", big)
        return (rank, row["created_at"])

    def age_key(row: dict) -> tuple:
        return (row["created_at"],)

    key = age_key if sort == "age" else urgency_key
    return sorted(rows, key=key)


# --------------------------------------------------------------------------------------
# Queue view (GET /tickets)
# --------------------------------------------------------------------------------------
def urgency_rank_map(session: Session) -> dict[str, int]:
    """Active-taxonomy urgency id -> SLA hours (the queue's urgency ordering)."""
    entries = session.execute(
        select(TaxonomyEntry).where(
            TaxonomyEntry.is_active.is_(True),
            TaxonomyEntry.kind == TaxonomyKind.urgency,
        )
    ).scalars().all()
    return {e.urgency_id: (e.sla_hours if e.sla_hours is not None else 10_000) for e in entries}


def _resolve_status_filter(status: str | None) -> TicketStatus | None:
    if status is None:
        return None
    value = STATUS_ALIASES.get(status, status)
    try:
        return TicketStatus(value)
    except ValueError as exc:
        raise InvalidTicketState(f"unknown status filter: {status!r}") from exc


def build_queue(
    session: Session, *, status: str | None = None, sort: str = "urgency"
) -> list[dict]:
    """The review queue: ticket summaries, optionally filtered by status, sorted."""
    status_filter = _resolve_status_filter(status)
    stmt = select(Ticket)
    if status_filter is not None:
        stmt = stmt.where(Ticket.status == status_filter)
    tickets = session.execute(stmt).scalars().all()

    rows = [_queue_row(t) for t in tickets]
    return sort_queue(rows, urgency_rank_map(session), sort)


def _queue_row(ticket: Ticket) -> dict:
    messages = ticket.messages  # ordered by created_at (relationship order_by)
    last = messages[-1] if messages else None
    has_pending_draft = any(m.sender_type == SenderType.ai_draft for m in messages)
    return {
        "ticket_id": ticket.id,
        "customer_email": ticket.customer_email,
        "subject": ticket.subject,
        "status": ticket.status.value,
        "category": ticket.category,
        "urgency": ticket.priority,
        "message_count": len(messages),
        "last_sender": last.sender_type.value if last else None,
        "last_message_preview": (last.body[:160] if last else None),
        "has_pending_draft": has_pending_draft,
        "created_at": ticket.created_at,
        "updated_at": ticket.updated_at,
    }


# --------------------------------------------------------------------------------------
# Thread view (GET /tickets/{id})
# --------------------------------------------------------------------------------------
def build_thread_view(session: Session, ticket_id: int) -> dict:
    """The full conversation with per-message agent metadata (PRD 5.6 thread view)."""
    ticket = session.get(Ticket, ticket_id)
    if ticket is None:
        raise TicketNotFound(f"ticket {ticket_id} not found")

    # Index traces by (message_id, agent_name) so each turn's hops are cheap to look up.
    traces = session.execute(
        select(AgentTrace).where(AgentTrace.ticket_id == ticket_id)
    ).scalars().all()
    trace_index: dict[tuple[int | None, str], AgentTrace] = {
        (tr.message_id, tr.agent_name): tr for tr in traces
    }

    messages = sorted(ticket.messages, key=lambda m: (m.created_at, m.id))
    thread: list[dict] = []
    last_customer_id: int | None = None
    for msg in messages:
        entry = {
            "id": msg.id,
            "sender_type": msg.sender_type.value,
            "body": msg.body,
            "created_at": msg.created_at,
            "ai_meta": None,
        }
        # Only genuine AI output gets the reasoning panel (triage/rag from that turn's
        # customer message; resolver/supervisor from the AI message itself).
        if msg.sender_type in _AI_AUTHORED:
            entry["ai_meta"] = _ai_meta(trace_index, last_customer_id, msg.id)
        thread.append(entry)

        if msg.sender_type == SenderType.customer:
            last_customer_id = msg.id

    edits = session.execute(
        select(HumanEdit).where(HumanEdit.ticket_id == ticket_id).order_by(HumanEdit.created_at)
    ).scalars().all()

    # Reviewer lifecycle events (release / resolve / take-over) for the audit timeline.
    events = [
        {
            "action": (tr.output or {}).get("action"),
            "note": (tr.output or {}).get("note"),
            "created_at": tr.created_at,
        }
        for tr in sorted(traces, key=lambda t: (t.created_at, t.id))
        if tr.agent_name == REVIEWER
    ]

    return {
        "ticket": {
            "ticket_id": ticket.id,
            "customer_email": ticket.customer_email,
            "reply_to_alias": ticket.reply_to_alias,
            "subject": ticket.subject,
            "status": ticket.status.value,
            "category": ticket.category,
            "urgency": ticket.priority,
            "created_at": ticket.created_at,
            "updated_at": ticket.updated_at,
        },
        "messages": thread,
        "edits": [_edit_summary(e) for e in edits],
        "events": events,
    }


def _ai_meta(
    trace_index: dict[tuple[int | None, str], AgentTrace],
    customer_msg_id: int | None,
    hop_msg_id: int | None,
) -> dict:
    """Assemble the triage/RAG/resolver/supervisor labels for one AI message."""
    triage = trace_index.get((customer_msg_id, "triage"))
    rag = trace_index.get((customer_msg_id, "rag"))
    resolver = trace_index.get((hop_msg_id, "resolver"))
    supervisor = trace_index.get((hop_msg_id, "supervisor"))
    return {
        "triage": (
            {
                "category": triage.output.get("category"),
                "urgency": triage.output.get("urgency"),
                "confidence": triage.confidence_score,
            }
            if triage and triage.output
            else None
        ),
        "rag": (
            {
                "status": rag.output.get("status"),
                "top_similarity": rag.output.get("top_similarity"),
                "sources": _sources(rag.output.get("chunks", [])),
            }
            if rag and rag.output
            else None
        ),
        "resolver": (
            {"confidence": resolver.confidence_score} if resolver else None
        ),
        "supervisor": (
            {
                "auto_send": supervisor.output.get("auto_send"),
                "reason": supervisor.output.get("reason"),
            }
            if supervisor and supervisor.output
            else None
        ),
    }


def _sources(chunks: list[dict]) -> list[str]:
    seen: list[str] = []
    for chunk in chunks:
        src = chunk.get("source")
        if src and src not in seen:
            seen.append(src)
    return seen


def _edit_summary(edit: HumanEdit) -> dict:
    return {
        "id": edit.id,
        "action": edit.action,
        "edited": edit.edited,
        "similarity": edit.similarity,
        "draft_message_id": edit.draft_message_id,
        "sent_message_id": edit.sent_message_id,
        "created_at": edit.created_at,
    }


# --------------------------------------------------------------------------------------
# Actions (POST /tickets/{id}/...)
# --------------------------------------------------------------------------------------
@dataclass
class ReviewOutcome:
    ticket_id: int
    status: str
    action: str
    sent_message_id: int | None = None
    edited: bool = False
    similarity: float | None = None


def _latest_pending_draft(session: Session, ticket_id: int) -> Message | None:
    return session.execute(
        select(Message)
        .where(Message.ticket_id == ticket_id, Message.sender_type == SenderType.ai_draft)
        .order_by(Message.created_at.desc(), Message.id.desc())
    ).scalars().first()


def _require_ticket(session: Session, ticket_id: int) -> Ticket:
    ticket = session.get(Ticket, ticket_id)
    if ticket is None:
        raise TicketNotFound(f"ticket {ticket_id} not found")
    return ticket


def _log_event(session: Session, ticket_id: int, action: str, note: str) -> None:
    """Record a reviewer lifecycle event for the thread's audit timeline."""
    session.add(
        AgentTrace(
            ticket_id=ticket_id,
            agent_name=REVIEWER,
            message_id=None,
            output={"action": action, "note": note},
        )
    )


def approve_and_send(session: Session, ticket_id: int) -> ReviewOutcome:
    """Approve the pending AI draft verbatim: send it, resolve the ticket, log the signal."""
    ticket = _require_ticket(session, ticket_id)
    draft = _latest_pending_draft(session, ticket_id)
    if draft is None:
        raise NoPendingDraft(f"ticket {ticket_id} has no pending draft to approve")

    sent_message_id = send_ticket_reply(session, ticket, draft.body)
    # The draft IS the sent reply — flip its type and record the Message-ID for threading.
    draft.sender_type = SenderType.ai_sent
    draft.email_meta = {**(draft.email_meta or {}), "message_id": sent_message_id}
    ticket.status = TicketStatus.resolved

    session.add(
        HumanEdit(
            ticket_id=ticket.id,
            draft_message_id=draft.id,
            sent_message_id=draft.id,
            action=APPROVE,
            ai_draft=draft.body,
            final_text=draft.body,
            edited=False,
            similarity=1.0,
        )
    )
    _log_event(session, ticket.id, "resolved", "Approved the AI draft")
    session.commit()
    log.info("review.approved", ticket_id=ticket.id, message_id=draft.id)
    return ReviewOutcome(
        ticket_id=ticket.id,
        status=ticket.status.value,
        action=APPROVE,
        sent_message_id=draft.id,
        edited=False,
        similarity=1.0,
    )


def edit_and_send(session: Session, ticket_id: int, final_text: str) -> ReviewOutcome:
    """Send the reviewer's edited text, preserve the original draft, log the edit diff."""
    final_text = final_text.strip()
    if not final_text:
        raise InvalidTicketState("edited reply text must not be empty")

    ticket = _require_ticket(session, ticket_id)
    draft = _latest_pending_draft(session, ticket_id)
    if draft is None:
        raise NoPendingDraft(f"ticket {ticket_id} has no pending draft to edit")

    ai_draft_text = draft.body
    edited = final_text != ai_draft_text
    similarity = edit_similarity(ai_draft_text, final_text)

    sent_message_id = send_ticket_reply(session, ticket, final_text)
    # Keep the original AI draft as an audit record; the sent reply is a new human message.
    sent = Message(
        ticket_id=ticket.id,
        sender_type=SenderType.human_edited,
        body=final_text,
        email_meta={"message_id": sent_message_id},
    )
    session.add(sent)
    session.flush()
    ticket.status = TicketStatus.resolved

    session.add(
        HumanEdit(
            ticket_id=ticket.id,
            draft_message_id=draft.id,
            sent_message_id=sent.id,
            action=EDIT_AND_SEND,
            ai_draft=ai_draft_text,
            final_text=final_text,
            edited=edited,
            similarity=similarity,
        )
    )
    _log_event(session, ticket.id, "resolved", "Edited the AI draft and sent")
    session.commit()
    log.info(
        "review.edited",
        ticket_id=ticket.id,
        message_id=sent.id,
        edited=edited,
        similarity=similarity,
    )
    return ReviewOutcome(
        ticket_id=ticket.id,
        status=ticket.status.value,
        action=EDIT_AND_SEND,
        sent_message_id=sent.id,
        edited=edited,
        similarity=similarity,
    )


def handle_manually(session: Session, ticket_id: int) -> ReviewOutcome:
    """Full escalation: a reviewer takes over; the AI stops drafting until released."""
    ticket = _require_ticket(session, ticket_id)
    ticket.status = TicketStatus.human_handling
    _log_event(session, ticket.id, "handled_manually", "Taken over for manual handling")
    session.commit()
    log.info("review.handle_manually", ticket_id=ticket.id)
    return ReviewOutcome(ticket_id=ticket.id, status=ticket.status.value, action="handle_manually")


def release_to_ai(session: Session, ticket_id: int) -> ReviewOutcome:
    """Release a human-handled ticket back to the AI (resumes on the next customer message)."""
    ticket = _require_ticket(session, ticket_id)
    if ticket.status != TicketStatus.human_handling:
        raise InvalidTicketState(
            f"ticket {ticket_id} is not under human handling (status={ticket.status.value})"
        )
    # Hand back to the review queue if a draft is still pending, else reopen for the AI.
    has_pending = _latest_pending_draft(session, ticket_id) is not None
    ticket.status = (
        TicketStatus.pending_agent_review if has_pending else TicketStatus.open
    )
    _log_event(session, ticket.id, "released_to_ai", "Released back to the AI")
    session.commit()
    log.info("review.released", ticket_id=ticket.id, status=ticket.status.value)
    return ReviewOutcome(ticket_id=ticket.id, status=ticket.status.value, action="release")


def send_manual_reply(
    session: Session, ticket_id: int, reply_text: str, *, resolve: bool
) -> ReviewOutcome:
    """Send a free-form human reply (no AI draft required); optionally resolve the ticket.

    Used when a reviewer writes from scratch — a ticket with no draft (`no_grounding`) or one
    they've taken over (`human_handling`). The reply is stored as a `human_edited` message and
    dispatched through the shared outbound sender. It is deliberately NOT logged in
    `human_edits`: that table measures how far humans edit AI drafts, and a from-scratch reply
    has no draft to compare against — logging it would distort the human-edit rate.
    """
    reply_text = reply_text.strip()
    if not reply_text:
        raise InvalidTicketState("reply text must not be empty")

    ticket = _require_ticket(session, ticket_id)
    if ticket.status == TicketStatus.resolved:
        raise InvalidTicketState("cannot reply on an already-resolved ticket")

    sent_message_id = send_ticket_reply(session, ticket, reply_text)
    sent = Message(
        ticket_id=ticket.id,
        sender_type=SenderType.human_edited,
        body=reply_text,
        email_meta={"message_id": sent_message_id},
    )
    session.add(sent)
    session.flush()
    if resolve:
        ticket.status = TicketStatus.resolved
        _log_event(session, ticket.id, "resolved", "Replied and resolved")

    session.commit()
    log.info("review.manual_reply", ticket_id=ticket.id, message_id=sent.id, resolved=resolve)
    return ReviewOutcome(
        ticket_id=ticket.id, status=ticket.status.value, action="reply", sent_message_id=sent.id
    )


def resolve_ticket(session: Session, ticket_id: int) -> ReviewOutcome:
    """Mark a ticket resolved without sending a reply (e.g. handled out-of-band)."""
    ticket = _require_ticket(session, ticket_id)
    ticket.status = TicketStatus.resolved
    _log_event(session, ticket.id, "resolved", "Resolved without a reply")
    session.commit()
    log.info("review.resolved", ticket_id=ticket.id)
    return ReviewOutcome(ticket_id=ticket.id, status=ticket.status.value, action="resolve")
