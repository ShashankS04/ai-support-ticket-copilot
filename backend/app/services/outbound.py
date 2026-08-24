"""Shared outbound-reply dispatch (Phase 4/5).

One place that sends a reply on a ticket through the swappable `EmailSender` and returns the
sent `Message-ID` for thread continuity. Used by BOTH the pipeline's auto-send path and the
Phase 5 human-review actions (approve / edit-and-send) so a reply always threads the same way
no matter who triggered it.

The reply is threaded against the ticket's most recent customer message (its `In-Reply-To`),
so a reviewer approving a draft days later still lands in the right email conversation.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Message, SenderType, Ticket
from app.email.sender import get_email_sender


def latest_customer_message(session: Session, ticket_id: int) -> Message | None:
    """The most recent inbound customer message on the ticket (for reply threading)."""
    return session.execute(
        select(Message)
        .where(Message.ticket_id == ticket_id, Message.sender_type == SenderType.customer)
        .order_by(Message.created_at.desc(), Message.id.desc())
    ).scalars().first()


def send_ticket_reply(
    session: Session, ticket: Ticket, body: str, *, in_reply_to: str | None = None
) -> str:
    """Send `body` as a reply on `ticket`; return the sent Message-ID.

    `in_reply_to` defaults to the latest customer message's Message-ID so the reply threads
    correctly; callers already holding the triggering message can pass it explicitly.
    """
    if in_reply_to is None:
        customer = latest_customer_message(session, ticket.id)
        in_reply_to = (customer.email_meta or {}).get("message_id") if customer else None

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
