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

    # Taxonomy
    taxonomy_config_path: str = Field(default="config/taxonomy/learnforge.yaml")

    # Email / ticketing
    # Domain used to mint per-ticket reply-to aliases (ticket+<id>@<domain>).
    support_domain: str = "support.learnforge.example"


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance (single source of truth per process)."""
    return Settings()
