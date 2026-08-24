"""Phase 2 RRF fusion + relevance-gate tests — pure, no DB or network required."""

from __future__ import annotations

from app.agents.rag import (
    CONFIDENT,
    LOW_CONFIDENCE,
    NO_GOOD_MATCH,
    decide_relevance,
)
from app.rag.retrieval import reciprocal_rank_fusion


def _decide(sim: float, n: int = 1) -> str:
    return decide_relevance(
        sim, n, confident_threshold=0.60, min_similarity=0.45
    )


def test_gate_confident_at_or_above_threshold() -> None:
    assert _decide(0.60) == CONFIDENT
    assert _decide(0.9) == CONFIDENT


def test_gate_low_confidence_band() -> None:
    assert _decide(0.45) == LOW_CONFIDENCE
    assert _decide(0.59) == LOW_CONFIDENCE


def test_gate_no_good_match_below_min_or_empty() -> None:
    assert _decide(0.44) == NO_GOOD_MATCH
    assert _decide(0.0) == NO_GOOD_MATCH
    assert decide_relevance(
        0.99, 0, confident_threshold=0.60, min_similarity=0.45
    ) == NO_GOOD_MATCH  # no results overrides a high stray similarity


def test_rrf_rewards_agreement_across_retrievers() -> None:
    # id 2 is mid-rank in both lists; id 1 tops dense only, id 9 tops lexical only.
    dense = [1, 2, 3]
    lexical = [9, 2, 3]
    scores = reciprocal_rank_fusion([dense, lexical], k=60)
    # Appearing in both lists, id 2 should outrank the single-list leaders.
    assert scores[2] > scores[1]
    assert scores[2] > scores[9]


def test_rrf_rank_order_within_a_list() -> None:
    scores = reciprocal_rank_fusion([[10, 20, 30]], k=60)
    assert scores[10] > scores[20] > scores[30]


def test_rrf_empty_lists() -> None:
    assert reciprocal_rank_fusion([[], []]) == {}
