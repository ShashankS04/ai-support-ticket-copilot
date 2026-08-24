"""Phase 5 human-review tests — pure, no DB or network required.

Covers the edit-diff eval signal (`edit_similarity`), the queue ordering (`sort_queue`),
the queue-row summary and the thread-view metadata assembly (`_queue_row`, `_ai_meta`),
and the status-filter alias resolution. DB-mutating actions (approve/edit/handle/release)
are exercised live against Postgres in Docker.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.db.models import AgentTrace, Message, SenderType, Ticket, TicketStatus
from app.services.review import (
    InvalidTicketState,
    _ai_meta,
    _queue_row,
    _resolve_status_filter,
    edit_similarity,
    sort_queue,
)

NOW = datetime(2026, 8, 23, 12, 0, 0, tzinfo=UTC)


# --------------------------------------------------------------------------------------
# edit_similarity — the human-edit eval signal
# --------------------------------------------------------------------------------------
def test_similarity_is_one_when_sent_verbatim() -> None:
    text = "Thanks for reaching out — here is how to reset your password."
    assert edit_similarity(text, text) == 1.0


def test_similarity_high_for_minor_edit() -> None:
    draft = "Thanks for reaching out. You can reset your password in Settings."
    final = "Thanks for reaching out! You can reset your password under Settings."
    assert edit_similarity(draft, final) > 0.85


def test_similarity_low_for_full_rewrite() -> None:
    draft = "You can reset your password in Settings."
    final = "We have issued a full refund to your original payment method."
    assert edit_similarity(draft, final) < 0.5


def test_similarity_of_two_empty_strings_is_one() -> None:
    assert edit_similarity("", "") == 1.0


# --------------------------------------------------------------------------------------
# sort_queue — urgency- and age-based ordering
# --------------------------------------------------------------------------------------
RANK = {"high": 2, "medium": 12, "low": 48}  # urgency id -> SLA hours (lower == urgent)


def _row(ticket_id: int, urgency: str | None, minutes_ago: int) -> dict:
    return {
        "ticket_id": ticket_id,
        "urgency": urgency,
        "created_at": NOW - timedelta(minutes=minutes_ago),
    }


def test_urgency_sort_puts_most_urgent_first() -> None:
    rows = [_row(1, "low", 10), _row(2, "high", 5), _row(3, "medium", 1)]
    ordered = [r["ticket_id"] for r in sort_queue(rows, RANK, "urgency")]
    assert ordered == [2, 3, 1]


def test_urgency_sort_breaks_ties_by_oldest_first() -> None:
    rows = [_row(1, "high", 5), _row(2, "high", 30), _row(3, "high", 10)]
    ordered = [r["ticket_id"] for r in sort_queue(rows, RANK, "urgency")]
    assert ordered == [2, 3, 1]  # oldest (30m) first


def test_unknown_or_missing_urgency_sorts_last() -> None:
    rows = [_row(1, None, 60), _row(2, "high", 1)]
    ordered = [r["ticket_id"] for r in sort_queue(rows, RANK, "urgency")]
    assert ordered == [2, 1]


def test_age_sort_is_oldest_first_regardless_of_urgency() -> None:
    rows = [_row(1, "high", 5), _row(2, "low", 60), _row(3, "medium", 30)]
    ordered = [r["ticket_id"] for r in sort_queue(rows, RANK, "age")]
    assert ordered == [2, 3, 1]


# --------------------------------------------------------------------------------------
# _queue_row — the queue summary built from a ticket + its messages
# --------------------------------------------------------------------------------------
def _msg(mid: int, sender: SenderType, body: str, minutes_ago: int) -> Message:
    return Message(
        id=mid, sender_type=sender, body=body, created_at=NOW - timedelta(minutes=minutes_ago)
    )


def _ticket(status: TicketStatus, messages: list[Message], urgency: str | None = "high") -> Ticket:
    t = Ticket(
        id=7,
        customer_email="learner@example.com",
        reply_to_alias="ticket+7@support.learnforge.example",
        status=status,
        priority=urgency,
        category="payment_issue",
        subject="Charged twice",
        created_at=NOW - timedelta(hours=1),
        updated_at=NOW,
    )
    t.messages = messages
    return t


def test_queue_row_flags_pending_draft_and_summarizes() -> None:
    messages = [
        _msg(1, SenderType.customer, "I was charged twice!", 30),
        _msg(2, SenderType.ai_draft, "Sorry about that, we'll refund you.", 20),
    ]
    row = _queue_row(_ticket(TicketStatus.pending_agent_review, messages))
    assert row["has_pending_draft"] is True
    assert row["message_count"] == 2
    assert row["last_sender"] == "ai_draft"
    assert row["urgency"] == "high"
    assert row["status"] == "pending_agent_review"


def test_queue_row_no_pending_draft_after_send() -> None:
    messages = [
        _msg(1, SenderType.customer, "I was charged twice!", 30),
        _msg(2, SenderType.ai_sent, "We've refunded you.", 10),
    ]
    row = _queue_row(_ticket(TicketStatus.resolved, messages))
    assert row["has_pending_draft"] is False
    assert row["last_sender"] == "ai_sent"


def test_queue_row_truncates_preview_to_160_chars() -> None:
    long_body = "x" * 500
    row = _queue_row(_ticket(TicketStatus.open, [_msg(1, SenderType.customer, long_body, 5)]))
    assert len(row["last_message_preview"]) == 160


# --------------------------------------------------------------------------------------
# _ai_meta — per-turn thread metadata assembly
# --------------------------------------------------------------------------------------
def _trace(
    message_id: int, agent: str, output: dict, confidence: float | None = None
) -> AgentTrace:
    return AgentTrace(
        message_id=message_id, agent_name=agent, output=output, confidence_score=confidence
    )


def _index(*traces: AgentTrace) -> dict:
    return {(tr.message_id, tr.agent_name): tr for tr in traces}


def test_ai_meta_pulls_triage_rag_from_customer_and_resolver_from_draft() -> None:
    # Turn: customer msg 1 -> triage/rag traces on 1; ai_draft msg 2 -> resolver/supervisor on 2.
    index = _index(
        _trace(1, "triage", {"category": "payment_issue", "urgency": "high"}, 0.95),
        _trace(1, "rag", {
            "status": "confident", "top_similarity": 0.82,
            "chunks": [{"source": "refund_policy.md"}, {"source": "refund_policy.md"}],
        }),
        _trace(2, "resolver", {"draft_reply": "..."}, 0.88),
        _trace(2, "supervisor", {"auto_send": False, "reason": "escalation_required"}),
    )
    meta = _ai_meta(index, customer_msg_id=1, hop_msg_id=2)
    assert meta["triage"] == {"category": "payment_issue", "urgency": "high", "confidence": 0.95}
    assert meta["rag"]["status"] == "confident"
    assert meta["rag"]["sources"] == ["refund_policy.md"]  # deduped
    assert meta["resolver"] == {"confidence": 0.88}
    assert meta["supervisor"] == {"auto_send": False, "reason": "escalation_required"}


def test_ai_meta_handles_missing_hops_gracefully() -> None:
    # A human_edited message whose turn had no resolver trace on the hop id.
    index = _index(_trace(1, "triage", {"category": "website_issue", "urgency": "low"}, 0.7))
    meta = _ai_meta(index, customer_msg_id=1, hop_msg_id=99)
    assert meta["triage"]["category"] == "website_issue"
    assert meta["rag"] is None
    assert meta["resolver"] is None
    assert meta["supervisor"] is None


# --------------------------------------------------------------------------------------
# _resolve_status_filter — queue filter aliasing
# --------------------------------------------------------------------------------------
def test_status_filter_none_is_no_filter() -> None:
    assert _resolve_status_filter(None) is None


def test_status_filter_accepts_needs_review_alias() -> None:
    assert _resolve_status_filter("needs_review") == TicketStatus.pending_agent_review


def test_status_filter_accepts_raw_enum_value() -> None:
    assert _resolve_status_filter("resolved") == TicketStatus.resolved


def test_status_filter_rejects_unknown() -> None:
    with pytest.raises(InvalidTicketState):
        _resolve_status_filter("bogus")
