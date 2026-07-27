"""
Local embedding provider using sentence-transformers. No API key required
-- useful for offline development or as a fallback when no LLM API keys
are configured yet. BGE models can also be loaded through this class
since they're distributed as sentence-transformers-compatible checkpoints.
"""

from __future__ import annotations

import asyncio

from app.embeddings.base import BaseEmbedder

_DEFAULT_MODEL = "sentence-transformers/all-MiniLM-L6-v2"


class SentenceTransformersEmbedder(BaseEmbedder):
    def __init__(self, model_name: str = _DEFAULT_MODEL) -> None:
        # Imported lazily -- sentence-transformers + torch are a heavy
        # dependency, only pay for it if this provider is selected.
        from sentence_transformers import SentenceTransformer

        self.model_name = model_name
        self._model = SentenceTransformer(model_name)
        self.dimensions = self._model.get_sentence_embedding_dimension()

    def _encode_sync(self, texts: list[str]) -> list[list[float]]:
        return self._model.encode(texts, normalize_embeddings=True).tolist()

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return await asyncio.to_thread(self._encode_sync, texts)

    async def embed_query(self, text: str) -> list[float]:
        result = await asyncio.to_thread(self._encode_sync, [text])
        return result[0]
