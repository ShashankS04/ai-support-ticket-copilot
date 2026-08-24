"""Ingest the LearnForge knowledge base into kb_chunks (Phase 2).

Usage:
    kb-ingest [path] [--force]     # chunk + embed the KB dir (default: KB_DOCS_PATH)
    kb-ingest --stats              # print how many chunks are indexed, by source

Mirrors the `ticket-taxonomy` CLI pattern. Ingestion is idempotent: it skips when
kb_chunks is already populated unless `--force` is passed, so container restarts don't
re-embed. `--force` truncates and re-ingests. `content_tsv` is a generated column, so we
only write `content` and Postgres derives the tsvector.
"""

from __future__ import annotations

import sys
from pathlib import Path

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.base import SessionLocal
from app.db.models import KBChunk
from app.llm.embeddings import get_embeddings
from app.logging import configure_logging, get_logger
from app.rag.chunker import load_kb_chunks

log = get_logger(__name__)

_EMBED_BATCH = 50  # chunks per embed_documents call


def _count_chunks(session: Session) -> int:
    return session.execute(select(func.count()).select_from(KBChunk)).scalar_one()


def ingest_kb(docs_path: str | Path, session: Session, *, force: bool = False) -> int:
    """Chunk, embed, and store the KB. Returns the number of chunks written (0 if skipped).

    Embeds with the RETRIEVAL_DOCUMENT task type to match the RETRIEVAL_QUERY side used at
    search time.
    """
    if not force and _count_chunks(session) > 0:
        log.info("kb.ingest_skipped", reason="already populated (use --force to reindex)")
        return 0

    chunks = load_kb_chunks(docs_path)
    if not chunks:
        log.warning("kb.ingest_empty", path=str(docs_path))
        return 0

    embedder = get_embeddings("RETRIEVAL_DOCUMENT")
    texts = [c.embedding_text() for c in chunks]
    vectors: list[list[float]] = []
    for i in range(0, len(texts), _EMBED_BATCH):
        vectors.extend(embedder.embed_documents(texts[i : i + _EMBED_BATCH]))

    # Replace the whole index in one transaction so a failed reindex can't half-populate.
    session.execute(delete(KBChunk))
    session.add_all(
        KBChunk(
            source=chunk.source,
            chunk_index=chunk.chunk_index,
            title=chunk.title,
            content=chunk.content,
            embedding=vector,
            token_count=len(chunk.content.split()),
        )
        for chunk, vector in zip(chunks, vectors, strict=True)
    )
    session.commit()
    return len(chunks)


def main() -> None:
    configure_logging()
    settings = get_settings()
    args = sys.argv[1:]

    if "--stats" in args:
        with SessionLocal() as session:
            rows = session.execute(
                select(KBChunk.source, func.count())
                .group_by(KBChunk.source)
                .order_by(KBChunk.source)
            ).all()
        total = sum(count for _, count in rows)
        log.info("kb.stats", total=total, by_source={src: count for src, count in rows})
        return

    force = "--force" in args
    positional = [a for a in args if not a.startswith("--")]
    path = positional[0] if positional else settings.kb_docs_path

    with SessionLocal() as session:
        count = ingest_kb(path, session, force=force)
    log.info("kb.ingested", path=str(path), chunks=count, forced=force)


if __name__ == "__main__":
    main()
