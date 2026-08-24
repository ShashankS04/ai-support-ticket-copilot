"""Inbound email webhooks (PRD 5.5).

Two entry points, one pipeline:
  * `POST /inbound/email`   — provider-agnostic NORMALIZED JSON (`InboundEmail`). Used by
    tests and any provider once its payload has been mapped.
  * `POST /inbound/mailgun` — Mailgun's native inbound webhook (multipart/form-data), mapped
    into `InboundEmail` here. Works with a free Mailgun sandbox domain (no domain purchase).

Both match the email to a ticket thread (or open a new one), store it as a customer message,
and ENQUEUE the pipeline rather than running it inline — so the webhook returns fast (202) and
a misbehaving mailbox can't block the API. A per-sender rate limit guards against loops.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.base import get_session
from app.logging import get_logger
from app.queue.connection import get_queue
from app.ratelimit import check_rate_limit
from app.services.pipeline import run_pipeline_job
from app.services.threading import (
    InboundEmail,
    match_or_create_ticket,
    store_customer_message,
)

log = get_logger(__name__)
router = APIRouter(prefix="/inbound", tags=["inbound"])


class InboundAccepted(BaseModel):
    ticket_id: int
    message_id: int
    created: bool  # True if this opened a new ticket
    status: str
    queued_job_id: str


def mailgun_form_to_inbound(form: dict[str, str]) -> InboundEmail:
    """Map Mailgun's parsed inbound fields into our normalized `InboundEmail`.

    Prefers `stripped-text` (the reply with quoted history removed) over `body-plain`. Pure so
    the field mapping is unit-testable without a multipart request.
    """
    references = form.get("References", "") or ""
    body = (form.get("stripped-text") or form.get("body-plain") or "").strip()
    return InboundEmail(
        from_email=form.get("sender") or form.get("from") or "unknown@unknown",
        recipients=[r.strip() for r in (form.get("recipient") or "").split(",") if r.strip()],
        subject=form.get("subject"),
        body=body or "(no text content)",
        message_id=form.get("Message-Id") or form.get("message-id"),
        in_reply_to=form.get("In-Reply-To"),
        references=[r for r in references.split() if r],
    )


def _accept(session: Session, payload: InboundEmail) -> InboundAccepted:
    """Shared: rate-limit, thread-match, store, enqueue. Returns 202 details."""
    settings = get_settings()
    if not check_rate_limit(payload.from_email):
        raise HTTPException(status_code=429, detail="Too many requests from this sender.")

    ticket, created = match_or_create_ticket(session, payload, settings)
    message = store_customer_message(session, ticket, payload)
    session.commit()

    job = get_queue().enqueue(run_pipeline_job, ticket.id, message.id)
    log.info(
        "inbound.received",
        ticket_id=ticket.id,
        created=created,
        status=ticket.status.value,
        job_id=job.id,
    )
    return InboundAccepted(
        ticket_id=ticket.id,
        message_id=message.id,
        created=created,
        status=ticket.status.value,
        queued_job_id=job.id,
    )


@router.post("/email", response_model=InboundAccepted, status_code=202)
def inbound_email(
    payload: InboundEmail, session: Session = Depends(get_session)
) -> InboundAccepted:
    """Normalized JSON entry point (provider-agnostic)."""
    return _accept(session, payload)


@router.post("/mailgun", response_model=InboundAccepted, status_code=202)
async def inbound_mailgun(
    request: Request, session: Session = Depends(get_session)
) -> InboundAccepted:
    """Mailgun native inbound webhook (multipart/form-data)."""
    form = await request.form()
    fields = {k: v for k, v in form.items() if isinstance(v, str)}
    return _accept(session, mailgun_form_to_inbound(fields))
