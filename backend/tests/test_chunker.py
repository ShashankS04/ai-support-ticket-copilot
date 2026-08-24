"""Phase 2 chunker tests — pure, no DB or network required."""

from __future__ import annotations

import json

from app.rag.chunker import (
    chunk_markdown,
    chunk_resolved_tickets,
    load_kb_chunks,
)

SAMPLE_MD = """# Refund Policy

Intro paragraph about refunds.

## Duplicate charges

Duplicate charges are refunded in full within 4 business days.

## Disputes

Disputes over $200 require human approval.
"""


def test_sections_become_breadcrumb_titled_chunks() -> None:
    chunks = chunk_markdown(SAMPLE_MD, "refund_policy.md")
    titles = [c.title for c in chunks]
    assert "Refund Policy" in titles
    assert "Refund Policy › Duplicate charges" in titles
    assert "Refund Policy › Disputes" in titles


def test_chunk_indices_are_sequential_and_source_tagged() -> None:
    chunks = chunk_markdown(SAMPLE_MD, "refund_policy.md")
    assert [c.chunk_index for c in chunks] == list(range(len(chunks)))
    assert all(c.source == "refund_policy.md" for c in chunks)


def test_no_empty_chunks() -> None:
    chunks = chunk_markdown(SAMPLE_MD, "refund_policy.md")
    assert chunks and all(c.content.strip() for c in chunks)


def test_embedding_text_prepends_breadcrumb() -> None:
    chunk = chunk_markdown(SAMPLE_MD, "refund_policy.md")[1]
    assert chunk.embedding_text().startswith(chunk.title)
    assert chunk.content in chunk.embedding_text()


def test_oversized_section_is_split_with_overlap() -> None:
    body = "\n\n".join(f"Paragraph number {i} with some filler text." for i in range(40))
    text = f"# Big\n\n{body}"
    chunks = chunk_markdown(text, "big.md", max_chars=200, overlap_chars=40)
    assert len(chunks) > 1
    assert all(len(c.content) <= 200 + 40 for c in chunks)


def test_hashtag_without_space_is_not_a_heading() -> None:
    text = "# Real Heading\n\nSome body.\n\n#notaheading still body text here.\n"
    chunks = chunk_markdown(text, "x.md")
    assert len(chunks) == 1
    assert "#notaheading" in chunks[0].content


def test_resolved_tickets_one_chunk_each() -> None:
    raw = json.dumps(
        [
            {
                "ticket_id": "LF-1",
                "category": "payment_issue",
                "customer_message": "I was charged twice.",
                "resolution": "Refunded the duplicate.",
            },
            {
                "ticket_id": "LF-2",
                "category": "website_issue",
                "customer_message": "Video won't load.",
                "resolution": "Cleared cache; resolved.",
            },
        ]
    )
    chunks = chunk_resolved_tickets(raw, "resolved_tickets_sample.json")
    assert len(chunks) == 2
    assert "LF-1" in chunks[0].title
    assert "charged twice" in chunks[0].content
    assert "Refunded" in chunks[0].content


def test_load_kb_chunks_indexes_only_markdown(tmp_path) -> None:
    (tmp_path / "refund_policy.md").write_text(SAMPLE_MD, encoding="utf-8")
    (tmp_path / "resolved_tickets_sample.json").write_text("[]", encoding="utf-8")
    (tmp_path / "notes.txt").write_text("ignore me", encoding="utf-8")

    chunks = load_kb_chunks(tmp_path)
    # The JSON and the .txt must NOT be in the retrieval index (leakage guard).
    assert {c.source for c in chunks} == {"refund_policy.md"}
