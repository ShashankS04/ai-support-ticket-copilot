"""Provider-agnostic LLM interfaces.

Every provider returns an LLMResponse carrying token usage and latency so callers
can persist a complete agent_traces row (PRD 5.10) without knowing the vendor.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any


@dataclass
class LLMMessage:
    role: str  # "user" | "assistant"
    content: str


@dataclass
class LLMResponse:
    text: str
    model: str
    input_tokens: int
    output_tokens: int
    latency_ms: int
    raw: Any = field(default=None, repr=False)

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens


class LLMClient(ABC):
    """Minimal chat-completion surface shared by all providers."""

    model: str

    @abstractmethod
    def complete(
        self,
        *,
        system: str,
        messages: list[LLMMessage],
        max_tokens: int = 1024,
        temperature: float = 0.0,
    ) -> LLMResponse:
        """Run a single completion and return text plus usage/latency metadata."""
        raise NotImplementedError
