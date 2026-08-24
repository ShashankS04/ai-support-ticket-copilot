"""LLM-as-judge metrics: resolution quality (DeepEval GEval) + RAG grounding (RAGAS).

Each scorer returns a 0-1 score, or `None` when the metric does not apply (e.g. no draft was
produced, or a case with no retrieved context/reference). deepeval/ragas are imported lazily
so importing this module never requires them until a judge metric actually runs.

The GEval rubric folds correctness / completeness / tone into one score and carries explicit
bias-mitigation language (no verbosity or position preference) — a documented weakness is that
the default judge is the same model as the pipeline (self-preference bias); swap EVAL_JUDGE_*
to a stronger, different judge to remove it.
"""

from __future__ import annotations

import asyncio

from app.eval.dataset import GoldenCase
from app.eval.judge import get_deepeval_judge, get_ragas_embeddings, get_ragas_llm
from app.eval.runners import RunOutput

_RESOLUTION_STEPS = [
    "Correctness: check the reply's facts, policy, and steps agree with the expected answer "
    "and the retrieved knowledge-base context; penalize anything invented or contradictory.",
    "Completeness: check the reply actually addresses the customer's specific question, not a "
    "generic response.",
    "Tone: check the reply is warm, professional, and on-brand, and never reveals it is AI.",
    "Judge only on substance. Do NOT reward longer replies — a concise correct reply must score "
    "as high as a verbose one. Ignore the order in which information is presented.",
]


def _run_async(coro):
    return asyncio.run(coro)


def score_resolution_quality(case: GoldenCase, out: RunOutput) -> float | None:
    """GEval rubric (correctness / completeness / tone). Skips cases with no draft."""
    if not out.draft_reply.strip():
        return None  # correctly-escalated tickets produce no draft — nothing to judge
    from deepeval.metrics import GEval
    from deepeval.test_case import LLMTestCase, LLMTestCaseParams

    params = [
        LLMTestCaseParams.INPUT,
        LLMTestCaseParams.ACTUAL_OUTPUT,
        LLMTestCaseParams.EXPECTED_OUTPUT,
    ]
    if out.retrieved_contexts:
        params.append(LLMTestCaseParams.RETRIEVAL_CONTEXT)

    metric = GEval(
        name="ResolutionQuality",
        model=get_deepeval_judge(),
        evaluation_steps=_RESOLUTION_STEPS,
        evaluation_params=params,
    )
    tc = LLMTestCase(
        input=case.message,
        actual_output=out.draft_reply,
        expected_output=case.reference_answer or "",
        retrieval_context=out.retrieved_contexts or None,
    )
    metric.measure(tc)
    return float(metric.score)


def _ragas_sample(case: GoldenCase, out: RunOutput):
    from ragas.dataset_schema import SingleTurnSample

    return SingleTurnSample(
        user_input=case.message,
        response=out.draft_reply,
        retrieved_contexts=out.retrieved_contexts,
        reference=case.reference_answer,
    )


def score_faithfulness(case: GoldenCase, out: RunOutput) -> float | None:
    """RAGAS Faithfulness: is the draft grounded in the retrieved context (no hallucination)?"""
    if not out.retrieved_contexts or not out.draft_reply.strip():
        return None
    from ragas.metrics import Faithfulness

    metric = Faithfulness(llm=get_ragas_llm())
    return float(_run_async(metric.single_turn_ascore(_ragas_sample(case, out))))


def score_context_precision(case: GoldenCase, out: RunOutput) -> float | None:
    """RAGAS context precision: are the retrieved chunks relevant to the reference answer?"""
    if not out.retrieved_contexts or not case.reference_answer:
        return None
    from ragas.metrics import LLMContextPrecisionWithReference

    metric = LLMContextPrecisionWithReference(llm=get_ragas_llm())
    return float(_run_async(metric.single_turn_ascore(_ragas_sample(case, out))))


def score_context_recall(case: GoldenCase, out: RunOutput) -> float | None:
    """RAGAS context recall: did retrieval surface the context the reference answer needs?"""
    if not out.retrieved_contexts or not case.reference_answer:
        return None
    from ragas.metrics import LLMContextRecall

    metric = LLMContextRecall(llm=get_ragas_llm())
    # embeddings kept warm for metrics that need them; recall itself is LLM-only.
    get_ragas_embeddings()
    return float(_run_async(metric.single_turn_ascore(_ragas_sample(case, out))))
