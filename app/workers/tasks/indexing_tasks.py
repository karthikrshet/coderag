"""Celery task that runs the same index_repository() pipeline used by the
inline BackgroundTasks path, for large repos that shouldn't tie up an API
worker process."""

from __future__ import annotations

import asyncio
import uuid

from app.core.logging import get_logger
from app.indexer.indexer_service import index_repository
from app.models.repository import IndexStatus, Repository
from app.workers.celery_app import celery_app

logger = get_logger(__name__)


@celery_app.task(name="coderag.index_repository", bind=True, max_retries=2)
def index_repository_task(self, repository_id: str) -> None:
    asyncio.run(_run(repository_id))


async def _run(repository_id: str) -> None:
    # Imported lazily to avoid a hard import-time dependency between the
    # Celery process and the FastAPI app's DB engine configuration.
    from app.database.base import AsyncSessionLocal

    async with AsyncSessionLocal() as db:
        repository = await db.get(Repository, uuid.UUID(repository_id))
        if repository is None:
            logger.warning("index_task_repository_not_found", repository_id=repository_id)
            return
        try:
            await index_repository(db, repository)
        except Exception as e:  # noqa: BLE001
            repository.status = IndexStatus.FAILED
            repository.error_message = str(e)
            logger.error("index_task_failed", repository_id=repository_id, error=str(e))
        await db.commit()
