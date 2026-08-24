"""Pipeline variants under evaluation — the before/after core (PRD §5.9).

`run_multi_agent` invokes the real compiled LangGraph directly (persistence-free: no
`tickets`/`messages` rows, only the graph state), so the harness measures exactly what
production runs. `run_baseline` is the naive "before": a single raw-SDK LLM call that must
classify, decide send-vs-escalate, and draft in one shot — no retrieval gate, no
structured-output retry, no supervisor policy. By default the baseline is given the full KB
in-context (the docs are tiny) so it's a fair comparison — the delta then isolates the value
of routing/gating/grounding, not merely "we added a knowledge base".
"""

from __future__ import annotations

import json
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from app.agents.graph import get_pipeline_graph
from app.config import get_settings
from app.db.base import SessionLocal
from app.eval import BASELINE, MULTI_AGENT
from app.eval.dataset import GoldenCase
from app.llm.base import LLMMessage
from app.llm.factory import get_llm_client
from app.taxonomy.loader import load_active_taxonomy


@dataclass
class RunOutput:
    variant: str
    case_id: str
    category: str | None
    urgency: str | None
    escalated: bool  # NOT auto-sent → a human is involved
    auto_sent: bool
    draft_reply: str
    reason: str | None  # supervisor routing reason / baseline decision
    retrieves: bool  # whether this variant has a retriever (drives retrieval-metric applicability)
    retrieved_sources: list[str] = field(default_factory=list)  # distinct, rank order
    retrieved_contexts: list[str] = field(default_factory=list)  # chunk bodies, for RAGAS
    latency_ms: int = 0
    tokens: int = 0


def _distinct(sources: list[str]) -> list[str]:
    seen: list[str] = []
    for s in sources:
        if s not in seen:
            seen.append(s)
    return seen


# ── Multi-agent (the real pipeline) ─────────────────────────────────────────────────────
def run_multi_agent(case: GoldenCase) -> RunOutput:
    graph = get_pipeline_graph()
    # A unique thread id per run so a prior checkpoint never bleeds into this eval; multi-turn
    # context is supplied explicitly via `history`, not via the checkpointer.
    thread_id = f"eval-{case.id}-{uuid.uuid4().hex[:8]}"
    state = graph.invoke(
        {"subject": case.subject or "", "body": case.message, "history": case.history},
        config={"configurable": {"thread_id": thread_id}},
    )

    t = state["triage"]
    r = state["rag"]
    res = state.get("resolver")  # None when RAG wasn't confident (resolver skipped)
    dec = state["decision"]

    chunks = r.get("chunks", [])
    tokens = t.get("input_tokens", 0) + t.get("output_tokens", 0)
    latency = t.get("latency_ms", 0) + r.get("latency_ms", 0)
    if res:
        tokens += res.get("input_tokens", 0) + res.get("output_tokens", 0)
        latency += res.get("latency_ms", 0)

    return RunOutput(
        variant=MULTI_AGENT,
        case_id=case.id,
        category=t["category"],
        urgency=t["urgency"],
        escalated=not dec["auto_send"],
        auto_sent=dec["auto_send"],
        draft_reply=(res or {}).get("draft_reply", "") or "",
        reason=dec.get("reason"),
        retrieves=True,
        retrieved_sources=_distinct([c["source"] for c in chunks]),
        retrieved_contexts=[c["content"] for c in chunks],
        latency_ms=latency,
        tokens=tokens,
    )


# ── Naive single-prompt baseline (the "before") ─────────────────────────────────────────
def _load_kb_text() -> str:
    docs_dir = Path(get_settings().kb_docs_path)
    parts = []
    for md in sorted(docs_dir.glob("*.md")):
        parts.append(f"### {md.name}\n{md.read_text(encoding='utf-8')}")
    return "\n\n".join(parts)


def _baseline_system(with_kb: bool) -> str:
    with SessionLocal() as session:
        taxonomy = load_active_taxonomy(session)
    categories = ", ".join(taxonomy.category_ids) if taxonomy else ""
    urgencies = ", ".join(taxonomy.urgency_ids) if taxonomy else ""
    kb = f"\n\nKnowledge base:\n{_load_kb_text()}" if with_kb else ""
    return (
        "You are a one-shot support assistant for LearnForge, an online course platform. "
        "For the customer's message, do ALL of the following and reply with ONLY a JSON object "
        "(no prose, no code fences):\n"
        '{"category": <one of the categories>, "urgency": <one of the urgencies>, '
        '"action": "send" | "escalate", "draft_reply": <the reply text>}\n\n'
        f"Valid categories: {categories}\n"
        f"Valid urgencies: {urgencies}\n\n"
        'Use "escalate" (do not auto-send) when you are not confident, when the request needs a '
        "human (fraud, disputes, account security, legal, refunds you cannot verify), or when the "
        "answer is not supported by what you know."
        f"{kb}"
    )


def _parse_baseline_json(text: str) -> dict:
    """Best-effort JSON extraction from the model's reply (tolerates stray fences/prose)."""
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`")
        cleaned = cleaned[cleaned.find("{"):]
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start == -1 or end == -1:
        return {}
    try:
        return json.loads(cleaned[start : end + 1])
    except json.JSONDecodeError:
        return {}


def run_baseline(case: GoldenCase, *, with_kb: bool = True) -> RunOutput:
    system = _baseline_system(with_kb)
    history_text = ""
    if case.history:
        history_text = "Conversation so far:\n" + "\n".join(
            f"{m['sender_type']}: {m['body']}" for m in case.history
        ) + "\n\n"
    user = f"{history_text}Customer message:\n{case.message}"

    started = time.perf_counter()
    resp = get_llm_client().complete(
        system=system, messages=[LLMMessage(role="user", content=user)]
    )
    latency = int((time.perf_counter() - started) * 1000)

    parsed = _parse_baseline_json(resp.text)
    action = str(parsed.get("action", "escalate")).lower()
    auto_sent = action == "send"

    return RunOutput(
        variant=BASELINE,
        case_id=case.id,
        category=parsed.get("category"),
        urgency=parsed.get("urgency"),
        escalated=not auto_sent,
        auto_sent=auto_sent,
        draft_reply=parsed.get("draft_reply", "") or "",
        reason=action,
        retrieves=False,  # no retriever → retrieval metrics N/A for the baseline
        latency_ms=latency,
        tokens=resp.total_tokens,
    )


def run_variant(case: GoldenCase, variant: str, *, baseline_with_kb: bool = True) -> RunOutput:
    if variant == MULTI_AGENT:
        return run_multi_agent(case)
    if variant == BASELINE:
        return run_baseline(case, with_kb=baseline_with_kb)
    raise ValueError(f"Unknown variant: {variant!r}")
