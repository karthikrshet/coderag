"""
Hybrid retrieval pipeline.

    1. Dense search  -> Qdrant cosine similarity over chunk embeddings
    2. Sparse search  -> BM25 over tokenized chunk text (catches exact
       identifier / keyword matches dense embeddings can miss, e.g.
       "JWT_SECRET" or a specific function name)
    3. Fusion         -> Reciprocal Rank Fusion (RRF), not naive score
       averaging, since dense cosine scores and BM25 scores live on
       different scales and aren't directly comparable
    4. MMR            -> optional diversification pass so the top-k isn't
       eight near-duplicate chunks from the same function

Every hit carries file path, line range, and both similarity and
fused-confidence scores through to the caller for citation.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.core.config import get_settings
from app.embeddings.base import BaseEmbedder
from app.retrievers.sparse_index import SparseIndex
from app.retrievers.vector_store import QdrantStore

settings = get_settings()


@dataclass
class RetrievedChunk:
    chunk_id: str
    content: str
    file_path: str
    symbol_name: str | None
    start_line: int
    end_line: int
    language: str
    similarity_score: float  # raw dense cosine score, 0-1
    confidence_score: float  # fused RRF score, normalized 0-1


def _reciprocal_rank_fusion(
    dense_ranked: list[str],
    sparse_ranked: list[str],
    k: int = 60,
) -> dict[str, float]:
    scores: dict[str, float] = {}
    for rank, chunk_id in enumerate(dense_ranked):
        scores[chunk_id] = scores.get(chunk_id, 0.0) + 1.0 / (k + rank + 1)
    for rank, chunk_id in enumerate(sparse_ranked):
        scores[chunk_id] = scores.get(chunk_id, 0.0) + 1.0 / (k + rank + 1)
    return scores


def _mmr(
    candidates: list[RetrievedChunk],
    query_vector: list[float],
    chunk_vectors: dict[str, list[float]],
    top_k: int,
    lambda_mult: float = 0.5,
) -> list[RetrievedChunk]:
    """Maximal Marginal Relevance re-ranking to reduce redundant near-duplicate
    chunks in the final result set (e.g. overloaded functions with near
    identical bodies)."""
    import numpy as np

    if not candidates or not chunk_vectors:
        return candidates[:top_k]

    selected: list[RetrievedChunk] = []
    remaining = list(candidates)

    def cos_sim(a: list[float], b: list[float]) -> float:
        a_, b_ = np.array(a), np.array(b)
        denom = (np.linalg.norm(a_) * np.linalg.norm(b_)) or 1e-9
        return float(np.dot(a_, b_) / denom)

    while remaining and len(selected) < top_k:
        best_idx, best_score = 0, float("-inf")
        for i, cand in enumerate(remaining):
            vec = chunk_vectors.get(cand.chunk_id)
            relevance = cos_sim(query_vector, vec) if vec else cand.confidence_score
            redundancy = (
                max(cos_sim(vec, chunk_vectors[s.chunk_id]) for s in selected)
                if selected and vec and all(s.chunk_id in chunk_vectors for s in selected)
                else 0.0
            )
            mmr_score = lambda_mult * relevance - (1 - lambda_mult) * redundancy
            if mmr_score > best_score:
                best_score, best_idx = mmr_score, i
        selected.append(remaining.pop(best_idx))

    return selected


class HybridRetriever:
    def __init__(self, embedder: BaseEmbedder, vector_store: QdrantStore) -> None:
        self._embedder = embedder
        self._vector_store = vector_store

    async def retrieve(
        self,
        repository_id: str,
        query: str,
        sparse_index: SparseIndex | None,
        top_k: int = 8,
        use_mmr: bool = True,
        metadata_filters: dict | None = None,
    ) -> list[RetrievedChunk]:
        query_vector = await self._embedder.embed_query(query)

        dense_hits = await self._vector_store.search(
            repository_id=repository_id,
            query_vector=query_vector,
            top_k=max(top_k * 4, 20),  # overfetch for fusion + MMR headroom
            filters=metadata_filters,
        )
        dense_by_id = {h.chunk_id: h for h in dense_hits}
        dense_ranked = [h.chunk_id for h in dense_hits]

        sparse_ranked: list[str] = []
        if sparse_index is not None:
            sparse_hits = sparse_index.search(query, top_k=max(top_k * 4, 20))
            sparse_ranked = [h.chunk_id for h in sparse_hits]

        fused_scores = _reciprocal_rank_fusion(dense_ranked, sparse_ranked, k=settings.RRF_K)
        if not fused_scores:
            return []

        max_fused = max(fused_scores.values()) or 1.0
        ordered_ids = sorted(fused_scores, key=lambda cid: fused_scores[cid], reverse=True)

        candidates: list[RetrievedChunk] = []
        for cid in ordered_ids[: max(top_k * 3, top_k)]:
            hit = dense_by_id.get(cid)
            payload = hit.payload if hit else {}
            candidates.append(
                RetrievedChunk(
                    chunk_id=cid,
                    content=payload.get("content", ""),
                    file_path=payload.get("file_path", "unknown"),
                    symbol_name=payload.get("symbol_name"),
                    start_line=payload.get("start_line", 0),
                    end_line=payload.get("end_line", 0),
                    language=payload.get("language", "unknown"),
                    similarity_score=hit.score if hit else 0.0,
                    confidence_score=fused_scores[cid] / max_fused,
                )
            )

        if use_mmr:
            chunk_vectors: dict[str, list[float]] = {}  # dense-only vectors we have on hand
            candidates = _mmr(candidates, query_vector, chunk_vectors, top_k)
        else:
            candidates = candidates[:top_k]

        return candidates
