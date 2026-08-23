"""Outbound email sending, behind a provider-swappable abstraction (PRD 5.5).

Mirrors the LLM abstraction: callers depend only on `get_email_sender()`, and
EMAIL_PROVIDER chooses the backend. The default `log` backend records the message and
mints a `Message-ID` (no real domain / deliverability needed for the demo) — crucially it
still returns that id, so the outbound message threads correctly with the customer's
future replies (they arrive with it in `In-Reply-To`/`References`). A real transactional
provider (Postmark/Mailgun) is a drop-in adapter selected by EMAIL_PROVIDER.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from functools import lru_cache
from typing import Protocol

from app.config import get_settings
from app.logging import get_logger

log = get_logger(__name__)


@dataclass
class SentEmail:
    message_id: str  # RFC 5322 Message-ID of the sent mail, for thread continuity
    to: str
    subject: str


def _new_message_id(domain: str) -> str:
    return f"<{uuid.uuid4().hex}@{domain}>"


class EmailSender(Protocol):
    def send(
        self,
        *,
        to: str,
        subject: str,
        body: str,
        reply_to: str,
        in_reply_to: str | None = None,
        references: list[str] | None = None,
    ) -> SentEmail: ...


class LogEmailSender:
    """Records the outbound email to the logs and returns a synthetic Message-ID."""

    def __init__(self, domain: str) -> None:
        self._domain = domain

    def send(
        self,
        *,
        to: str,
        subject: str,
        body: str,
        reply_to: str,
        in_reply_to: str | None = None,
        references: list[str] | None = None,
    ) -> SentEmail:
        message_id = _new_message_id(self._domain)
        log.info(
            "email.sent",
            backend="log",
            to=to,
            reply_to=reply_to,
            subject=subject,
            message_id=message_id,
            in_reply_to=in_reply_to,
            body_preview=body[:160],
        )
        return SentEmail(message_id=message_id, to=to, subject=subject)


@lru_cache
def get_email_sender() -> EmailSender:
    settings = get_settings()
    provider = settings.email_provider.lower()
    if provider == "log":
        return LogEmailSender(settings.support_domain)
    # A real provider (postmark/mailgun) would construct its HTTP-API-backed sender here.
    raise ValueError(f"Unsupported EMAIL_PROVIDER: {settings.email_provider!r}")
