"""Celery application instance -- backs background indexing jobs for
large repositories (the inline BackgroundTasks path in
api/routes/repositories.py is fine for small/medium repos, but a real
monorepo indexing job should run here instead)."""

from __future__ import annotations

from celery import Celery

from app.core.config import get_settings

settings = get_settings()

celery_app = Celery(
    "coderag",
    broker=settings.REDIS_URL,
    backend=settings.REDIS_URL,
    include=["app.workers.tasks.indexing_tasks"],
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    task_track_started=True,
)
