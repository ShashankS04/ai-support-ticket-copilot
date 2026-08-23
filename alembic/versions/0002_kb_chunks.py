"""kb_chunks: RAG knowledge-base vector store (Phase 2)

Adds the hybrid-retrieval table. Dense search uses the pgvector `embedding` column
(cosine, HNSW-indexed); lexical search uses `content_tsv`, a STORED generated tsvector
kept in sync by Postgres and GIN-indexed. The vector extension itself is enabled by
0001_initial.

Revision ID: 0002_kb_chunks
Revises: 0001_initial
Create Date: 2026-08-23
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

revision: str = "0002_kb_chunks"
down_revision: Union[str, None] = "0001_initial"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Must match app.db.models.EMBEDDING_DIM and Settings.embedding_dim.
EMBEDDING_DIM = 768


def upgrade() -> None:
    op.create_table(
        "kb_chunks",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("source", sa.String(255), nullable=False),
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(512), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column(
            "content_tsv",
            postgresql.TSVECTOR(),
            sa.Computed("to_tsvector('english', content)", persisted=True),
        ),
        sa.Column("embedding", Vector(EMBEDDING_DIM), nullable=False),
        sa.Column("token_count", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
    )
    op.create_index("ix_kb_chunks_source", "kb_chunks", ["source"])
    # GIN index for the lexical (ts_rank_cd) half of hybrid retrieval.
    op.create_index(
        "ix_kb_chunks_content_tsv",
        "kb_chunks",
        ["content_tsv"],
        postgresql_using="gin",
    )
    # HNSW index for the dense (cosine) half. Safe to build on an empty table.
    op.execute(
        "CREATE INDEX ix_kb_chunks_embedding_hnsw "
        "ON kb_chunks USING hnsw (embedding vector_cosine_ops)"
    )


def downgrade() -> None:
    op.drop_index("ix_kb_chunks_embedding_hnsw", table_name="kb_chunks")
    op.drop_index("ix_kb_chunks_content_tsv", table_name="kb_chunks")
    op.drop_index("ix_kb_chunks_source", table_name="kb_chunks")
    op.drop_table("kb_chunks")
