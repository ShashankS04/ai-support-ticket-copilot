"""Phase 4 thread-matching tests — pure, no DB or network required."""

from __future__ import annotations

import pytest

from app.services.threading import InboundEmail, parse_ticket_id

DOMAIN = "support.learnforge.example"


def test_parses_plain_alias() -> None:
    assert parse_ticket_id("ticket+42@support.learnforge.example", DOMAIN) == 42


def test_parses_alias_with_display_name() -> None:
    assert parse_ticket_id("LearnForge <ticket+7@support.learnforge.example>", DOMAIN) == 7


def test_is_case_insensitive_on_domain() -> None:
    assert parse_ticket_id("ticket+3@SUPPORT.LearnForge.Example", DOMAIN) == 3


def test_rejects_wrong_domain() -> None:
    assert parse_ticket_id("ticket+5@evil.example", DOMAIN) is None


def test_rejects_non_alias_local_part() -> None:
    assert parse_ticket_id("support@support.learnforge.example", DOMAIN) is None


def test_rejects_non_numeric_suffix() -> None:
    assert parse_ticket_id("ticket+abc@support.learnforge.example", DOMAIN) is None


def test_inbound_email_requires_body() -> None:
    with pytest.raises(ValueError):
        InboundEmail(from_email="a@x.com", body="")


def test_inbound_email_defaults() -> None:
    email = InboundEmail(from_email="a@x.com", body="hi")
    assert email.recipients == []
    assert email.references == []
    assert email.in_reply_to is None
