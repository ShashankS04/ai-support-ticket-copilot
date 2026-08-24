"""Human review dashboard API (Phase 5, PRD 5.6).

The reviewer-facing surface over the `pending_agent_review` queue: list the queue, open a
ticket's full thread with per-message agent metadata, and act on a pending draft
(approve & send / edit & send / handle manually), plus release a human-handled ticket back
to the AI. All state changes and edit-diff logging live in `app.services.review`; this module
is a thin JSON layer that maps review errors to HTTP status codes.
"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db.base import get_session
from app.services import review as review_service
from app.services.review import (
    InvalidTicketState,
    NoPendingDraft,
    ReviewError,
    TicketNotFound,
)

router = APIRouter(prefix="/tickets", tags=["review"])


# --------------------------------------------------------------------------------------
# Response / request schemas
# --------------------------------------------------------------------------------------
class QueueRow(BaseModel):
    ticket_id: int
    customer_email: str
    subject: str | None
    status: str
    category: str | None
    urgency: str | None
    message_count: int
    last_sender: str | None
    last_message_preview: str | None
    has_pending_draft: bool
    created_at: datetime
    updated_at: datetime


class TriageMeta(BaseModel):
    category: str | None = None
    urgency: str | None = None
    confidence: float | None = None


class RagMeta(BaseModel):
    status: str | None = None
    top_similarity: float | None = None
    sources: list[str] = Field(default_factory=list)


class ResolverMeta(BaseModel):
    confidence: float | None = None


class SupervisorMeta(BaseModel):
    auto_send: bool | None = None
    reason: str | None = None


class AiMeta(BaseModel):
    triage: TriageMeta | None = None
    rag: RagMeta | None = None
    resolver: ResolverMeta | None = None
    supervisor: SupervisorMeta | None = None


class ThreadMessage(BaseModel):
    id: int
    sender_type: str
    body: str
    created_at: datetime
    ai_meta: AiMeta | None = None


class ThreadTicket(BaseModel):
    ticket_id: int
    customer_email: str
    reply_to_alias: str
    subject: str | None
    status: str
    category: str | None
    urgency: str | None
    created_at: datetime
    updated_at: datetime


class EditSummary(BaseModel):
    id: int
    action: str
    edited: bool
    similarity: float
    draft_message_id: int | None
    sent_message_id: int | None
    created_at: datetime


class TicketEvent(BaseModel):
    action: str | None = None
    note: str | None = None
    created_at: datetime


class ThreadView(BaseModel):
    ticket: ThreadTicket
    messages: list[ThreadMessage]
    edits: list[EditSummary]
    events: list[TicketEvent] = Field(default_factory=list)


class EditRequest(BaseModel):
    reply: str = Field(min_length=1, description="The reviewer's final edited reply text.")


class ReplyRequest(BaseModel):
    reply: str = Field(min_length=1, description="A free-form reply written by the reviewer.")
    resolve: bool = Field(
        default=False, description="Resolve the ticket after sending (else leave it open)."
    )


class ActionResponse(BaseModel):
    ticket_id: int
    status: str
    action: str
    sent_message_id: int | None = None
    edited: bool = False
    similarity: float | None = None


# --------------------------------------------------------------------------------------
# Error mapping
# --------------------------------------------------------------------------------------
def _raise_http(exc: ReviewError) -> None:
    if isinstance(exc, TicketNotFound):
        raise HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, NoPendingDraft):
        raise HTTPException(status_code=409, detail=str(exc))
    if isinstance(exc, InvalidTicketState):
        raise HTTPException(status_code=409, detail=str(exc))
    raise HTTPException(status_code=400, detail=str(exc))


# --------------------------------------------------------------------------------------
# Routes
# --------------------------------------------------------------------------------------
@router.get("", response_model=list[QueueRow])
def list_tickets(
    status: str | None = Query(
        default=None,
        description="Filter by ticket status (accepts the alias 'needs_review').",
    ),
    sort: str = Query(default="urgency", pattern="^(urgency|age)$"),
    session: Session = Depends(get_session),
) -> list[QueueRow]:
    """The review queue: ticket summaries, optionally filtered, sorted by urgency or age."""
    try:
        rows = review_service.build_queue(session, status=status, sort=sort)
    except ReviewError as exc:
        _raise_http(exc)
    return [QueueRow(**row) for row in rows]


@router.get("/{ticket_id}", response_model=ThreadView)
def get_thread(ticket_id: int, session: Session = Depends(get_session)) -> ThreadView:
    """The full conversation with per-message triage/RAG/resolver/supervisor metadata."""
    try:
        view = review_service.build_thread_view(session, ticket_id)
    except ReviewError as exc:
        _raise_http(exc)
    return ThreadView(**view)


@router.post("/{ticket_id}/approve", response_model=ActionResponse)
def approve(ticket_id: int, session: Session = Depends(get_session)) -> ActionResponse:
    """Approve & send the pending AI draft verbatim; resolve the ticket."""
    try:
        outcome = review_service.approve_and_send(session, ticket_id)
    except ReviewError as exc:
        _raise_http(exc)
    return ActionResponse(**outcome.__dict__)


@router.post("/{ticket_id}/edit", response_model=ActionResponse)
def edit(
    ticket_id: int, payload: EditRequest, session: Session = Depends(get_session)
) -> ActionResponse:
    """Edit & send: dispatch the reviewer's text, log the AI-vs-human diff, resolve."""
    try:
        outcome = review_service.edit_and_send(session, ticket_id, payload.reply)
    except ReviewError as exc:
        _raise_http(exc)
    return ActionResponse(**outcome.__dict__)


@router.post("/{ticket_id}/reply", response_model=ActionResponse)
def reply(
    ticket_id: int, payload: ReplyRequest, session: Session = Depends(get_session)
) -> ActionResponse:
    """Send a free-form reply written by the reviewer (no AI draft needed); optionally resolve."""
    try:
        outcome = review_service.send_manual_reply(
            session, ticket_id, payload.reply, resolve=payload.resolve
        )
    except ReviewError as exc:
        _raise_http(exc)
    return ActionResponse(**outcome.__dict__)


@router.post("/{ticket_id}/resolve", response_model=ActionResponse)
def resolve(ticket_id: int, session: Session = Depends(get_session)) -> ActionResponse:
    """Mark a ticket resolved without sending a reply."""
    try:
        outcome = review_service.resolve_ticket(session, ticket_id)
    except ReviewError as exc:
        _raise_http(exc)
    return ActionResponse(**outcome.__dict__)


@router.post("/{ticket_id}/handle", response_model=ActionResponse)
def handle(ticket_id: int, session: Session = Depends(get_session)) -> ActionResponse:
    """Full escalation: take the ticket over; the AI stops drafting until released."""
    try:
        outcome = review_service.handle_manually(session, ticket_id)
    except ReviewError as exc:
        _raise_http(exc)
    return ActionResponse(**outcome.__dict__)


@router.post("/{ticket_id}/release", response_model=ActionResponse)
def release(ticket_id: int, session: Session = Depends(get_session)) -> ActionResponse:
    """Release a human-handled ticket back to the AI pipeline."""
    try:
        outcome = review_service.release_to_ai(session, ticket_id)
    except ReviewError as exc:
        _raise_http(exc)
    return ActionResponse(**outcome.__dict__)
