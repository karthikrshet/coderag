"""OpenAI LLM provider."""

from __future__ import annotations

from collections.abc import AsyncIterator

from openai import AsyncOpenAI

from app.core.config import get_settings
from app.llm.base import BaseLLM

settings = get_settings()


class OpenAILLM(BaseLLM):
    def __init__(self, model_name: str = "gpt-4o-mini") -> None:
        if not settings.OPENAI_API_KEY:
            raise RuntimeError(
                "OPENAI_API_KEY is not set. Set it in .env or switch "
                "LLM_PROVIDER to a different backend in config.yaml."
            )
        self._client = AsyncOpenAI(api_key=settings.OPENAI_API_KEY)
        self.model_name = model_name

    def _messages(self, system_prompt: str, user_prompt: str) -> list[dict]:
        return [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]

    async def generate(self, system_prompt: str, user_prompt: str) -> str:
        response = await self._client.chat.completions.create(
            model=self.model_name,
            messages=self._messages(system_prompt, user_prompt),
            temperature=settings.LLM_TEMPERATURE,
        )
        return response.choices[0].message.content or ""

    async def stream(self, system_prompt: str, user_prompt: str) -> AsyncIterator[str]:
        stream = await self._client.chat.completions.create(
            model=self.model_name,
            messages=self._messages(system_prompt, user_prompt),
            temperature=settings.LLM_TEMPERATURE,
            stream=True,
        )
        async for chunk in stream:
            delta = chunk.choices[0].delta.content if chunk.choices else None
            if delta:
                yield delta
