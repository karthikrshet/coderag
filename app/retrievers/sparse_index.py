"""
BM25 sparse search over a repository's chunks.

For the MVP this is an in-memory index rebuilt from Postgres on first
query per repository and cached; it's adequate up to tens of thousands
of chunks. A production deployment indexing very large monorepos should
swap this for a persistent inverted index (e.g. Postgres full-text
search, or Qdrant's native sparse vectors via SPLADE) -- the
`SparseIndex` interface below is the seam to do that behind.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from rank_bm25 import BM25Okapi

_TOKEN_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def tokenize(text: str) -> list[str]:
    """Splits on identifier boundaries AND on camelCase/snake_case parts,
    so `getUserById` matches a query for `user id`."""
    tokens: list[str] = []
    for word in _TOKEN_RE.findall(text):
        tokens.append(word.lower())
        # split snake_case
        for part in word.split("_"):
            if part and part != word:
                tokens.append(part.lower())
        # split camelCase
        camel_parts = re.findall(r"[A-Z]?[a-z0-9]+|[A-Z]+(?![a-z])", word)
        if len(camel_parts) > 1:
            tokens.extend(p.lower() for p in camel_parts)
    return tokens


@dataclass
class SparseHit:
    chunk_id: str
    score: float


class SparseIndex:
    def __init__(self, chunk_ids: list[str], texts: list[str]) -> None:
        self.chunk_ids = chunk_ids
        tokenized = [tokenize(t) for t in texts]
        self._bm25 = BM25Okapi(tokenized) if tokenized else None

    def search(self, query: str, top_k: int = 10) -> list[SparseHit]:
        if self._bm25 is None:
            return []
        scores = self._bm25.get_scores(tokenize(query))
        ranked = sorted(enumerate(scores), key=lambda x: x[1], reverse=True)[:top_k]
        return [SparseHit(chunk_id=self.chunk_ids[i], score=float(s)) for i, s in ranked if s > 0]


_index_cache: dict[str, SparseIndex] = {}


def build_or_get_index(repository_id: str, chunk_ids: list[str], texts: list[str]) -> SparseIndex:
    idx = SparseIndex(chunk_ids, texts)
    _index_cache[repository_id] = idx
    return idx


def get_cached_index(repository_id: str) -> SparseIndex | None:
    return _index_cache.get(repository_id)


def invalidate(repository_id: str) -> None:
    _index_cache.pop(repository_id, None)
