"""Outbound email sending, behind a provider-swappable abstraction (PRD 5.5).

Mirrors the LLM abstraction: callers depend only on `get_email_sender()`, and
EMAIL_PROVIDER chooses the backend. The default `log` backend records the message and
mints a `Message-ID` (no real domain / deliverability needed for the demo) — crucially it
still returns that id, so the outbound message threads correctly with the customer's
future replies (they arrive with it in `In-Reply-To`/`References`). A real transactional
provider (Postmark/Mailgun) is a drop-in adapter selected by EMAIL_PROVIDER.
"""

from __future__ import annotations

import smtplib
import uuid
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import make_msgid
from functools import lru_cache
from typing import Protocol

import httpx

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


class MailgunEmailSender:
    """Sends via the Mailgun HTTP API — works with a free sandbox domain (sends only to
    authorized recipients). Returns Mailgun's assigned Message-ID so replies keep threading.
    """

    def __init__(self, *, api_key: str, domain: str, base_url: str, sender: str) -> None:
        self._api_key = api_key
        self._domain = domain
        self._base_url = base_url.rstrip("/")
        self._sender = sender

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
        data = {
            "from": self._sender,
            "to": to,
            "subject": subject,
            "text": body,
            "h:Reply-To": reply_to,
        }
        if in_reply_to:
            data["h:In-Reply-To"] = in_reply_to
        if references:
            data["h:References"] = " ".join(references)

        resp = httpx.post(
            f"{self._base_url}/v3/{self._domain}/messages",
            auth=("api", self._api_key),
            data=data,
            timeout=30.0,
        )
        resp.raise_for_status()
        message_id = resp.json().get("id", "")
        log.info(
            "email.sent",
            backend="mailgun",
            to=to,
            reply_to=reply_to,
            subject=subject,
            message_id=message_id,
            in_reply_to=in_reply_to,
        )
        return SentEmail(message_id=message_id, to=to, subject=subject)


class SmtpEmailSender:
    """Sends via SMTP (e.g. Gmail: smtp.gmail.com:587 with an App Password).

    Completes the Gmail round trip: `reply_to_override` (set to your labeled support inbox,
    e.g. `you+support@gmail.com`) makes the customer's reply come back to a mailbox the Gmail
    Apps Script bridge watches. We set an explicit Message-ID and return it so header-based
    threading keeps working.
    """

    def __init__(
        self,
        *,
        host: str,
        port: int,
        user: str,
        password: str,
        sender: str,
        reply_to_override: str | None,
    ) -> None:
        self._host = host
        self._port = port
        self._user = user
        self._password = password
        self._sender = sender
        self._reply_to_override = reply_to_override
        self._domain = user.split("@")[-1] if "@" in user else "localhost"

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
        message_id = make_msgid(domain=self._domain)
        msg = EmailMessage()
        msg["Message-ID"] = message_id
        msg["From"] = self._sender
        msg["To"] = to
        msg["Subject"] = subject
        msg["Reply-To"] = self._reply_to_override or reply_to
        if in_reply_to:
            msg["In-Reply-To"] = in_reply_to
        if references:
            msg["References"] = " ".join(references)
        msg.set_content(body)

        with smtplib.SMTP(self._host, self._port, timeout=30) as smtp:
            smtp.starttls()
            smtp.login(self._user, self._password)
            smtp.send_message(msg)

        log.info(
            "email.sent",
            backend="smtp",
            to=to,
            reply_to=msg["Reply-To"],
            subject=subject,
            message_id=message_id,
            in_reply_to=in_reply_to,
        )
        return SentEmail(message_id=message_id, to=to, subject=subject)


@lru_cache
def get_email_sender() -> EmailSender:
    settings = get_settings()
    provider = settings.email_provider.lower()
    if provider == "log":
        return LogEmailSender(settings.support_domain)
    if provider == "smtp":
        if not settings.smtp_user or not settings.smtp_password:
            raise ValueError("SMTP_USER and SMTP_PASSWORD are required for the smtp sender")
        return SmtpEmailSender(
            host=settings.smtp_host,
            port=settings.smtp_port,
            user=settings.smtp_user,
            password=settings.smtp_password,
            sender=settings.email_from,
            reply_to_override=settings.outbound_reply_to,
        )
    if provider == "mailgun":
        if not settings.mailgun_api_key or not settings.mailgun_domain:
            raise ValueError(
                "MAILGUN_API_KEY and MAILGUN_DOMAIN are required for the mailgun sender"
            )
        return MailgunEmailSender(
            api_key=settings.mailgun_api_key,
            domain=settings.mailgun_domain,
            base_url=settings.mailgun_base_url,
            sender=settings.email_from,
        )
    # Other providers (postmark/sendgrid) would construct their HTTP-API sender here.
    raise ValueError(f"Unsupported EMAIL_PROVIDER: {settings.email_provider!r}")
