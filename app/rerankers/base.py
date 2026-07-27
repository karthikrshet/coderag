"""
Reranker interface -- not yet wired into HybridRetriever.

Intended seam: after HybridRetriever.retrieve() produces its fused
candidate list, a reranker takes the (query, candidates) pair and
returns a re-scored, re-ordered subset. This is a straightforward
addition once a specific reranker (cross-encoder, BGE reranker,
Cohere, FlashRank) is chosen -- see README "What's deliberately
scoped out" for why it isn't included in this pass.

Example wiring, once implemented:

    reranked = await reranker.rerank(query, candidates, top_k=top_k)

right before HybridRetriever.retrieve() returns.
"""
from __future__ import annotations

from abc import ABC, abstractmethod


class BaseReranker(ABC):
    @abstractmethod
    async def rerank(self, query: str, candidates: list[dict], top_k: int) -> list[dict]:
        """Takes fused hybrid-search candidates and returns a re-scored,
        re-ordered subset of length <= top_k."""
