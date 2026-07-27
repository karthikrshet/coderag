"""Selects and caches the configured embedding provider."""

from __future__ import annotations

from functools import lru_cache

from app.core.config import get_settings
from app.embeddings.base import BaseEmbedder

settings = get_settings()


@lru_cache
def get_embedder() -> BaseEmbedder:
    provider = settings.EMBEDDING_PROVIDER

    if provider == "gemini":
        from app.embeddings.gemini_embedder import GeminiEmbedder

        return GeminiEmbedder()

    if provider in ("sentence-transformers", "bge"):
        from app.embeddings.sentence_transformers_embedder import SentenceTransformersEmbedder

        model = (
            "BAAI/bge-base-en-v1.5"
            if provider == "bge"
            else "sentence-transformers/all-MiniLM-L6-v2"
        )
        return SentenceTransformersEmbedder(model_name=model)

    if provider == "openai":
        from app.embeddings.openai_embedder import OpenAIEmbedder

        return OpenAIEmbedder()

    raise ValueError(
        f"Embedding provider '{provider}' is not wired up yet. "
        "Implement it in app/embeddings/ following gemini_embedder.py "
        "and register it in this factory."
    )
