"""OpenAI embedding provider."""

from __future__ import annotations

from openai import AsyncOpenAI

from app.core.config import get_settings
from app.embeddings.base import BaseEmbedder

settings = get_settings()


class OpenAIEmbedder(BaseEmbedder):
    def __init__(self, model_name: str = "text-embedding-3-small") -> None:
        if not settings.OPENAI_API_KEY:
            raise RuntimeError(
                "OPENAI_API_KEY is not set. Set it in .env or switch "
                "EMBEDDING_PROVIDER to a different backend in config.yaml."
            )
        self._client = AsyncOpenAI(api_key=settings.OPENAI_API_KEY)
        self.model_name = model_name
        self.dimensions = 1536

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        response = await self._client.embeddings.create(input=texts, model=self.model_name)
        return [item.embedding for item in response.data]

    async def embed_query(self, text: str) -> list[float]:
        vectors = await self.embed_documents([text])
        return vectors[0]
