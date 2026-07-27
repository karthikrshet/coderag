"""LLM provider interface. All providers support streaming for SSE chat."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator


class BaseLLM(ABC):
    model_name: str

    @abstractmethod
    async def generate(self, system_prompt: str, user_prompt: str) -> str:
        """Single-shot completion."""

    @abstractmethod
    async def stream(self, system_prompt: str, user_prompt: str) -> AsyncIterator[str]:
        """Yields response text incrementally, for SSE streaming to the client."""
