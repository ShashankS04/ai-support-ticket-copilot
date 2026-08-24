"""Central application configuration, loaded from environment / .env.

All runtime knobs live here so the rest of the codebase never reads os.environ
directly. Values are validated by pydantic-settings at import time.
"""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # App
    app_env: str = "local"
    log_level: str = "INFO"
    log_json: bool = False

    # Database
    database_url: str = "postgresql+psycopg://copilot:copilot@localhost:5432/copilot"

    # Redis
    redis_url: str = "redis://localhost:6379/0"

    # LLM provider (swappable behind app/llm)
    llm_provider: str = "anthropic"
    llm_model: str = "claude-sonnet-5"
    anthropic_api_key: str | None = None
    openai_api_key: str | None = None
    google_api_key: str | None = None

    # Embeddings / RAG (Phase 2). gemini-embedding-2 supports Matryoshka output dims;
    # we request embedding_dim, which MUST match the vector column width in the kb_chunks
    # migration (768). Cosine distance is magnitude-invariant, so truncated dims are fine.
    embedding_model: str = "models/gemini-embedding-2"
    embedding_dim: int = 768
    kb_docs_path: str = "Rag Docs"
    # How many chunks each retriever pulls before fusion, and how many survive fusion.
    rag_candidate_k: int = 20
    rag_top_k: int = 4
    rag_rrf_k: int = 60  # RRF damping constant (standard default)
    # Relevance gate thresholds on the best chunk's dense cosine similarity (0-1).
    # Hand-picked for v1; tuned against the eval set in Phase 6 (PRD 5.8, risks).
    rag_confident_threshold: float = 0.60
    rag_min_similarity: float = 0.45

    # Resolver / supervisor (Phase 3). Auto-send requires the resolver's self-reported
    # confidence to clear this (on top of a confident RAG gate and a non-escalating
    # urgency). Hand-picked for v1; tuned against the eval set in Phase 6.
    resolver_confidence_threshold: float = 0.70

    # Taxonomy
    taxonomy_config_path: str = Field(default="config/taxonomy/learnforge.yaml")

    # Email / ticketing
    # Domain used to mint per-ticket reply-to aliases (ticket+<id>@<domain>).
    support_domain: str = "support.learnforge.example"
    # Outbound sender (Phase 4). Provider swappable behind app/email; "log" records the
    # message + a generated Message-ID locally (no real deliverability needed). Set to
    # "mailgun" for real delivery (works with a free Mailgun sandbox domain — no domain
    # purchase needed; set support_domain to the sandbox domain so reply-to threading works).
    email_provider: str = "log"
    email_from: str = "LearnForge Support <support@learnforge.example>"

    # Mailgun (real inbound/outbound testing). base_url is US by default; use
    # "https://api.eu.mailgun.net" for an EU account.
    mailgun_api_key: str | None = None
    mailgun_domain: str | None = None
    mailgun_base_url: str = "https://api.mailgun.net"

    # SMTP outbound (e.g. Gmail) — use with EMAIL_PROVIDER=smtp. smtp_password is a Gmail
    # App Password (needs 2FA). outbound_reply_to overrides the reply-to so customer replies
    # route back to your labeled support inbox (the Gmail loop).
    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 587
    smtp_user: str | None = None
    smtp_password: str | None = None
    outbound_reply_to: str | None = None

    # Queue (Phase 4). RQ job queue on Redis; the worker consumes this queue name.
    queue_name: str = "copilot"

    # LangGraph checkpointer (Phase 4). "postgres" is required once the worker runs the
    # graph in a separate process; "memory" (MemorySaver) is a single-process fallback.
    checkpointer: str = "postgres"

    # Inbound webhook rate limit (Phase 4, PRD 5.8): max requests per sender per window.
    rate_limit_max_requests: int = 60
    rate_limit_window_seconds: int = 60


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance (single source of truth per process)."""
    return Settings()
