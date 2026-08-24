"""Swappable LLM provider abstraction.

The rest of the app depends only on LLMClient / LLMResponse, never on a vendor
SDK directly, so providers can be swapped for the eval model-benchmarking story
(PRD 6, 5.9). Use get_llm_client() to obtain the configured provider.
"""

from app.llm.base import LLMClient, LLMMessage, LLMResponse
from app.llm.factory import get_llm_client

__all__ = ["LLMClient", "LLMMessage", "LLMResponse", "get_llm_client"]
