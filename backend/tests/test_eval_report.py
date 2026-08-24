"""Pure unit tests for report aggregation, delta, and gate math (no DB/network)."""

from __future__ import annotations

from app.eval import (
    BASELINE,
    M_CLASSIFICATION,
    M_RAG_TOP1,
    M_RESOLUTION,
    MULTI_AGENT,
)
from app.eval.report import (
    MetricResult,
    deltas,
    gate_status,
    render_console,
    summarize,
)


def _r(variant, metric, score):
    return MetricResult(case_id="c", variant=variant, metric=metric, score=score)


def _results():
    return [
        _r(MULTI_AGENT, M_CLASSIFICATION, 1.0),
        _r(MULTI_AGENT, M_CLASSIFICATION, 0.0),  # mean 0.5
        _r(MULTI_AGENT, M_RESOLUTION, 0.9),
        _r(MULTI_AGENT, M_RAG_TOP1, 1.0),
        _r(MULTI_AGENT, M_RAG_TOP1, None),  # skipped, excluded from mean
        _r(BASELINE, M_CLASSIFICATION, 0.0),
        _r(BASELINE, M_CLASSIFICATION, 0.0),  # mean 0.0
        _r(BASELINE, M_RESOLUTION, 0.6),
    ]


def test_summarize_means_and_counts_ignore_none():
    s = summarize(_results())
    assert s[MULTI_AGENT][M_CLASSIFICATION] == {"mean": 0.5, "n": 2}
    assert s[MULTI_AGENT][M_RAG_TOP1] == {"mean": 1.0, "n": 1}  # None dropped
    assert s[BASELINE][M_CLASSIFICATION] == {"mean": 0.0, "n": 2}


def test_deltas_only_for_shared_metrics():
    s = summarize(_results())
    d = deltas(s)
    assert d[M_CLASSIFICATION] == 0.5  # 0.5 − 0.0
    assert round(d[M_RESOLUTION], 3) == 0.3  # 0.9 − 0.6
    assert M_RAG_TOP1 not in d  # baseline never scored it


def test_gate_status_vs_prd_targets():
    s = summarize(_results())
    g = gate_status(s)
    assert g[M_CLASSIFICATION]["pass"] is False  # 0.5 < 0.85
    assert g[M_RAG_TOP1]["pass"] is True  # 1.0 ≥ 0.80
    assert g[M_RESOLUTION]["pass"] is True  # 0.9 ≥ 0.80


def test_render_console_runs_and_mentions_metrics():
    text = render_console(summarize(_results()))
    assert "multi_agent" in text and "baseline" in text and "delta" in text
    assert M_CLASSIFICATION in text
    assert "PASS" in text or "FAIL" in text
