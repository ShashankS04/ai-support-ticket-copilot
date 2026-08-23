"""Inbound email → ticket thread matching (PRD 5.5).

A ticket is a conversation, so an inbound email must be matched to the right existing
thread or start a new one. Two strategies, in priority order:

  1. Reply-to alias — the primary, reliable matcher. Outbound mail comes from
     `ticket+<id>@<support_domain>`, so a reply's recipient carries the ticket id.
     Subject-line matching is deliberately avoided (`Re: Re: Fwd:` chains are unreliable).
  2. `In-Reply-To` / `References` headers — fallback, matched against the `Message-ID`s of
     outbound mail we stored in `messages.email_meta`.

No match → a new ticket (and a freshly minted alias). `parse_ticket_id` is pure so the
alias grammar is unit-testable without a database.
"""

from __future__ import annotations

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import Message, SenderType, Ticket, TicketStatus


class InboundEmail(BaseModel):
    """Provider-agnostic normalized inbound email (parsed from the webhook payload)."""

    from_email: str
    recipients: list[str] = Field(default_factory=list)  # To + Cc addresses
    subject: str | None = None
    body: str = Field(min_length=1)
    message_id: str | None = None
    in_reply_to: str | None = None
    references: list[str] = Field(default_factory=list)


def _extract_address(raw: str) -> str:
    """Strip a display name, returning the bare address (`A B <a@b>` -> `a@b`)."""
    raw = raw.strip()
    if "<" in raw and ">" in raw:
        return raw[raw.index("<") + 1 : raw.index(">")].strip()
    return raw


def parse_ticket_id(address: str, support_domain: str) -> int | None:
    """Extract the ticket id from a `ticket+<id>@<support_domain>` alias, else None."""
    local, _, domain = _extract_address(address).lower().partition("@")
    if domain != support_domain.lower():
        return None
    if not local.startswith("ticket+"):
        return None
    suffix = local[len("ticket+") :]
    return int(suffix) if suffix.isdigit() else None


def _match_by_alias(session: Session, inbound: InboundEmail, domain: str) -> Ticket | None:
    for address in inbound.recipients:
        ticket_id = parse_ticket_id(address, domain)
        if ticket_id is not None:
            ticket = session.get(Ticket, ticket_id)
            if ticket is not None:
                return ticket
    return None


def _match_by_headers(session: Session, inbound: InboundEmail) -> Ticket | None:
    ref_ids = [r for r in [inbound.in_reply_to, *inbound.references] if r]
    if not ref_ids:
        return None
    message = session.execute(
        select(Message).where(Message.email_meta["message_id"].astext.in_(ref_ids))
    ).scalars().first()
    return session.get(Ticket, message.ticket_id) if message else None


def match_or_create_ticket(
    session: Session, inbound: InboundEmail, settings: Settings
) -> tuple[Ticket, bool]:
    """Return (ticket, created). Reopens a resolved ticket that receives a new reply."""
    ticket = _match_by_alias(session, inbound, settings.support_domain) or _match_by_headers(
        session, inbound
    )
    if ticket is not None:
        if ticket.status == TicketStatus.resolved:
            ticket.status = TicketStatus.reopened
        return ticket, False

    ticket = Ticket(
        customer_email=inbound.from_email,
        reply_to_alias="pending",
        status=TicketStatus.open,
        subject=inbound.subject,
    )
    session.add(ticket)
    session.flush()
    ticket.reply_to_alias = f"ticket+{ticket.id}@{settings.support_domain}"
    return ticket, True


def store_customer_message(session: Session, ticket: Ticket, inbound: InboundEmail) -> Message:
    """Persist the inbound email as a customer message, keeping its headers for threading."""
    message = Message(
        ticket_id=ticket.id,
        sender_type=SenderType.customer,
        body=inbound.body,
        email_meta={
            "message_id": inbound.message_id,
            "in_reply_to": inbound.in_reply_to,
            "references": inbound.references,
        },
    )
    session.add(message)
    session.flush()
    return message
