"""
Creates all tables from SQLAlchemy metadata.

This is intentionally simple (metadata.create_all) rather than an Alembic
migration chain, to keep the MVP's setup to one command. For a real
production deployment with schema evolution over time, swap this for
`alembic upgrade head` -- the models in app/models/ are already
Alembic-compatible (declarative Base, no changes needed), just run
`alembic init` and point env.py at `app.database.base.Base.metadata`.
"""

from __future__ import annotations

import asyncio

from app.core.logging import configure_logging, get_logger
from app.database.base import Base, engine
from app.models import repository, user  # noqa: F401 -- registers tables on Base.metadata

configure_logging()
logger = get_logger(__name__)


async def init_db() -> None:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    logger.info("database_initialized", tables=list(Base.metadata.tables.keys()))


if __name__ == "__main__":
    asyncio.run(init_db())
