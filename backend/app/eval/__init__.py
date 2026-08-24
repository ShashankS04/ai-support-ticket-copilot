"""Evaluation harness (Phase 6, PRD §5.9 / §7).

Scores the pipeline against a labeled golden set across three dimensions — classification
accuracy, RAG retrieval relevance, and resolution quality (LLM-as-judge) — and proves the
before/after delta against a naive single-prompt baseline. Results persist to `eval_runs`,
tagged with taxonomy version + pipeline variant, so improvement is trackable over time.

Import layout is deliberate: `dataset`, `scorers`, `report`, and `persistence` are pure /
network-free (unit-tested), while `judge`, `metrics`, and `runners` reach the live pipeline
and the LLM judge (deepeval/ragas imported lazily so the default test run needs neither).
"""

from __future__ import annotations

# Pipeline variants compared in the before/after story (stored in eval_runs.pipeline_variant).
MULTI_AGENT = "multi_agent"
BASELINE = "baseline"

# Metric identifiers (stored in eval_runs.test_case_id alongside the case id, and used as the
# report's row keys). Deterministic metrics need no LLM; the rest are LLM-as-judge.
M_CLASSIFICATION = "classification"  # category AND urgency both correct
M_CATEGORY = "category"
M_URGENCY = "urgency"
M_ESCALATION = "escalation"  # routed to a human exactly when it should be
M_RAG_TOP1 = "rag_top1"  # expected source doc is the top-1 retrieved chunk
M_RESOLUTION = "resolution_quality"  # GEval rubric: correctness / tone / completeness
M_FAITHFULNESS = "faithfulness"  # RAGAS: draft grounded in retrieved context
M_CONTEXT_PRECISION = "context_precision"  # RAGAS
M_CONTEXT_RECALL = "context_recall"  # RAGAS

# Metrics comparable across BOTH variants (drive the delta); the rest characterize retrieval
# and so apply only to the multi-agent pipeline (the baseline has no retriever).
SHARED_METRICS = (M_CLASSIFICATION, M_CATEGORY, M_URGENCY, M_ESCALATION, M_RESOLUTION)
RETRIEVAL_METRICS = (M_RAG_TOP1, M_FAITHFULNESS, M_CONTEXT_PRECISION, M_CONTEXT_RECALL)

# PRD §7 success targets (normalized 0-1). resolution_quality 0.80 == 4/5.
TARGETS = {
    M_CLASSIFICATION: 0.85,
    M_RAG_TOP1: 0.80,
    M_RESOLUTION: 0.80,
}
