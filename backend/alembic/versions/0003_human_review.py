"""human review: human_handling status + human_edits eval-signal table (Phase 5)

Adds the full-escalation ticket state (`human_handling`, where the AI stops drafting until
a reviewer releases it) and the `human_edits` table that logs every approve / edit-and-send
action on an AI draft (AI original vs. sent text + similarity) — the human-edit eval signal
the Phase 6 harness reads (PRD 5.6 / 5.9).

Revision ID: 0003_human_review
Revises: 0002_kb_chunks
Create Date: 2026-08-23
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0003_human_review"
down_revision: Union[str, None] = "0002_kb_chunks"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # New ticket lifecycle state. PG 12+ allows ADD VALUE inside a transaction as long as
    # the value isn't used in the same transaction (it isn't here).
    op.execute("ALTER TYPE ticket_status ADD VALUE IF NOT EXISTS 'human_handling'")

    op.create_table(
        "human_edits",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "ticket_id",
            sa.Integer(),
            sa.ForeignKey("tickets.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "draft_message_id",
            sa.Integer(),
            sa.ForeignKey("messages.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "sent_message_id",
            sa.Integer(),
            sa.ForeignKey("messages.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("action", sa.String(32), nullable=False),
        sa.Column("ai_draft", sa.Text(), nullable=False),
        sa.Column("final_text", sa.Text(), nullable=False),
        sa.Column("edited", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("similarity", sa.Float(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
    )
    op.create_index("ix_human_edits_ticket_id", "human_edits", ["ticket_id"])
    op.create_index("ix_human_edits_action", "human_edits", ["action"])
    op.create_index("ix_human_edits_edited", "human_edits", ["edited"])
    op.create_index("ix_human_edits_created_at", "human_edits", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_human_edits_created_at", table_name="human_edits")
    op.drop_index("ix_human_edits_edited", table_name="human_edits")
    op.drop_index("ix_human_edits_action", table_name="human_edits")
    op.drop_index("ix_human_edits_ticket_id", table_name="human_edits")
    op.drop_table("human_edits")
    # Note: Postgres cannot DROP a single enum value; 'human_handling' is left in place on
    # downgrade (harmless — no rows reference it once human_edits is gone).
