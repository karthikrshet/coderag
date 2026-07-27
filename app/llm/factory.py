"""Selects and caches the configured LLM provider."""

from __future__ import annotations

from functools import lru_cache

from app.core.config import get_settings
from app.llm.base import BaseLLM

settings = get_settings()


@lru_cache
def get_llm() -> BaseLLM:
    provider = settings.LLM_PROVIDER

    if provider == "gemini":
        from app.llm.gemini_llm import GeminiLLM

        return GeminiLLM()

    if provider == "openai":
        from app.llm.openai_llm import OpenAILLM

        return OpenAILLM()

    if provider == "anthropic":
        from app.llm.anthropic_llm import AnthropicLLM

        return AnthropicLLM()

    raise ValueError(
        f"LLM provider '{provider}' is not wired up yet. Implement it in "
        "app/llm/ following gemini_llm.py and register it in this factory."
    )
