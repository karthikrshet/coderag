"""
Repository indexing pipeline.

    1. Walk the repo directory for parseable source files
    2. Parse each file with the matching tree-sitter parser (registry.py)
    3. Chunk each file's parse result (AST chunking by default)
    4. Embed all chunks with the configured provider
    5. Upsert vectors into a per-repository Qdrant collection
    6. Persist SourceFile / CodeChunk rows in Postgres (source of truth
       for citations + BM25 sparse index rebuilding)
    7. Build the in-memory BM25 sparse index for this repository

This is written as a plain async function so it can be called either
directly from an API route (small repos, synchronous response) or from a
Celery task (large repos, background job) without duplicating logic.
"""

from __future__ import annotations

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.logging import get_logger
from app.embeddings.factory import get_embedder
from app.indexer.chunker import chunk_file
from app.models.repository import CodeChunk, IndexStatus, Repository, SourceFile
from app.parsers.registry import parse_file
from app.retrievers.sparse_index import build_or_get_index
from app.retrievers.vector_store import QdrantStore, new_chunk_id
from app.utils.file_walker import walk_repository
from app.utils.hashing import sha256_of

settings = get_settings()
logger = get_logger(__name__)

_vector_store = QdrantStore()


async def index_repository(db: AsyncSession, repository: Repository) -> None:
    """Runs the full indexing pipeline for a single repository row.
    Mutates `repository.status` as it progresses so API consumers can
    poll GET /repositories/{id} for progress."""
    if not repository.local_path:
        repository.status = IndexStatus.FAILED
        repository.error_message = "No local_path set on repository"
        return

    embedder = get_embedder()
    _vector_store.ensure_collection(str(repository.id), embedder.dimensions)

    repository.status = IndexStatus.PARSING
    await db.flush()

    # Clear any previous index state for a clean re-index.
    await db.execute(delete(SourceFile).where(SourceFile.repository_id == repository.id))
    await db.flush()

    all_chunk_texts: list[str] = []
    all_chunk_ids: list[str] = []
    all_chunk_payloads: list[dict] = []
    pending_chunk_rows: list[CodeChunk] = []

    file_count = 0
    for rel_path, content in walk_repository(repository.local_path, settings.MAX_FILE_SIZE_MB):
        parse_result = parse_file(rel_path, content)
        if parse_result is None:
            continue

        chunks = chunk_file(parse_result, strategy=settings.CHUNK_STRATEGY)
        if not chunks:
            continue

        source_file = SourceFile(
            repository_id=repository.id,
            path=rel_path,
            language=parse_result.language,
            content_hash=sha256_of(content),
            size_bytes=len(content.encode("utf-8")),
            line_count=content.count("\n") + 1,
            symbols=parse_result.to_dict(),
        )
        db.add(source_file)
        await db.flush()  # need source_file.id for chunk FK
        file_count += 1

        for c in chunks:
            chunk_uuid = new_chunk_id()
            chunk_id = str(chunk_uuid)
            row = CodeChunk(
                id=chunk_uuid,
                source_file_id=source_file.id,
                repository_id=repository.id,
                chunk_type=c.chunk_type,
                symbol_name=c.symbol_name,
                content=c.content,
                start_line=c.start_line,
                end_line=c.end_line,
                file_path=rel_path,
                language=parse_result.language,
                embedding_model=embedder.model_name,
            )
            pending_chunk_rows.append(row)
            all_chunk_ids.append(chunk_id)
            all_chunk_texts.append(c.content)
            all_chunk_payloads.append(
                {
                    "content": c.content,
                    "file_path": rel_path,
                    "symbol_name": c.symbol_name,
                    "start_line": c.start_line,
                    "end_line": c.end_line,
                    "language": parse_result.language,
                    "chunk_type": c.chunk_type,
                }
            )

    if not all_chunk_ids:
        repository.status = IndexStatus.READY
        repository.file_count = file_count
        repository.chunk_count = 0
        logger.warning("index_complete_no_chunks", repository_id=str(repository.id))
        return

    repository.status = IndexStatus.EMBEDDING
    await db.flush()

    logger.info(
        "embedding_chunks",
        repository_id=str(repository.id),
        chunk_count=len(all_chunk_ids),
    )
    vectors = await embedder.embed_documents(all_chunk_texts)

    _vector_store.upsert_chunks(
        repository_id=str(repository.id),
        chunk_ids=all_chunk_ids,
        vectors=vectors,
        payloads=all_chunk_payloads,
    )

    db.add_all(pending_chunk_rows)

    build_or_get_index(str(repository.id), all_chunk_ids, all_chunk_texts)

    repository.status = IndexStatus.READY
    repository.file_count = file_count
    repository.chunk_count = len(all_chunk_ids)
    repository.error_message = None

    logger.info(
        "index_complete",
        repository_id=str(repository.id),
        files=file_count,
        chunks=len(all_chunk_ids),
    )
