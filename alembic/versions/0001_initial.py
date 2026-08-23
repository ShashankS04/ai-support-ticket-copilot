"""initial schema: tickets, messages, agent_traces, eval_runs, taxonomy

Revision ID: 0001_initial
Revises:
Create Date: 2026-08-23
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001_initial"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


ticket_status = sa.Enum(
    "open", "pending_agent_review", "resolved", "reopened", name="ticket_status"
)
sender_type = sa.Enum(
    "customer", "ai_draft", "ai_sent", "human_edited", name="sender_type"
)
taxonomy_kind = sa.Enum("category", "urgency", name="taxonomy_kind")


def upgrade() -> None:
    # pgvector extension for the RAG knowledge base (used from Phase 2).
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    op.create_table(
        "tickets",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("customer_email", sa.String(320), nullable=False),
        sa.Column("reply_to_alias", sa.String(320), nullable=False),
        sa.Column("status", ticket_status, nullable=False, server_default="open"),
        sa.Column("priority", sa.String(32), nullable=True),
        sa.Column("category", sa.String(64), nullable=True),
        sa.Column("subject", sa.String(512), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
    )
    op.create_index("ix_tickets_customer_email", "tickets", ["customer_email"])
    op.create_index("ix_tickets_reply_to_alias", "tickets", ["reply_to_alias"], unique=True)
    op.create_index("ix_tickets_status", "tickets", ["status"])

    op.create_table(
        "messages",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "ticket_id",
            sa.Integer(),
            sa.ForeignKey("tickets.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("sender_type", sender_type, nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("email_meta", postgresql.JSONB(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
    )
    op.create_index("ix_messages_ticket_id", "messages", ["ticket_id"])
    op.create_index("ix_messages_created_at", "messages", ["created_at"])

    op.create_table(
        "agent_traces",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "ticket_id",
            sa.Integer(),
            sa.ForeignKey("tickets.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "message_id",
            sa.Integer(),
            sa.ForeignKey("messages.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("agent_name", sa.String(64), nullable=False),
        sa.Column("input", postgresql.JSONB(), nullable=True),
        sa.Column("output", postgresql.JSONB(), nullable=True),
        sa.Column("confidence_score", sa.Float(), nullable=True),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        sa.Column("token_count", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
    )
    op.create_index("ix_agent_traces_ticket_id", "agent_traces", ["ticket_id"])
    op.create_index("ix_agent_traces_agent_name", "agent_traces", ["agent_name"])
    op.create_index("ix_agent_traces_created_at", "agent_traces", ["created_at"])

    op.create_table(
        "eval_runs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("run_timestamp", sa.DateTime(timezone=True), server_default=sa.text("now()")),
        sa.Column("test_case_id", sa.String(128), nullable=False),
        sa.Column("expected_output", postgresql.JSONB(), nullable=True),
        sa.Column("actual_output", postgresql.JSONB(), nullable=True),
        sa.Column("score", sa.Float(), nullable=True),
        sa.Column("taxonomy_version", sa.Integer(), nullable=True),
        sa.Column("pipeline_variant", sa.String(64), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
    )
    op.create_index("ix_eval_runs_run_timestamp", "eval_runs", ["run_timestamp"])
    op.create_index("ix_eval_runs_test_case_id", "eval_runs", ["test_case_id"])
    op.create_index("ix_eval_runs_taxonomy_version", "eval_runs", ["taxonomy_version"])
    op.create_index("ix_eval_runs_pipeline_variant", "eval_runs", ["pipeline_variant"])

    op.create_table(
        "taxonomy",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("kind", taxonomy_kind, nullable=False),
        sa.Column("category_id", sa.String(64), nullable=True),
        sa.Column("label", sa.String(128), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("urgency_id", sa.String(64), nullable=True),
        sa.Column("sla_hours", sa.Integer(), nullable=True),
        sa.Column("escalation_required", sa.Boolean(), server_default=sa.text("false")),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
    )
    op.create_index("ix_taxonomy_version", "taxonomy", ["version"])
    op.create_index("ix_taxonomy_is_active", "taxonomy", ["is_active"])


def downgrade() -> None:
    op.drop_table("taxonomy")
    op.drop_table("eval_runs")
    op.drop_table("agent_traces")
    op.drop_table("messages")
    op.drop_table("tickets")
    taxonomy_kind.drop(op.get_bind(), checkfirst=True)
    sender_type.drop(op.get_bind(), checkfirst=True)
    ticket_status.drop(op.get_bind(), checkfirst=True)
