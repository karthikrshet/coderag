"""
Qdrant wrapper. One collection per indexed repository (per the spec).

Uses `query_points` rather than the deprecated `search` method -- current
qdrant-client (1.12.x) raises AttributeError on `.search`; verified
during scaffolding.
"""

from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass

from qdrant_client import QdrantClient
from qdrant_client.http import models as qmodels

from app.core.config import get_settings

settings = get_settings()


@dataclass
class VectorHit:
    chunk_id: str
    score: float
    payload: dict


class QdrantStore:
    def __init__(self) -> None:
        self._client = QdrantClient(url=settings.QDRANT_URL, api_key=settings.QDRANT_API_KEY)

    def _collection_name(self, repository_id: str) -> str:
        return f"repo_{repository_id}"

    def ensure_collection(self, repository_id: str, dimensions: int) -> str:
        name = self._collection_name(repository_id)
        if not self._client.collection_exists(name):
            self._client.create_collection(
                collection_name=name,
                vectors_config=qmodels.VectorParams(
                    size=dimensions, distance=qmodels.Distance.COSINE
                ),
            )
        return name

    def upsert_chunks(
        self,
        repository_id: str,
        chunk_ids: list[str],
        vectors: list[list[float]],
        payloads: list[dict],
    ) -> None:
        collection = self._collection_name(repository_id)
        points = [
            qmodels.PointStruct(id=chunk_ids[i], vector=vectors[i], payload=payloads[i])
            for i in range(len(chunk_ids))
        ]
        self._client.upsert(collection_name=collection, points=points)

    def _search_sync(
        self,
        repository_id: str,
        query_vector: list[float],
        top_k: int,
        filters: dict | None = None,
    ) -> list[VectorHit]:
        collection = self._collection_name(repository_id)
        qfilter = None
        if filters:
            qfilter = qmodels.Filter(
                must=[
                    qmodels.FieldCondition(key=k, match=qmodels.MatchValue(value=v))
                    for k, v in filters.items()
                ]
            )
        result = self._client.query_points(
            collection_name=collection,
            query=query_vector,
            limit=top_k,
            query_filter=qfilter,
            with_payload=True,
        )
        return [
            VectorHit(chunk_id=str(p.id), score=p.score, payload=p.payload or {})
            for p in result.points
        ]

    async def search(
        self,
        repository_id: str,
        query_vector: list[float],
        top_k: int = 10,
        filters: dict | None = None,
    ) -> list[VectorHit]:
        return await asyncio.to_thread(
            self._search_sync, repository_id, query_vector, top_k, filters
        )


def new_chunk_id() -> uuid.UUID:
    return uuid.uuid4()
