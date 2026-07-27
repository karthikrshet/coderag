"""Embedding provider interface -- every backend implements this."""

from __future__ import annotations

from abc import ABC, abstractmethod


class BaseEmbedder(ABC):
    dimensions: int
    model_name: str

    @abstractmethod
    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        """Embed a batch of chunk contents for storage."""

    @abstractmethod
    async def embed_query(self, text: str) -> list[float]:
        """Embed a single user query for search."""
