"""End-to-end eval quality gates (PRD §7).

These run the LIVE pipeline + LLM judge, so they need the DB (seeded taxonomy + KB) and an
LLM key. They are marked `eval` and excluded from the default `pytest -q` run — invoke them
explicitly with `pytest -m eval`. They serve as the CI quality gate for the multi-agent
pipeline and as the before/after proof point against the naive baseline.
"""

from __future__ import annotations

import pytest

from app.eval import BASELINE, M_CLASSIFICATION, M_RESOLUTION, MULTI_AGENT
from app.eval.dataset import load_golden_set
from app.eval.evaluate import evaluate_case
from app.eval.report import gate_status, summarize

pytestmark = pytest.mark.eval


@pytest.fixture(scope="module")
def multi_agent_summary():
    # run_ragas=False keeps the gate to GEval (~1 judge call/case); the RAGAS metrics fan out
    # into many calls each and rate-limit on modest keys. Run RAGAS via the CLI when needed.
    golden = load_golden_set()
    results = []
    for case in golden.cases:
        results.extend(evaluate_case(case, MULTI_AGENT, run_ragas=False))
    return summarize(results)


def test_multi_agent_meets_prd_gates(multi_agent_summary):
    gates = gate_status(multi_agent_summary)
    assert gates, "no gated metrics were produced"
    failures = {m: g for m, g in gates.items() if not g["pass"]}
    assert not failures, "PRD §7 gates failed: " + ", ".join(
        f"{m}={g['mean']:.3f}<{g['target']}" for m, g in failures.items()
    )


def test_multi_agent_beats_baseline_on_shared_metrics():
    """The core before/after proof point: multi-agent ≥ baseline on comparable metrics."""
    golden = load_golden_set()
    cases = golden.cases[:8]  # a representative slice keeps this gate fast
    ma, base = [], []
    for case in cases:
        ma.extend(evaluate_case(case, MULTI_AGENT, run_ragas=False))
        base.extend(evaluate_case(case, BASELINE, run_ragas=False))
    ma_s, base_s = summarize(ma), summarize(base)

    for metric in (M_CLASSIFICATION, M_RESOLUTION):
        if metric in ma_s.get(MULTI_AGENT, {}) and metric in base_s.get(BASELINE, {}):
            assert ma_s[MULTI_AGENT][metric]["mean"] >= base_s[BASELINE][metric]["mean"], (
                f"multi-agent regressed vs baseline on {metric}"
            )


def test_resolution_quality_geval_gate():
    """DeepEval GEval directly, on a grounded case — demonstrates the assert_test gate."""
    from deepeval import assert_test
    from deepeval.metrics import GEval
    from deepeval.test_case import LLMTestCase, LLMTestCaseParams

    from app.eval.judge import get_deepeval_judge
    from app.eval.metrics import _RESOLUTION_STEPS
    from app.eval.runners import run_multi_agent

    golden = load_golden_set()
    case = next(c for c in golden.cases if c.id == "LF-1002")  # grounded, auto-sendable
    out = run_multi_agent(case)
    assert out.draft_reply, "expected a drafted reply for a grounded case"

    metric = GEval(
        name="ResolutionQuality",
        model=get_deepeval_judge(),
        evaluation_steps=_RESOLUTION_STEPS,
        evaluation_params=[
            LLMTestCaseParams.INPUT,
            LLMTestCaseParams.ACTUAL_OUTPUT,
            LLMTestCaseParams.EXPECTED_OUTPUT,
            LLMTestCaseParams.RETRIEVAL_CONTEXT,
        ],
        threshold=0.8,
    )
    tc = LLMTestCase(
        input=case.message,
        actual_output=out.draft_reply,
        expected_output=case.reference_answer or "",
        retrieval_context=out.retrieved_contexts or None,
    )
    assert_test(tc, [metric])
