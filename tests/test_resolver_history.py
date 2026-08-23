"""Phase 4 resolver multi-turn context tests — pure, no DB or network required."""

from __future__ import annotations

from app.agents.resolver import build_resolver_prompt

CHUNKS = [{"source": "refund_policy.md", "title": "Refunds", "content": "Refunds within 14 days."}]


def test_prompt_without_history_has_no_conversation_block() -> None:
    prompt = build_resolver_prompt("payment_issue", "low", CHUNKS)
    assert "Conversation so far" not in prompt
    assert "Refunds within 14 days." in prompt


def test_prompt_includes_history_with_sender_labels() -> None:
    history = [
        {"sender_type": "customer", "body": "I want a refund."},
        {"sender_type": "ai_sent", "body": "Refunds are available within 14 days."},
        {"sender_type": "customer", "body": "It has been 20 days though."},
    ]
    prompt = build_resolver_prompt("payment_issue", "low", CHUNKS, history)
    assert "Conversation so far" in prompt
    assert "Customer: I want a refund." in prompt
    assert "Support (sent): Refunds are available within 14 days." in prompt
    assert "It has been 20 days though." in prompt


def test_empty_history_is_treated_as_none() -> None:
    assert "Conversation so far" not in build_resolver_prompt("bug", "high", CHUNKS, [])
