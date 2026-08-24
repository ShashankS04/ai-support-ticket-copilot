"""Triage agent (PRD 5.2, 5.3).

Classifies a ticket into one configured category + urgency with a self-reported
confidence. The output schema and system prompt are BOTH generated from the active
taxonomy, so adding/renaming a category never touches this code. Malformed output
triggers one retry, then falls back to `unclassified` for human classification.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Literal

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field, create_model

from app.agents.sanitize import sanitize_customer_text
from app.llm.chat import get_chat_model
from app.taxonomy.schema import TaxonomyConfig

UNCLASSIFIED = "unclassified"


@dataclass
class TriageOutcome:
    category: str
    urgency: str
    confidence: float
    reasoning: str
    fallback: bool
    latency_ms: int
    input_tokens: int
    output_tokens: int

    @property
    def token_count(self) -> int:
        return self.input_tokens + self.output_tokens


def build_triage_schema(taxonomy: TaxonomyConfig) -> type[BaseModel]:
    """Construct the triage output model at runtime from the taxonomy IDs.

    Literal[tuple(ids)] restricts the LLM (via structured output) to exactly the
    configured category/urgency values — the dynamic equivalent of a hand-written enum.
    """
    category_type = Literal[tuple(taxonomy.category_ids)]  # type: ignore[valid-type]
    urgency_type = Literal[tuple(taxonomy.urgency_ids)]  # type: ignore[valid-type]

    return create_model(
        "TriageResult",
        category=(category_type, Field(description="The single best-fitting category id.")),
        urgency=(urgency_type, Field(description="The urgency level id for this ticket.")),
        confidence=(
            float,
            Field(ge=0.0, le=1.0, description="Confidence in this classification, 0-1."),
        ),
        reasoning=(str, Field(description="One short sentence justifying the classification.")),
    )


def build_triage_prompt(taxonomy: TaxonomyConfig) -> str:
    """Generate the triage system prompt, grounded in the category descriptions."""
    category_lines = "\n".join(
        f"- {c.id}: {c.label} — {c.description}" for c in taxonomy.categories
    )
    urgency_lines = "\n".join(
        f"- {u.id}: SLA {u.sla_hours}h"
        + (" (escalation required)" if u.escalation_required else "")
        for u in taxonomy.urgency_levels
    )
    return (
        "You are a support-ticket triage classifier. Read the customer's ticket and "
        "classify it into exactly one category and one urgency level from the lists below. "
        "Base your decision only on the category descriptions, not on assumptions.\n\n"
        f"Categories:\n{category_lines}\n\n"
        f"Urgency levels:\n{urgency_lines}\n\n"
        "Also return a confidence between 0 and 1 and one sentence of reasoning. "
        "If the ticket does not clearly fit any category, still pick the closest one but "
        "lower your confidence accordingly."
    )


def run_triage(subject: str | None, body: str, taxonomy: TaxonomyConfig) -> TriageOutcome:
    """Run triage with one retry, falling back to `unclassified` on repeated failure."""
    schema = build_triage_schema(taxonomy)
    system = build_triage_prompt(taxonomy)
    clean = sanitize_customer_text(f"Subject: {subject or '(none)'}\n\n{body}")

    model = get_chat_model().with_structured_output(schema, include_raw=True)
    messages = [SystemMessage(content=system), HumanMessage(content=clean)]

    last_raw = None
    started = time.perf_counter()
    for _ in range(2):  # initial attempt + one retry
        result = model.invoke(messages)
        last_raw = result.get("raw")
        parsed = result.get("parsed")
        if parsed is not None:
            latency_ms = int((time.perf_counter() - started) * 1000)
            usage = getattr(last_raw, "usage_metadata", None) or {}
            return TriageOutcome(
                category=parsed.category,
                urgency=parsed.urgency,
                confidence=float(parsed.confidence),
                reasoning=parsed.reasoning,
                fallback=False,
                latency_ms=latency_ms,
                input_tokens=usage.get("input_tokens", 0),
                output_tokens=usage.get("output_tokens", 0),
            )

    # Both attempts failed structured validation -> hand off to a human.
    latency_ms = int((time.perf_counter() - started) * 1000)
    usage = getattr(last_raw, "usage_metadata", None) or {}
    return TriageOutcome(
        category=UNCLASSIFIED,
        urgency=UNCLASSIFIED,
        confidence=0.0,
        reasoning="Structured triage output failed validation twice; needs human classification.",
        fallback=True,
        latency_ms=latency_ms,
        input_tokens=usage.get("input_tokens", 0),
        output_tokens=usage.get("output_tokens", 0),
    )
