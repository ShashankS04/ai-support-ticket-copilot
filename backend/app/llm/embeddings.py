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

import math
from functools import lru_cache

from langchain_core.embeddings import Embeddings

from app.config import get_settings


class _DimEnforcingEmbeddings(Embeddings):
    """Force vectors to the configured Matryoshka dim, independent of provider/lib drift.

    Some langchain-google-genai versions (e.g. 2.1.x) ignore the ``output_dimensionality``
    constructor arg and return the model's native width (3072 for gemini-embedding), which the
    ``vector(768)`` column rejects. Gemini embeddings are Matryoshka, so the leading ``dim``
    values are themselves a valid reduced embedding: we truncate to ``dim`` and L2-normalize
    (Google's recommended reduction). Cosine similarity is magnitude-invariant, so this is
    consistent with the pgvector cosine relevance gate and its calibrated thresholds. When the
    library already returns ``dim`` values, the truncation is a no-op.
    """

    def __init__(self, inner: Embeddings, dim: int) -> None:
        self._inner = inner
        self._dim = dim

    def _fix(self, vec: list[float]) -> list[float]:
        vec = vec[: self._dim]
        norm = math.sqrt(sum(x * x for x in vec)) or 1.0
        return [x / norm for x in vec]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._fix(v) for v in self._inner.embed_documents(texts)]

    def embed_query(self, text: str) -> list[float]:
        return self._fix(self._inner.embed_query(text))


@lru_cache
def get_embeddings(task_type: str = "RETRIEVAL_DOCUMENT") -> Embeddings:
    settings = get_settings()
    provider = settings.llm_provider.lower()

    if provider in ("google", "gemini"):
        from langchain_google_genai import GoogleGenerativeAIEmbeddings

        inner = GoogleGenerativeAIEmbeddings(
            model=settings.embedding_model,
            google_api_key=settings.google_api_key,
            task_type=task_type,
            # gemini-embedding is Matryoshka: request the configured dim so it matches the
            # pgvector column width. Some lib versions ignore this, so _DimEnforcingEmbeddings
            # guarantees the width regardless.
            output_dimensionality=settings.embedding_dim,
        )
        return _DimEnforcingEmbeddings(inner, settings.embedding_dim)

    if provider == "anthropic":
        raise ValueError(
            "Anthropic exposes no first-party embeddings API. Set LLM_PROVIDER=google "
            "for RAG, or point EMBEDDING_MODEL at a dedicated embeddings provider."
        )

    raise ValueError(f"Unsupported LLM_PROVIDER for embeddings: {settings.llm_provider!r}")
