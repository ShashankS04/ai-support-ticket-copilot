"""Phase 3 supervisor routing tests — pure, no DB or network required."""

from __future__ import annotations

from app.agents.rag import CONFIDENT, LOW_CONFIDENCE, NO_GOOD_MATCH
from app.agents.supervisor import (
    AUTO_SEND,
    ESCALATION_REQUIRED,
    NO_GROUNDING,
    decide_routing,
)
from app.agents.supervisor import (
    LOW_CONFIDENCE as LOW_CONF_REASON,
)


def _route(rag_status, resolver_conf, escalation):
    return decide_routing(
        rag_status, resolver_conf, escalation, confidence_threshold=0.70
    )


def test_auto_send_when_confident_high_conf_no_escalation() -> None:
    d = _route(CONFIDENT, 0.9, False)
    assert d.auto_send is True
    assert d.reason == AUTO_SEND


def test_threshold_is_inclusive() -> None:
    assert _route(CONFIDENT, 0.70, False).auto_send is True


def test_low_resolver_confidence_routes_to_review() -> None:
    d = _route(CONFIDENT, 0.69, False)
    assert d.auto_send is False
    assert d.reason == LOW_CONF_REASON


def test_escalation_flag_is_a_hard_human_gate() -> None:
    # Even with a confident gate and high resolver confidence, escalation forces review.
    d = _route(CONFIDENT, 0.99, True)
    assert d.auto_send is False
    assert d.reason == ESCALATION_REQUIRED


def test_no_grounding_when_rag_not_confident() -> None:
    # Resolver never ran (confidence None) -> no_grounding, regardless of escalation.
    for status in (LOW_CONFIDENCE, NO_GOOD_MATCH):
        d = decide_routing(status, None, False, confidence_threshold=0.70)
        assert d.auto_send is False
        assert d.reason == NO_GROUNDING


def test_grounding_checked_before_escalation() -> None:
    # A non-confident gate reports no_grounding even if the urgency also escalates.
    d = decide_routing(NO_GOOD_MATCH, None, True, confidence_threshold=0.70)
    assert d.reason == NO_GROUNDING
