"""Inbound email webhook (PRD 5.5).

Receives a parsed inbound email (provider-agnostic JSON — a Mailgun/Postmark/SendGrid
adapter would normalize into `InboundEmail`), matches it to a ticket thread or opens a new
one, stores it as a customer message, and ENQUEUES the pipeline rather than running it
inline — so the webhook returns fast (202) and a misbehaving mailbox can't block the API.
A basic per-sender rate limit guards against runaway loops (PRD 5.8).
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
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


@router.post("/email", response_model=InboundAccepted, status_code=202)
def inbound_email(
    payload: InboundEmail, session: Session = Depends(get_session)
) -> InboundAccepted:
    settings = get_settings()

    if not check_rate_limit(payload.from_email):
        raise HTTPException(status_code=429, detail="Too many requests from this sender.")

    ticket, created = match_or_create_ticket(session, payload, settings)
    message = store_customer_message(session, ticket, payload)
    session.commit()

    # Hand off to the worker; the webhook does not wait for the pipeline to run.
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
