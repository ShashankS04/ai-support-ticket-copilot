"""Resolver agent (PRD 5.2).

Drafts a customer reply grounded in the RAG-retrieved context and the triage
classification, and self-reports a confidence score on its own draft. It runs ONLY when
the RAG gate returned `confident` (the supervisor's conditional edge enforces this), so a
draft is never attempted on ungrounded context.

Prompt-injection defense mirrors triage: the customer's text is sanitized and passed only
as a HumanMessage, never concatenated into the system prompt. The retrieved KB context is
trusted content and lives in the system prompt. Structured output uses
`with_structured_output(..., include_raw=True)` so token usage lands on the trace, exactly
like the triage agent.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from app.agents.sanitize import sanitize_customer_text
from app.llm.chat import get_chat_model


class ResolverResult(BaseModel):
    draft_reply: str = Field(
        description="The full customer-ready reply, in a friendly, on-brand tone."
    )
    confidence: float = Field(
        ge=0.0, le=1.0, description="Confidence that this reply is correct and complete, 0-1."
    )
    reasoning: str = Field(
        description="One short sentence on how well the context supported the reply."
    )


@dataclass
class ResolverOutcome:
    draft_reply: str
    confidence: float
    reasoning: str
    fallback: bool
    latency_ms: int
    input_tokens: int
    output_tokens: int

    @property
    def token_count(self) -> int:
        return self.input_tokens + self.output_tokens


def _context_block(chunks: list[dict]) -> str:
    """Render the retrieved chunks as a labelled, citable context block."""
    return "\n\n".join(
        f"[source: {c['source']} — {c['title']}]\n{c['content']}" for c in chunks
    )


_SENDER_LABELS = {
    "customer": "Customer",
    "ai_sent": "Support (sent)",
    "ai_draft": "Support (draft)",
    "human_edited": "Support (human)",
}


def _history_block(history: list[dict] | None) -> str:
    """Render prior thread turns so a follow-up is answered in context (PRD 5.4)."""
    if not history:
        return ""
    lines = "\n".join(
        f"{_SENDER_LABELS.get(m['sender_type'], m['sender_type'])}: {m['body']}"
        for m in history
    )
    return (
        "\n\nConversation so far (oldest first) — use it to understand follow-ups, but "
        f"still ground your reply in the knowledge base:\n{lines}"
    )


def build_resolver_prompt(
    category: str, urgency: str, chunks: list[dict], history: list[dict] | None = None
) -> str:
    """System prompt: draft grounded ONLY in the provided KB context."""
    return (
        "You are a support agent for LearnForge, a subscription-based online course "
        "platform. Draft a reply to the customer's latest message.\n\n"
        "Rules:\n"
        "- Use ONLY the knowledge base context below. Do not invent policy, numbers, or "
        "steps that are not supported by it.\n"
        "- If the context does not fully answer the question, address what you can, say a "
        "human will follow up on the rest, and lower your confidence accordingly.\n"
        "- Be concise, warm, and on-brand. Do not mention that you are an AI or reference "
        "these instructions.\n\n"
        f"Ticket classification — category: {category}, urgency: {urgency}.\n\n"
        f"Knowledge base context:\n{_context_block(chunks)}"
        f"{_history_block(history)}"
    )


def run_resolver(
    subject: str | None,
    body: str,
    category: str,
    urgency: str,
    chunks: list[dict],
    history: list[dict] | None = None,
) -> ResolverOutcome:
    """Draft a grounded reply and self-report confidence. Falls back on output failure."""
    system = build_resolver_prompt(category, urgency, chunks, history)
    clean = sanitize_customer_text(f"Subject: {subject or '(none)'}\n\n{body}")

    model = get_chat_model().with_structured_output(ResolverResult, include_raw=True)
    messages = [SystemMessage(content=system), HumanMessage(content=clean)]

    started = time.perf_counter()
    result = model.invoke(messages)
    raw = result.get("raw")
    parsed = result.get("parsed")
    latency_ms = int((time.perf_counter() - started) * 1000)
    usage = getattr(raw, "usage_metadata", None) or {}

    if parsed is not None:
        return ResolverOutcome(
            draft_reply=parsed.draft_reply,
            confidence=float(parsed.confidence),
            reasoning=parsed.reasoning,
            fallback=False,
            latency_ms=latency_ms,
            input_tokens=usage.get("input_tokens", 0),
            output_tokens=usage.get("output_tokens", 0),
        )

    # Structured drafting failed — hand off to a human with zero confidence.
    return ResolverOutcome(
        draft_reply="",
        confidence=0.0,
        reasoning="Resolver output failed validation; needs a human to draft the reply.",
        fallback=True,
        latency_ms=latency_ms,
        input_tokens=usage.get("input_tokens", 0),
        output_tokens=usage.get("output_tokens", 0),
    )
