"""LangChain embeddings factory — the embedder the RAG agent talks to.

The provider-swappable counterpart to app/llm/chat.py::get_chat_model(): callers
depend only on get_embeddings(), and LLM_PROVIDER picks the backend so the RAG
pipeline stays vendor-neutral. Google today (its embeddings API is what GOOGLE_API_KEY
already unlocks); Anthropic ships no first-party embeddings endpoint, so that path
raises with a clear message rather than silently misbehaving.

`task_type` is a Google embeddings feature: documents are embedded as
RETRIEVAL_DOCUMENT and queries as RETRIEVAL_QUERY, which measurably improves
asymmetric retrieval quality. It is passed through where the provider supports it.
"""

from __future__ import annotations

from functools import lru_cache

from langchain_core.embeddings import Embeddings

from app.config import get_settings


@lru_cache
def get_embeddings(task_type: str = "RETRIEVAL_DOCUMENT") -> Embeddings:
    settings = get_settings()
    provider = settings.llm_provider.lower()

    if provider in ("google", "gemini"):
        from langchain_google_genai import GoogleGenerativeAIEmbeddings

        return GoogleGenerativeAIEmbeddings(
            model=settings.embedding_model,
            google_api_key=settings.google_api_key,
            task_type=task_type,
            # gemini-embedding-001 is Matryoshka: request the configured dim so it matches
            # the pgvector column width.
            output_dimensionality=settings.embedding_dim,
        )

    if provider == "anthropic":
        raise ValueError(
            "Anthropic exposes no first-party embeddings API. Set LLM_PROVIDER=google "
            "for RAG, or point EMBEDDING_MODEL at a dedicated embeddings provider."
        )

    raise ValueError(f"Unsupported LLM_PROVIDER for embeddings: {settings.llm_provider!r}")
