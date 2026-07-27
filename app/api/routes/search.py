"""POST /search -- hybrid dense+sparse search over an indexed repository,
without an LLM answer (raw ranked chunks)."""

from __future__ import annotations

from fastapi import APIRouter

from app.embeddings.factory import get_embedder
from app.retrievers.hybrid_retriever import HybridRetriever
from app.retrievers.sparse_index import get_cached_index
from app.retrievers.vector_store import QdrantStore
from app.schemas.chat import SearchRequest, SearchResult

router = APIRouter(tags=["search"])
_vector_store = QdrantStore()


@router.post("/search", response_model=list[SearchResult])
async def search(payload: SearchRequest) -> list[SearchResult]:
    embedder = get_embedder()
    retriever = HybridRetriever(embedder, _vector_store)
    sparse_index = get_cached_index(str(payload.repository_id))

    filters = {"language": payload.language} if payload.language else None

    chunks = await retriever.retrieve(
        repository_id=str(payload.repository_id),
        query=payload.query,
        sparse_index=sparse_index,
        top_k=payload.top_k,
        metadata_filters=filters,
    )

    return [
        SearchResult(
            chunk_id=c.chunk_id,
            content=c.content,
            file_path=c.file_path,
            symbol_name=c.symbol_name,
            start_line=c.start_line,
            end_line=c.end_line,
            language=c.language,
            similarity_score=round(c.similarity_score, 4),
            confidence_score=round(c.confidence_score, 4),
        )
        for c in chunks
    ]
