"""Turn the LearnForge knowledge base into retrievable chunks (PRD 5.2, 10).

Pure functions with no DB/network dependency so the chunking strategy is unit-testable
in isolation.

Design (finalized Phase 2): structure-first, heading-section chunking. These docs are
authored one-topic-per-section, so ATX heading boundaries ARE the semantic boundaries.
Each section becomes one chunk, titled with its full `H1 › H2` breadcrumb; a section that
exceeds the character budget falls back to paragraph packing. There is deliberately NO
overlap between distinct sections (it only creates near-duplicate hits); a small overlap
applies only when an oversized section has to be hard-split, as a continuity backstop.

`load_kb_chunks()` indexes ONLY the policy/FAQ markdown docs. `resolved_tickets_sample.json`
is intentionally left out of the retrieval index — it is reserved as eval queries and
resolver few-shot examples, and indexing it would let an eval query retrieve itself and
inflate the retrieval metric. `chunk_resolved_tickets()` exists for that later use.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

_BREADCRUMB_SEP = " › "


@dataclass
class DocChunk:
    """One retrievable unit of knowledge, pre-embedding."""

    source: str  # filename it came from, e.g. "refund_policy.md"
    chunk_index: int  # position within that source (stable, 0-based)
    title: str  # `H1 › H2` breadcrumb (or synthetic title), for display and embedding
    content: str  # the chunk body

    def embedding_text(self) -> str:
        """Text actually fed to the embedder — the breadcrumb anchors the body to its topic."""
        return f"{self.title}\n\n{self.content}" if self.title else self.content


def _heading_level(line: str) -> int | None:
    """Return the ATX heading level (1-6) for a line, or None if it isn't a heading."""
    stripped = line.lstrip()
    if not stripped.startswith("#"):
        return None
    hashes = len(stripped) - len(stripped.lstrip("#"))
    # Require a space after the hashes so "#tag" style text isn't treated as a heading.
    if 1 <= hashes <= 6 and stripped[hashes : hashes + 1] == " ":
        return hashes
    return None


def _split_into_sections(text: str) -> list[tuple[str, str]]:
    """Split markdown into (breadcrumb, body) sections.

    A heading stack tracks the enclosing heading hierarchy so each section is titled with
    its full `H1 › H2 › …` path. Content before the first heading is kept under an empty
    breadcrumb.
    """
    sections: list[tuple[str, str]] = []
    stack: list[tuple[int, str]] = []  # (level, text) of enclosing headings
    body_lines: list[str] = []

    def breadcrumb() -> str:
        return _BREADCRUMB_SEP.join(text for _, text in stack)

    def flush() -> None:
        body = "\n".join(body_lines).strip()
        if body:
            sections.append((breadcrumb(), body))

    for line in text.splitlines():
        level = _heading_level(line)
        if level is not None:
            flush()
            body_lines = []
            # Pop siblings/deeper headings, then push this one to extend the breadcrumb.
            while stack and stack[-1][0] >= level:
                stack.pop()
            stack.append((level, line.lstrip().lstrip("#").strip()))
        else:
            body_lines.append(line)
    flush()
    return sections


def _pack_paragraphs(body: str, max_chars: int, overlap_chars: int) -> list[str]:
    """Pack paragraphs into chunks under max_chars, with a small trailing overlap.

    Overlap carries a tail of the previous chunk into the next so a fact split across a
    forced boundary stays retrievable from either side. A single paragraph longer than the
    budget is hard-split on character count.
    """
    paragraphs = [p.strip() for p in body.split("\n\n") if p.strip()]
    chunks: list[str] = []
    current = ""

    for para in paragraphs:
        if len(para) > max_chars:
            if current:
                chunks.append(current)
                current = ""
            for i in range(0, len(para), max_chars):
                chunks.append(para[i : i + max_chars])
            continue

        candidate = f"{current}\n\n{para}".strip() if current else para
        if len(candidate) <= max_chars:
            current = candidate
        else:
            chunks.append(current)
            tail = current[-overlap_chars:] if overlap_chars else ""
            current = f"{tail}\n\n{para}".strip() if tail else para

    if current:
        chunks.append(current)
    return chunks


def chunk_markdown(
    text: str,
    source: str,
    *,
    max_chars: int = 1200,
    overlap_chars: int = 150,
) -> list[DocChunk]:
    """Chunk one markdown document into breadcrumb-titled, size-bounded DocChunks."""
    chunks: list[DocChunk] = []
    index = 0
    for breadcrumb, body in _split_into_sections(text):
        title = breadcrumb or source
        for piece in _pack_paragraphs(body, max_chars, overlap_chars):
            chunks.append(
                DocChunk(source=source, chunk_index=index, title=title, content=piece)
            )
            index += 1
    return chunks


def chunk_resolved_tickets(raw_json: str, source: str) -> list[DocChunk]:
    """One chunk per resolved ticket (question + resolution).

    NOT part of the retrieval index in Phase 2 — reserved for eval queries / resolver
    few-shot examples. Kept here so those phases can reuse the same chunk shape.
    """
    tickets = json.loads(raw_json)
    chunks: list[DocChunk] = []
    for index, ticket in enumerate(tickets):
        tid = ticket.get("ticket_id", f"ticket-{index}")
        category = ticket.get("category", "")
        message = ticket.get("customer_message", "").strip()
        resolution = ticket.get("resolution", "").strip()
        content = f"Customer question: {message}\n\nHow it was resolved: {resolution}"
        chunks.append(
            DocChunk(
                source=source,
                chunk_index=index,
                title=f"Resolved ticket {tid} ({category})",
                content=content,
            )
        )
    return chunks


def load_kb_chunks(docs_path: str | Path) -> list[DocChunk]:
    """Read every policy/FAQ markdown doc in the KB directory and chunk it.

    Only `.md` files are indexed (see module docstring for why the resolved-tickets JSON
    is excluded). Files are processed in sorted order for stable chunk indices.
    """
    path = Path(docs_path)
    chunks: list[DocChunk] = []
    for file in sorted(path.iterdir()):
        if file.suffix.lower() == ".md":
            chunks.extend(chunk_markdown(file.read_text(encoding="utf-8"), file.name))
    return chunks
