"""Core ORM models — the tables defined in PRD Section 5.7.

Tables: tickets, messages, agent_traces, eval_runs, taxonomy.
Vector-store columns for the RAG knowledge base are added in Phase 2.
"""

from __future__ import annotations

import enum
from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class TicketStatus(str, enum.Enum):
    """Ticket lifecycle (PRD 5.4). A customer reply to a resolved ticket reopens it."""

    open = "open"
    pending_agent_review = "pending_agent_review"
    resolved = "resolved"
    reopened = "reopened"


class SenderType(str, enum.Enum):
    """Who produced a message (PRD 5.7)."""

    customer = "customer"
    ai_draft = "ai_draft"
    ai_sent = "ai_sent"
    human_edited = "human_edited"


class TaxonomyKind(str, enum.Enum):
    """Discriminator so category and urgency rows share one versioned table."""

    category = "category"
    urgency = "urgency"


class Ticket(Base):
    __tablename__ = "tickets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    customer_email: Mapped[str] = mapped_column(String(320), index=True)
    # Unique per-ticket reply-to alias used for email thread matching (PRD 5.5).
    reply_to_alias: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    status: Mapped[TicketStatus] = mapped_column(
        Enum(TicketStatus, name="ticket_status"),
        default=TicketStatus.open,
        index=True,
    )
    priority: Mapped[str | None] = mapped_column(String(32), nullable=True)
    category: Mapped[str | None] = mapped_column(String(64), nullable=True)
    subject: Mapped[str | None] = mapped_column(String(512), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    messages: Mapped[list["Message"]] = relationship(
        back_populates="ticket", cascade="all, delete-orphan", order_by="Message.created_at"
    )
    traces: Mapped[list["AgentTrace"]] = relationship(
        back_populates="ticket", cascade="all, delete-orphan"
    )


class Message(Base):
    __tablename__ = "messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ticket_id: Mapped[int] = mapped_column(
        ForeignKey("tickets.id", ondelete="CASCADE"), index=True
    )
    sender_type: Mapped[SenderType] = mapped_column(Enum(SenderType, name="sender_type"))
    body: Mapped[str] = mapped_column(Text)
    # Raw email metadata (message-id, in-reply-to, references) for thread matching.
    email_meta: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )

    ticket: Mapped["Ticket"] = relationship(back_populates="messages")


class AgentTrace(Base):
    """One row per agent hop — the observability backbone (PRD 5.10)."""

    __tablename__ = "agent_traces"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ticket_id: Mapped[int] = mapped_column(
        ForeignKey("tickets.id", ondelete="CASCADE"), index=True
    )
    message_id: Mapped[int | None] = mapped_column(
        ForeignKey("messages.id", ondelete="SET NULL"), nullable=True
    )
    agent_name: Mapped[str] = mapped_column(String(64), index=True)
    input: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    output: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    confidence_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    token_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )

    ticket: Mapped["Ticket"] = relationship(back_populates="traces")


class EvalRun(Base):
    """Eval harness results, tagged with the taxonomy version scored against (PRD 5.9)."""

    __tablename__ = "eval_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
    test_case_id: Mapped[str] = mapped_column(String(128), index=True)
    expected_output: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    actual_output: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    score: Mapped[float | None] = mapped_column(Float, nullable=True)
    taxonomy_version: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    # e.g. "baseline_single_prompt" vs "multi_agent" for the before/after comparison.
    pipeline_variant: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)


class TaxonomyEntry(Base):
    """Versioned, admin-editable taxonomy (PRD 5.3 / 5.7).

    Categories and urgency levels share this table via the `kind` discriminator;
    unused columns are null for the other kind.
    """

    __tablename__ = "taxonomy"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    version: Mapped[int] = mapped_column(Integer, index=True)
    kind: Mapped[TaxonomyKind] = mapped_column(Enum(TaxonomyKind, name="taxonomy_kind"))

    # Category fields
    category_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    label: Mapped[str | None] = mapped_column(String(128), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Urgency fields
    urgency_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    sla_hours: Mapped[int | None] = mapped_column(Integer, nullable=True)
    escalation_required: Mapped[bool] = mapped_column(Boolean, default=False)

    is_active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
