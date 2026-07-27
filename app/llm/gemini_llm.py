"""Gemini LLM provider -- the default LLM backend in CodeRAG's MVP config."""

from __future__ import annotations

from collections.abc import AsyncIterator

from google import genai
from google.genai import types

from app.core.config import get_settings
from app.llm.base import BaseLLM

settings = get_settings()


class GeminiLLM(BaseLLM):
    def __init__(self, model_name: str | None = None) -> None:
        if not settings.GEMINI_API_KEY:
            raise RuntimeError(
                "GEMINI_API_KEY is not set. Set it in .env or switch "
                "LLM_PROVIDER to a different backend in config.yaml."
            )
        self._client = genai.Client(api_key=settings.GEMINI_API_KEY)
        self.model_name = model_name or settings.LLM_MODEL

    async def generate(self, system_prompt: str, user_prompt: str) -> str:
        response = await self._client.aio.models.generate_content(
            model=self.model_name,
            contents=user_prompt,
            config=types.GenerateContentConfig(
                system_instruction=system_prompt,
                temperature=settings.LLM_TEMPERATURE,
            ),
        )
        return response.text or ""

    async def stream(self, system_prompt: str, user_prompt: str) -> AsyncIterator[str]:
        stream = await self._client.aio.models.generate_content_stream(
            model=self.model_name,
            contents=user_prompt,
            config=types.GenerateContentConfig(
                system_instruction=system_prompt,
                temperature=settings.LLM_TEMPERATURE,
            ),
        )
        async for chunk in stream:
            if chunk.text:
                yield chunk.text
