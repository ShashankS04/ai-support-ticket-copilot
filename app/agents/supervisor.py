"""Supervisor decision (PRD 5.2 final decision, 5.4).

The orchestrator's final call: combine the RAG relevance gate, the resolver's self-reported
confidence, and the taxonomy's urgency escalation flag into a single auto-send-vs-review
routing decision. `decide_routing` is a pure function so the routing policy is unit-testable
without a graph, DB, or LLM.

Policy (confirmed for Phase 3): auto-send only when ALL hold —
  1. RAG returned `confident` context (otherwise the resolver never even drafted), AND
  2. the triaged urgency does not require escalation (the taxonomy's `escalation_required`
     flag is a hard human gate — e.g. `high` urgency always gets a person), AND
  3. the resolver's confidence in its own draft clears the threshold.
Anything else routes to the human review queue, with a reason for observability.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.agents.rag import CONFIDENT

# Routing reasons (also the decision "outcome" recorded on the supervisor trace).
AUTO_SEND = "auto_send"
NO_GROUNDING = "no_grounding"
ESCALATION_REQUIRED = "escalation_required"
LOW_CONFIDENCE = "low_confidence"


@dataclass
class RoutingDecision:
    auto_send: bool
    reason: str


def decide_routing(
    rag_status: str,
    resolver_confidence: float | None,
    escalation_required: bool,
    *,
    confidence_threshold: float,
) -> RoutingDecision:
    """Map the pipeline's confidence signals to an auto-send / review decision."""
    if rag_status != CONFIDENT:
        # RAG wasn't confident, so the resolver was skipped — nothing to auto-send.
        return RoutingDecision(auto_send=False, reason=NO_GROUNDING)
    if escalation_required:
        return RoutingDecision(auto_send=False, reason=ESCALATION_REQUIRED)
    if resolver_confidence is None or resolver_confidence < confidence_threshold:
        return RoutingDecision(auto_send=False, reason=LOW_CONFIDENCE)
    return RoutingDecision(auto_send=True, reason=AUTO_SEND)
