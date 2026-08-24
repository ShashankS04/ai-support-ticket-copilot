"""Mailgun inbound field-mapping tests — pure, no request/DB needed."""

from __future__ import annotations

from app.api.inbound import mailgun_form_to_inbound


def test_maps_core_fields() -> None:
    form = {
        "sender": "learner@example.com",
        "recipient": "ticket+42@sandbox123.mailgun.org",
        "subject": "Re: your refund",
        "stripped-text": "Thanks, that worked!",
        "body-plain": "Thanks, that worked!\n\nOn Mon, Support wrote:\n> ...quoted...",
        "Message-Id": "<abc@mail.example>",
        "In-Reply-To": "<prev@sandbox123.mailgun.org>",
        "References": "<root@x> <prev@sandbox123.mailgun.org>",
    }
    inbound = mailgun_form_to_inbound(form)
    assert inbound.from_email == "learner@example.com"
    assert inbound.recipients == ["ticket+42@sandbox123.mailgun.org"]
    assert inbound.subject == "Re: your refund"
    # Prefers stripped-text (no quoted history) over body-plain.
    assert inbound.body == "Thanks, that worked!"
    assert inbound.message_id == "<abc@mail.example>"
    assert inbound.in_reply_to == "<prev@sandbox123.mailgun.org>"
    assert inbound.references == ["<root@x>", "<prev@sandbox123.mailgun.org>"]


def test_falls_back_to_body_plain_when_no_stripped_text() -> None:
    inbound = mailgun_form_to_inbound(
        {"sender": "a@b.com", "recipient": "x@y.com", "body-plain": "Hello there"}
    )
    assert inbound.body == "Hello there"


def test_tolerates_missing_optional_fields() -> None:
    inbound = mailgun_form_to_inbound({"sender": "a@b.com", "recipient": "x@y.com"})
    assert inbound.body == "(no text content)"  # body has min_length=1; must stay non-empty
    assert inbound.in_reply_to is None
    assert inbound.references == []


def test_splits_multiple_recipients() -> None:
    inbound = mailgun_form_to_inbound(
        {"sender": "a@b.com", "recipient": "ticket+1@s.mailgun.org, cc@other.com"}
    )
    assert inbound.recipients == ["ticket+1@s.mailgun.org", "cc@other.com"]
