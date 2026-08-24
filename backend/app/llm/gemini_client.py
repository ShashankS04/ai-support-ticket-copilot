"""Google Gemini implementation of LLMClient (via the google-genai SDK)."""

from __future__ import annotations

import time

from google import genai
from google.genai import types

from app.llm.base import LLMClient, LLMMessage, LLMResponse


class GeminiClient(LLMClient):
    def __init__(self, api_key: str, model: str) -> None:
        if not api_key:
            raise ValueError("GOOGLE_API_KEY is not set")
        self._client = genai.Client(api_key=api_key)
        self.model = model

    def complete(
        self,
        *,
        system: str,
        messages: list[LLMMessage],
        max_tokens: int = 1024,
        temperature: float = 0.0,
    ) -> LLMResponse:
        # Gemini uses "user"/"model" roles; map our "assistant" onto "model".
        contents = [
            types.Content(
                role="model" if m.role == "assistant" else "user",
                parts=[types.Part(text=m.content)],
            )
            for m in messages
        ]

        started = time.perf_counter()
        resp = self._client.models.generate_content(
            model=self.model,
            contents=contents,
            config=types.GenerateContentConfig(
                system_instruction=system or None,
                temperature=temperature,
                max_output_tokens=max_tokens,
            ),
        )
        latency_ms = int((time.perf_counter() - started) * 1000)

        usage = resp.usage_metadata
        return LLMResponse(
            text=resp.text or "",
            model=self.model,
            input_tokens=getattr(usage, "prompt_token_count", 0) or 0,
            output_tokens=getattr(usage, "candidates_token_count", 0) or 0,
            latency_ms=latency_ms,
            raw=resp,
        )
