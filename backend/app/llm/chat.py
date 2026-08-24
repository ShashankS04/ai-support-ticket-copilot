"""LangChain chat-model factory — the model agents talk to.

Agents depend only on get_chat_model(); the provider is chosen by LLM_PROVIDER so
the pipeline stays vendor-neutral (Gemini today, Claude/OpenAI swappable). This is
the LangChain-native counterpart to app/llm.factory.get_llm_client() (raw SDK path
kept for the naive single-prompt eval baseline).
"""

from __future__ import annotations

from functools import lru_cache

from langchain_core.language_models.chat_models import BaseChatModel

from app.config import get_settings


@lru_cache
def get_chat_model(temperature: float = 0.0) -> BaseChatModel:
    settings = get_settings()
    provider = settings.llm_provider.lower()

    if provider in ("google", "gemini"):
        from langchain_google_genai import ChatGoogleGenerativeAI

        return ChatGoogleGenerativeAI(
            model=settings.llm_model,
            google_api_key=settings.google_api_key,
            temperature=temperature,
        )

    if provider == "anthropic":
        from langchain_anthropic import ChatAnthropic

        return ChatAnthropic(
            model=settings.llm_model,
            api_key=settings.anthropic_api_key,
            temperature=temperature,
        )

    raise ValueError(f"Unsupported LLM_PROVIDER for chat model: {settings.llm_provider!r}")
