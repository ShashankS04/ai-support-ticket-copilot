"""Hybrid retrieval over kb_chunks (PRD 5.2).

Two retrievers, both in Postgres, fused by Reciprocal Rank Fusion:
  * dense  — pgvector cosine distance on the `embedding` column
  * lexical — full-text `ts_rank_cd` on the generated `content_tsv` column

RRF combines the two RANKED id lists (not their raw scores), so we never have to
normalize a cosine similarity against a ts_rank — only relative ordering matters. The
raw dense cosine similarity is carried through separately because the relevance gate
(app/agents/rag.py) needs a calibrated 0-1 signal, which the RRF score is not.

`reciprocal_rank_fusion` is a pure function so the fusion maths is unit-testable without
a database.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import KBChunk


@dataclass
class RetrievedChunk:
    id: int
    source: str
    title: str
    content: str
    rrf_score: float
    # Best-effort dense cosine similarity (1 - distance); None if the chunk only surfaced
    # via the lexical retriever. The gate keys off the max of these.
    dense_similarity: float | None


def reciprocal_rank_fusion(
    ranked_lists: list[list[int]], *, k: int = 60
) -> dict[int, float]:
    """Fuse several ranked id lists into one id -> score map (higher is better).

    Each list is ordered best-first. An id's score is the sum of 1/(k + rank) across the
    lists it appears in (rank is 0-based), the standard RRF formulation.
    """
    scores: dict[int, float] = {}
    for ranked in ranked_lists:
        for rank, item_id in enumerate(ranked):
            scores[item_id] = scores.get(item_id, 0.0) + 1.0 / (k + rank)
    return scores


def _dense_candidates(
    session: Session, query_embedding: list[float], limit: int
) -> list[tuple[int, float]]:
    """Return [(chunk_id, cosine_similarity)] ordered by similarity, best first."""
    distance = KBChunk.embedding.cosine_distance(query_embedding).label("distance")
    rows = session.execute(
        select(KBChunk.id, distance).order_by(distance).limit(limit)
    ).all()
    return [(row.id, 1.0 - float(row.distance)) for row in rows]


def _lexical_candidates(session: Session, query: str, limit: int) -> list[int]:
    """Return chunk ids matching the query, ordered by ts_rank_cd, best first."""
    tsquery = func.plainto_tsquery("english", query)
    rows = session.execute(
        select(KBChunk.id, func.ts_rank_cd(KBChunk.content_tsv, tsquery).label("rank"))
        .where(KBChunk.content_tsv.op("@@")(tsquery))
        .order_by(func.ts_rank_cd(KBChunk.content_tsv, tsquery).desc())
        .limit(limit)
    ).all()
    return [row.id for row in rows]


def hybrid_search(
    session: Session,
    query: str,
    query_embedding: list[float],
    *,
    top_k: int,
    candidate_k: int,
    rrf_k: int = 60,
) -> list[RetrievedChunk]:
    """Run dense + lexical retrieval, fuse with RRF, and return the top_k chunks."""
    dense = _dense_candidates(session, query_embedding, candidate_k)
    lexical_ids = _lexical_candidates(session, query, candidate_k)

    dense_ids = [cid for cid, _ in dense]
    similarity_by_id = {cid: sim for cid, sim in dense}

    fused = reciprocal_rank_fusion([dense_ids, lexical_ids], k=rrf_k)
    if not fused:
        return []

    top_ids = sorted(fused, key=lambda cid: fused[cid], reverse=True)[:top_k]

    # One fetch for the surviving chunks' bodies, then reassemble in fused order.
    chunks = {
        c.id: c
        for c in session.execute(
            select(KBChunk).where(KBChunk.id.in_(top_ids))
        ).scalars()
    }
    results: list[RetrievedChunk] = []
    for cid in top_ids:
        chunk = chunks.get(cid)
        if chunk is None:
            continue
        results.append(
            RetrievedChunk(
                id=chunk.id,
                source=chunk.source,
                title=chunk.title,
                content=chunk.content,
                rrf_score=fused[cid],
                dense_similarity=similarity_by_id.get(cid),
            )
        )
    return results
