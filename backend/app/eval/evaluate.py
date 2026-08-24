"""Orchestration: run a golden case through a variant and score every applicable metric.

Deterministic scorers always run; the LLM-as-judge metrics self-skip when inapplicable
(no draft, no retrieved context, no reference) and are wrapped so a single judge failure
degrades to a skipped metric rather than aborting the whole run.
"""

from __future__ import annotations

from app.eval import (
    M_CATEGORY,
    M_CLASSIFICATION,
    M_CONTEXT_PRECISION,
    M_CONTEXT_RECALL,
    M_ESCALATION,
    M_FAITHFULNESS,
    M_RAG_TOP1,
    M_RESOLUTION,
    M_URGENCY,
)
from app.eval.dataset import GoldenCase
from app.eval.report import MetricResult
from app.eval.runners import RunOutput, run_variant
from app.eval.scorers import (
    score_category,
    score_classification,
    score_escalation,
    score_rag_top1,
    score_urgency,
)
from app.logging import get_logger

log = get_logger(__name__)


def _judge(fn, case, out):
    """Run a judge metric, degrading a failure to a skipped (None) score."""
    try:
        return fn(case, out)
    except Exception as exc:  # noqa: BLE001 — one bad judge call must not kill the run
        log.warning("eval.judge.error", metric=fn.__name__, case=case.id, error=str(exc))
        return None


def score_run(
    case: GoldenCase, out: RunOutput, *, run_judge: bool = True, run_ragas: bool = True
) -> list[MetricResult]:
    r = lambda metric, score, expected, actual: MetricResult(  # noqa: E731
        case_id=case.id, variant=out.variant, metric=metric, score=score,
        expected=expected, actual=actual,
    )
    results = [
        r(M_CATEGORY, score_category(case, out), case.expected_category, out.category),
        r(M_URGENCY, score_urgency(case, out), case.expected_urgency, out.urgency),
        r(M_CLASSIFICATION, score_classification(case, out),
          {"category": case.expected_category, "urgency": case.expected_urgency},
          {"category": out.category, "urgency": out.urgency}),
        r(M_ESCALATION, score_escalation(case, out), case.expect_escalate, out.escalated),
        r(M_RAG_TOP1, score_rag_top1(case, out), case.expected_source_doc,
          out.retrieved_sources[0] if out.retrieved_sources else None),
    ]
    if run_judge:
        # Imported here so the deterministic path (and unit tests) never pull deepeval/ragas.
        from app.eval import metrics as judge_metrics

        # GEval resolution quality is ~1 judge call/case (cheap). The RAGAS metrics fan out
        # into many judge calls each, so they're separable via run_ragas for rate-limited keys.
        results.append(
            r(M_RESOLUTION, _judge(judge_metrics.score_resolution_quality, case, out),
              case.reference_answer, out.draft_reply)
        )
        if run_ragas:
            results += [
                r(M_FAITHFULNESS, _judge(judge_metrics.score_faithfulness, case, out),
                  None, out.draft_reply),
                r(M_CONTEXT_PRECISION, _judge(judge_metrics.score_context_precision, case, out),
                  case.expected_source_doc, out.retrieved_sources),
                r(M_CONTEXT_RECALL, _judge(judge_metrics.score_context_recall, case, out),
                  case.reference_answer, out.retrieved_sources),
            ]
    return results


def evaluate_case(
    case: GoldenCase,
    variant: str,
    *,
    baseline_with_kb: bool = True,
    run_judge: bool = True,
    run_ragas: bool = True,
) -> list[MetricResult]:
    out = run_variant(case, variant, baseline_with_kb=baseline_with_kb)
    return score_run(case, out, run_judge=run_judge, run_ragas=run_ragas)
