"""Pure unit tests for the deterministic scorers (no DB/network)."""

from __future__ import annotations

from app.eval import BASELINE, MULTI_AGENT
from app.eval.dataset import GoldenCase
from app.eval.runners import RunOutput
from app.eval.scorers import (
    score_category,
    score_classification,
    score_escalation,
    score_rag_top1,
    score_urgency,
)


def _case(**over) -> GoldenCase:
    base = dict(
        id="LF-1",
        message="hi",
        expect_escalate=False,
        expected_category="payment_issue",
        expected_urgency="low",
        expected_source_doc="refund_policy.md",
    )
    base.update(over)
    return GoldenCase(**base)


def _out(variant=MULTI_AGENT, **over) -> RunOutput:
    base = dict(
        variant=variant,
        case_id="LF-1",
        category="payment_issue",
        urgency="low",
        escalated=False,
        auto_sent=True,
        draft_reply="ok",
        reason="auto_send",
        retrieves=variant == MULTI_AGENT,
        retrieved_sources=["refund_policy.md", "billing_subscription_faq.md"],
        retrieved_contexts=["..."],
    )
    base.update(over)
    return RunOutput(**base)


def test_category_and_urgency_exact_match():
    c, o = _case(), _out()
    assert score_category(c, o) == 1.0
    assert score_urgency(c, o) == 1.0
    assert score_classification(c, o) == 1.0


def test_classification_requires_both():
    assert score_classification(_case(), _out(urgency="high")) == 0.0
    assert score_classification(_case(), _out(category="website_issue")) == 0.0


def test_null_labels_skip_classification():
    c = _case(expected_category=None, expected_urgency=None)
    assert score_category(c, _out()) is None
    assert score_urgency(c, _out()) is None
    assert score_classification(c, _out()) is None


def test_escalation_matches_expectation():
    # expected NOT to escalate, and it didn't → correct
    assert score_escalation(_case(expect_escalate=False), _out(escalated=False)) == 1.0
    # expected to escalate, but it auto-sent → wrong
    assert score_escalation(_case(expect_escalate=True), _out(escalated=False)) == 0.0
    # expected to escalate, and it did → correct
    assert score_escalation(_case(expect_escalate=True), _out(escalated=True)) == 1.0


def test_rag_top1_matches_first_source():
    assert score_rag_top1(_case(), _out()) == 1.0
    assert score_rag_top1(_case(), _out(retrieved_sources=["billing_subscription_faq.md"])) == 0.0
    assert score_rag_top1(_case(), _out(retrieved_sources=[])) == 0.0


def test_rag_top1_skipped_when_no_expected_source_or_no_retriever():
    # off-topic case (no expected source) → skip
    assert score_rag_top1(_case(expected_source_doc=None), _out()) is None
    # baseline has no retriever → skip even with an expected source
    baseline_out = _out(variant=BASELINE, retrieves=False, retrieved_sources=[])
    assert score_rag_top1(_case(), baseline_out) is None
