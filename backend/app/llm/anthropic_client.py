"""Anthropic (Claude) implementation of LLMClient."""

from __future__ import annotations

import time

from anthropic import Anthropic

from app.llm.base import LLMClient, LLMMessage, LLMResponse


class AnthropicClient(LLMClient):
    def __init__(self, api_key: str, model: str) -> None:
        if not api_key:
            raise ValueError("ANTHROPIC_API_KEY is not set")
        self._client = Anthropic(api_key=api_key)
        self.model = model

    def complete(
        self,
        *,
        system: str,
        messages: list[LLMMessage],
        max_tokens: int = 1024,
        temperature: float = 0.0,
    ) -> LLMResponse:
        payload = [{"role": m.role, "content": m.content} for m in messages]

        started = time.perf_counter()
        resp = self._client.messages.create(
            model=self.model,
            system=system,
            messages=payload,
            max_tokens=max_tokens,
            temperature=temperature,
        )
        latency_ms = int((time.perf_counter() - started) * 1000)

        # Concatenate any text blocks in the response content.
        text = "".join(
            block.text for block in resp.content if getattr(block, "type", None) == "text"
        )

        return LLMResponse(
            text=text,
            model=self.model,
            input_tokens=resp.usage.input_tokens,
            output_tokens=resp.usage.output_tokens,
            latency_ms=latency_ms,
            raw=resp,
        )
