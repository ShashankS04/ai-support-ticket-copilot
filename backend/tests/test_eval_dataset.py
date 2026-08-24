"""Pure unit tests for the golden-set loader (no DB/network)."""

from __future__ import annotations

import pytest

from app.eval.dataset import parse_golden_set


def _case(cid="LF-1", **over):
    base = {
        "id": cid,
        "message": "hello",
        "expected_category": "payment_issue",
        "expected_urgency": "low",
        "expect_escalate": False,
        "expected_source_doc": "refund_policy.md",
    }
    base.update(over)
    return base


def test_parses_valid_set_and_defaults():
    gs = parse_golden_set({"taxonomy_version": 3, "cases": [_case()]})
    assert gs.taxonomy_version == 3
    assert len(gs) == 1
    c = gs.cases[0]
    assert c.id == "LF-1"
    assert c.expect_escalate is False
    assert c.history == []  # defaults to empty list, not None
    assert c.reference_answer is None


def test_off_topic_case_allows_null_labels():
    off_topic = _case(
        "OT-1",
        expected_category=None,
        expected_urgency=None,
        expected_source_doc=None,
        expect_escalate=True,
    )
    gs = parse_golden_set({"taxonomy_version": 1, "cases": [off_topic]})
    c = gs.cases[0]
    assert c.expected_category is None and c.expected_urgency is None
    assert c.expect_escalate is True


def test_history_is_carried_through():
    hist = [{"sender_type": "customer", "body": "prev"}]
    gs = parse_golden_set({"taxonomy_version": 1, "cases": [_case(history=hist)]})
    assert gs.cases[0].history == hist


@pytest.mark.parametrize(
    "data, match",
    [
        ({"taxonomy_version": 1, "cases": []}, "no `cases`"),
        ({"cases": [_case()]}, "taxonomy_version"),
        ({"taxonomy_version": 1, "cases": [{"message": "x"}]}, "missing an `id`"),
        ({"taxonomy_version": 1, "cases": [{"id": "A"}]}, "missing a `message`"),
        ({"taxonomy_version": 1, "cases": [_case("D"), _case("D")]}, "Duplicate case id"),
    ],
)
def test_invalid_sets_raise(data, match):
    with pytest.raises(ValueError, match=match):
        parse_golden_set(data)
