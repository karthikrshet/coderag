"""Anthropic (Claude) LLM provider."""

from __future__ import annotations

from collections.abc import AsyncIterator

from anthropic import AsyncAnthropic

from app.core.config import get_settings
from app.llm.base import BaseLLM

settings = get_settings()


class AnthropicLLM(BaseLLM):
    def __init__(self, model_name: str = "claude-sonnet-4-6") -> None:
        if not settings.ANTHROPIC_API_KEY:
            raise RuntimeError(
                "ANTHROPIC_API_KEY is not set. Set it in .env or switch "
                "LLM_PROVIDER to a different backend in config.yaml."
            )
        self._client = AsyncAnthropic(api_key=settings.ANTHROPIC_API_KEY)
        self.model_name = model_name

    async def generate(self, system_prompt: str, user_prompt: str) -> str:
        response = await self._client.messages.create(
            model=self.model_name,
            max_tokens=4096,
            system=system_prompt,
            temperature=settings.LLM_TEMPERATURE,
            messages=[{"role": "user", "content": user_prompt}],
        )
        return "".join(block.text for block in response.content if block.type == "text")

    async def stream(self, system_prompt: str, user_prompt: str) -> AsyncIterator[str]:
        async with self._client.messages.stream(
            model=self.model_name,
            max_tokens=4096,
            system=system_prompt,
            temperature=settings.LLM_TEMPERATURE,
            messages=[{"role": "user", "content": user_prompt}],
        ) as stream:
            async for text in stream.text_stream:
                yield text
