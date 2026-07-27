"""
Gemini embedding provider (default in CodeRAG's MVP config).

Uses `google-genai`, the maintained SDK -- the older
`google-generativeai` package is deprecated upstream and prints a
FutureWarning on import; verified during scaffolding.
"""

from __future__ import annotations

import asyncio

from google import genai
from google.genai import types

from app.core.config import get_settings
from app.embeddings.base import BaseEmbedder

settings = get_settings()

# Gemini embedding API caps batch requests; chunk larger indexing jobs.
_MAX_BATCH = 100


class GeminiEmbedder(BaseEmbedder):
    def __init__(self, model_name: str | None = None, dimensions: int | None = None) -> None:
        if not settings.GEMINI_API_KEY:
            raise RuntimeError(
                "GEMINI_API_KEY is not set. Set it in .env or switch "
                "EMBEDDING_PROVIDER to a different backend in config.yaml."
            )
        self._client = genai.Client(api_key=settings.GEMINI_API_KEY)
        self.model_name = model_name or settings.EMBEDDING_MODEL
        self.dimensions = dimensions or settings.EMBEDDING_DIMENSIONS

    def _embed_batch_sync(self, texts: list[str], task_type: str) -> list[list[float]]:
        result = self._client.models.embed_content(
            model=self.model_name,
            contents=texts,
            config=types.EmbedContentConfig(
                task_type=task_type,
                output_dimensionality=self.dimensions,
            ),
        )
        return [e.values for e in result.embeddings]

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        all_vectors: list[list[float]] = []
        for i in range(0, len(texts), _MAX_BATCH):
            batch = texts[i : i + _MAX_BATCH]
            vectors = await asyncio.to_thread(self._embed_batch_sync, batch, "RETRIEVAL_DOCUMENT")
            all_vectors.extend(vectors)
        return all_vectors

    async def embed_query(self, text: str) -> list[float]:
        vectors = await asyncio.to_thread(self._embed_batch_sync, [text], "RETRIEVAL_QUERY")
        return vectors[0]
