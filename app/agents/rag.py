"""RAG agent (PRD 5.2, 5.8).

Embeds the ticket, runs hybrid retrieval over the knowledge base, and applies a
relevance gate BEFORE any drafting happens — so an ungrounded ticket never reaches the
resolver's LLM call. The gate reports one of `confident` / `low_confidence` /
`no_good_match` back to the supervisor, keyed off the best chunk's raw dense cosine
similarity (a calibrated 0-1 signal), not the RRF ranking score.

`decide_relevance` is a pure function so the gate's threshold logic is unit-testable
without a database or embedding call.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.llm.embeddings import get_embeddings
from app.rag.retrieval import hybrid_search

CONFIDENT = "confident"
LOW_CONFIDENCE = "low_confidence"
NO_GOOD_MATCH = "no_good_match"


@dataclass
class RagOutcome:
    status: str  # confident | low_confidence | no_good_match
    top_similarity: float  # best dense cosine similarity among results (0 if none)
    num_results: int
    chunks: list[dict] = field(default_factory=list)  # {source,title,snippet,similarity,rrf}
    latency_ms: int = 0

    @property
    def sources(self) -> list[str]:
        """Distinct source docs backing this retrieval, in rank order."""
        seen: list[str] = []
        for c in self.chunks:
            if c["source"] not in seen:
                seen.append(c["source"])
        return seen


def decide_relevance(
    top_similarity: float,
    num_results: int,
    *,
    confident_threshold: float,
    min_similarity: float,
) -> str:
    """Map the best-chunk similarity to a gate decision.

    >= confident_threshold  -> confident (resolver may draft)
    >= min_similarity        -> low_confidence (draft cautiously / likely human review)
    otherwise / no results   -> no_good_match (do not draft; escalate)
    """
    if num_results == 0 or top_similarity < min_similarity:
        return NO_GOOD_MATCH
    if top_similarity >= confident_threshold:
        return CONFIDENT
    return LOW_CONFIDENCE


def run_rag(query: str, session: Session, settings: Settings | None = None) -> RagOutcome:
    """Retrieve KB context for a ticket and gate it on relevance."""
    settings = settings or get_settings()
    started = time.perf_counter()

    # Query embedded with the asymmetric RETRIEVAL_QUERY task type (see app/llm/embeddings).
    query_embedding = get_embeddings("RETRIEVAL_QUERY").embed_query(query)

    results = hybrid_search(
        session,
        query,
        query_embedding,
        top_k=settings.rag_top_k,
        candidate_k=settings.rag_candidate_k,
        rrf_k=settings.rag_rrf_k,
    )

    similarities = [r.dense_similarity for r in results if r.dense_similarity is not None]
    top_similarity = max(similarities) if similarities else 0.0

    status = decide_relevance(
        top_similarity,
        len(results),
        confident_threshold=settings.rag_confident_threshold,
        min_similarity=settings.rag_min_similarity,
    )

    # Full chunk content is carried through (not a snippet): the resolver drafts from it,
    # and it gives the review dashboard the exact retrieved text.
    chunks = [
        {
            "source": r.source,
            "title": r.title,
            "content": r.content,
            "similarity": r.dense_similarity,
            "rrf": r.rrf_score,
        }
        for r in results
    ]

    return RagOutcome(
        status=status,
        top_similarity=top_similarity,
        num_results=len(results),
        chunks=chunks,
        latency_ms=int((time.perf_counter() - started) * 1000),
    )
