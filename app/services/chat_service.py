"""Orchestrates hybrid retrieval + LLM generation for the /chat endpoint."""

from __future__ import annotations

from collections.abc import AsyncIterator

from app.embeddings.factory import get_embedder
from app.llm.factory import get_llm
from app.prompts.chat_prompts import CHAT_SYSTEM_PROMPT, build_chat_user_prompt
from app.retrievers.hybrid_retriever import HybridRetriever, RetrievedChunk
from app.retrievers.sparse_index import get_cached_index
from app.retrievers.vector_store import QdrantStore
from app.schemas.chat import ChatResponse, Citation

_vector_store = QdrantStore()


def _chunks_to_context_dicts(chunks: list[RetrievedChunk]) -> list[dict]:
    return [
        {
            "file_path": c.file_path,
            "symbol_name": c.symbol_name,
            "start_line": c.start_line,
            "end_line": c.end_line,
            "language": c.language,
            "content": c.content,
        }
        for c in chunks
    ]


def _chunks_to_citations(chunks: list[RetrievedChunk]) -> list[Citation]:
    return [
        Citation(
            file_path=c.file_path,
            symbol_name=c.symbol_name,
            start_line=c.start_line,
            end_line=c.end_line,
            similarity_score=round(c.similarity_score, 4),
            confidence_score=round(c.confidence_score, 4),
        )
        for c in chunks
    ]


class ChatService:
    def __init__(self) -> None:
        self._embedder = get_embedder()
        self._llm = get_llm()
        self._retriever = HybridRetriever(self._embedder, _vector_store)

    async def _retrieve(
        self, repository_id: str, question: str, top_k: int
    ) -> list[RetrievedChunk]:
        sparse_index = get_cached_index(repository_id)
        return await self._retriever.retrieve(
            repository_id=repository_id,
            query=question,
            sparse_index=sparse_index,
            top_k=top_k,
        )

    async def answer(self, repository_id: str, question: str, top_k: int = 8) -> ChatResponse:
        chunks = await self._retrieve(repository_id, question, top_k)

        if not chunks:
            return ChatResponse(
                answer=(
                    "I couldn't find any indexed content relevant to this "
                    "question in the repository. It may not be indexed yet, "
                    "or the answer may not exist in this codebase."
                ),
                citations=[],
            )

        user_prompt = build_chat_user_prompt(question, _chunks_to_context_dicts(chunks))
        answer_text = await self._llm.generate(CHAT_SYSTEM_PROMPT, user_prompt)

        return ChatResponse(answer=answer_text, citations=_chunks_to_citations(chunks))

    async def answer_stream(
        self, repository_id: str, question: str, top_k: int = 8
    ) -> AsyncIterator[dict]:
        """Yields SSE-shaped events: first the citations (so the UI can
        render source cards immediately), then streamed answer tokens."""
        chunks = await self._retrieve(repository_id, question, top_k)

        if not chunks:
            yield {"event": "citations", "data": []}
            yield {
                "event": "token",
                "data": (
                    "I couldn't find any indexed content relevant to this "
                    "question in the repository."
                ),
            }
            yield {"event": "done", "data": None}
            return

        yield {
            "event": "citations",
            "data": [c.model_dump() for c in _chunks_to_citations(chunks)],
        }

        user_prompt = build_chat_user_prompt(question, _chunks_to_context_dicts(chunks))
        async for token in self._llm.stream(CHAT_SYSTEM_PROMPT, user_prompt):
            yield {"event": "token", "data": token}

        yield {"event": "done", "data": None}
