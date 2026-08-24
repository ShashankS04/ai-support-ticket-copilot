"""Construct the configured LLMClient from settings.

Add new providers here; callers use get_llm_client() and stay vendor-agnostic.
"""

from __future__ import annotations

from functools import lru_cache

from app.config import get_settings
from app.llm.base import LLMClient


@lru_cache
def get_llm_client() -> LLMClient:
    settings = get_settings()
    provider = settings.llm_provider.lower()

    if provider == "anthropic":
        from app.llm.anthropic_client import AnthropicClient

        return AnthropicClient(api_key=settings.anthropic_api_key or "", model=settings.llm_model)

    if provider in ("google", "gemini"):
        from app.llm.gemini_client import GeminiClient

        return GeminiClient(api_key=settings.google_api_key or "", model=settings.llm_model)

    if provider == "openai":
        # Stub: implement app/llm/openai_client.py to enable model-choice benchmarking.
        raise NotImplementedError("OpenAI provider not yet implemented (see app/llm/factory.py)")

    raise ValueError(f"Unknown LLM_PROVIDER: {settings.llm_provider!r}")
