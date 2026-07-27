"""POST /repositories, POST /index, GET /repositories/{id}."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.base import get_db
from app.indexer.indexer_service import index_repository
from app.models.repository import IndexStatus, Repository
from app.schemas.chat import RepositoryCreate, RepositoryOut
from app.services.repository_service import (
    clone_github_repo,
    extract_zip,
    register_local_folder,
)

router = APIRouter(prefix="/repositories", tags=["repositories"])


@router.post("", response_model=RepositoryOut, status_code=201)
async def create_repository(
    payload: RepositoryCreate, db: AsyncSession = Depends(get_db)
) -> Repository:
    repo_id = uuid.uuid4()

    try:
        if payload.source_type == "github":
            if not payload.source_url:
                raise HTTPException(400, "source_url is required for source_type=github")
            local_path = clone_github_repo(repo_id, payload.source_url)
        elif payload.source_type == "local":
            if not payload.local_path:
                raise HTTPException(400, "local_path is required for source_type=local")
            local_path = register_local_folder(repo_id, payload.local_path)
        elif payload.source_type == "zip":
            if not payload.local_path:
                raise HTTPException(400, "local_path (path to uploaded zip) is required")
            local_path = extract_zip(repo_id, payload.local_path)
        else:
            raise HTTPException(400, f"Unsupported source_type: {payload.source_type}")
    except ValueError as e:
        raise HTTPException(400, str(e)) from e

    repository = Repository(
        id=repo_id,
        name=payload.name,
        source_type=payload.source_type,
        source_url=payload.source_url,
        local_path=local_path,
        vector_collection=f"repo_{repo_id}",
        status=IndexStatus.PENDING,
    )
    db.add(repository)
    await db.flush()
    await db.refresh(repository)
    return repository


@router.post("/{repository_id}/index", response_model=RepositoryOut)
async def trigger_index(
    repository_id: uuid.UUID,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
) -> Repository:
    repository = await db.get(Repository, repository_id)
    if repository is None:
        raise HTTPException(404, "Repository not found")

    # Small/medium repos: index inline via BackgroundTasks so the caller
    # gets an immediate 200 and can poll status. For very large monorepos,
    # swap this for a Celery task (see app/workers/tasks) without
    # changing index_repository() itself.
    background_tasks.add_task(_run_index_in_background, repository_id)
    repository.status = IndexStatus.CLONING
    await db.flush()
    await db.refresh(repository)
    return repository


async def _run_index_in_background(repository_id: uuid.UUID) -> None:
    from app.database.base import AsyncSessionLocal

    async with AsyncSessionLocal() as db:
        repository = await db.get(Repository, repository_id)
        if repository is None:
            return
        try:
            await index_repository(db, repository)
        except Exception as e:  # noqa: BLE001 -- surface any failure on the row
            repository.status = IndexStatus.FAILED
            repository.error_message = str(e)
        await db.commit()


@router.get("/{repository_id}", response_model=RepositoryOut)
async def get_repository(
    repository_id: uuid.UUID, db: AsyncSession = Depends(get_db)
) -> Repository:
    repository = await db.get(Repository, repository_id)
    if repository is None:
        raise HTTPException(404, "Repository not found")
    return repository


@router.get("", response_model=list[RepositoryOut])
async def list_repositories(db: AsyncSession = Depends(get_db)) -> list[Repository]:
    result = await db.execute(select(Repository).order_by(Repository.created_at.desc()))
    return list(result.scalars().all())
