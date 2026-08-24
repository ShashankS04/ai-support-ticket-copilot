"""Deterministic (non-LLM) scorers — the exact-match half of the harness.

Classification accuracy, escalation routing, and RAG top-1 source match are exact-match
signals, so they need no LLM judge. Each scorer is a pure function returning a 0-1 score, or
`None` when the metric does not apply to this case (e.g. an off-topic ticket has no expected
category, so it's excluded from the classification mean rather than counted as a miss).
"""

from __future__ import annotations

from app.eval.dataset import GoldenCase
from app.eval.runners import RunOutput


def score_category(case: GoldenCase, out: RunOutput) -> float | None:
    if case.expected_category is None:
        return None
    return 1.0 if out.category == case.expected_category else 0.0


def score_urgency(case: GoldenCase, out: RunOutput) -> float | None:
    if case.expected_urgency is None:
        return None
    return 1.0 if out.urgency == case.expected_urgency else 0.0


def score_classification(case: GoldenCase, out: RunOutput) -> float | None:
    """Both category AND urgency correct — the headline accuracy metric (PRD §7)."""
    if case.expected_category is None or case.expected_urgency is None:
        return None
    correct = out.category == case.expected_category and out.urgency == case.expected_urgency
    return 1.0 if correct else 0.0


def score_escalation(case: GoldenCase, out: RunOutput) -> float:
    """Did the pipeline route to a human exactly when it should have (PRD §5.9)?

    `escalated` = the reply was NOT auto-sent (it went to human review / was withheld).
    """
    return 1.0 if out.escalated == case.expect_escalate else 0.0


def score_rag_top1(case: GoldenCase, out: RunOutput) -> float | None:
    """Is the expected source doc the top-1 retrieved chunk's source (PRD §7 ≥ 80%)?

    Applies only to variants that actually retrieve and to cases with a known source doc
    (off-topic cases have none and are excluded).
    """
    if case.expected_source_doc is None or not out.retrieves:
        return None
    if not out.retrieved_sources:
        return 0.0
    return 1.0 if out.retrieved_sources[0] == case.expected_source_doc else 0.0
