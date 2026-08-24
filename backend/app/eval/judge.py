"""LLM-as-judge wiring for DeepEval and RAGAS.

Both frameworks default to an OpenAI judge; here they run on OUR model abstraction instead
(no vendor lock, no extra key). The judge provider/model come from EVAL_JUDGE_PROVIDER /
EVAL_JUDGE_MODEL and default to the pipeline's own model — so the harness works out of the
box, and swapping to a stronger, different judge (to remove self-preference bias) is a
one-line env change. deepeval/ragas are imported lazily so the default test run needs neither.
"""

from __future__ import annotations

import json
from functools import lru_cache

from langchain_core.language_models.chat_models import BaseChatModel

from app.config import get_settings


def _extract_json(text: str) -> dict:
    """Pull the first JSON object out of a model reply (tolerates ```json fences/prose)."""
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`")
        cleaned = cleaned[cleaned.find("{") :]
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start == -1 or end == -1:
        raise ValueError(f"No JSON object found in judge reply: {text[:200]!r}")
    return json.loads(cleaned[start : end + 1])


@lru_cache
def judge_model_name() -> str:
    s = get_settings()
    return s.eval_judge_model or s.llm_model


@lru_cache
def build_judge_chat_model() -> BaseChatModel:
    """A LangChain chat model for the judge, honoring the EVAL_JUDGE_* overrides."""
    s = get_settings()
    provider = (s.eval_judge_provider or s.llm_provider).lower()
    model = s.eval_judge_model or s.llm_model

    if provider in ("google", "gemini"):
        from langchain_google_genai import ChatGoogleGenerativeAI

        return ChatGoogleGenerativeAI(model=model, google_api_key=s.google_api_key, temperature=0.0)
    if provider == "anthropic":
        from langchain_anthropic import ChatAnthropic

        return ChatAnthropic(model=model, api_key=s.anthropic_api_key, temperature=0.0)
    raise ValueError(f"Unsupported EVAL_JUDGE_PROVIDER: {provider!r}")


@lru_cache
def get_deepeval_judge():
    """A DeepEval custom model backed by our judge chat model (GEval uses this)."""
    from deepeval.models import DeepEvalBaseLLM

    class _ChatModelJudge(DeepEvalBaseLLM):
        def __init__(self, model: BaseChatModel, name: str) -> None:
            self._model = model
            self._name = name

        def load_model(self):
            return self._model

        def _coerce(self, schema, structured, text: str):
            """Return a `schema` instance: prefer native structured output, else parse JSON.

            ChatGoogleGenerativeAI.with_structured_output can return None when the provider
            emits no tool call; deepeval then crashes on `None.score`. Falling back to parsing
            the model's JSON text (deepeval's prompt already asks for {score, reason}) makes the
            judge robust across providers.
            """
            if structured is not None:
                return structured
            return schema.model_validate(_extract_json(text))

        def generate(self, prompt: str, schema=None):
            if schema is not None:
                structured = self._model.with_structured_output(schema).invoke(prompt)
                if structured is not None:
                    return structured
                return self._coerce(schema, None, self._model.invoke(prompt).content)
            return self._model.invoke(prompt).content

        async def a_generate(self, prompt: str, schema=None):
            if schema is not None:
                structured = await self._model.with_structured_output(schema).ainvoke(prompt)
                if structured is not None:
                    return structured
                return self._coerce(schema, None, (await self._model.ainvoke(prompt)).content)
            return (await self._model.ainvoke(prompt)).content

        def get_model_name(self) -> str:
            return self._name

    return _ChatModelJudge(build_judge_chat_model(), judge_model_name())


@lru_cache
def get_ragas_llm():
    """Wrap our judge chat model for RAGAS metrics."""
    from ragas.llms import LangchainLLMWrapper

    return LangchainLLMWrapper(build_judge_chat_model())


@lru_cache
def get_ragas_embeddings():
    """Wrap our embeddings for RAGAS metrics that need them (e.g. answer relevancy)."""
    from ragas.embeddings import LangchainEmbeddingsWrapper

    from app.llm.embeddings import get_embeddings

    return LangchainEmbeddingsWrapper(get_embeddings("RETRIEVAL_QUERY"))
