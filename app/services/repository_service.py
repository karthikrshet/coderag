"""Handles turning a repository source (GitHub URL, ZIP upload, local
path) into a local directory ready for the indexer to walk."""

from __future__ import annotations

import shutil
import uuid
import zipfile
from pathlib import Path

import git

from app.core.logging import get_logger

logger = get_logger(__name__)

_STORAGE_ROOT = Path("./data/repositories")


def _workspace_for(repository_id: uuid.UUID) -> Path:
    path = _STORAGE_ROOT / str(repository_id)
    path.mkdir(parents=True, exist_ok=True)
    return path


def clone_github_repo(repository_id: uuid.UUID, url: str) -> str:
    """Shallow-clones a public (or token-authenticated) GitHub repo."""
    dest = _workspace_for(repository_id)
    if dest.exists():
        shutil.rmtree(dest)
    logger.info("cloning_repository", url=url, dest=str(dest))
    git.Repo.clone_from(url, dest, depth=1)
    return str(dest)


def extract_zip(repository_id: uuid.UUID, zip_path: str) -> str:
    dest = _workspace_for(repository_id)
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path, "r") as zf:
        # Guard against zip-slip: refuse any member that would extract
        # outside `dest`.
        for member in zf.namelist():
            member_path = (dest / member).resolve()
            if not str(member_path).startswith(str(dest.resolve())):
                raise ValueError(f"Unsafe path in zip archive: {member}")
        zf.extractall(dest)
    return str(dest)


def register_local_folder(repository_id: uuid.UUID, local_path: str) -> str:
    source = Path(local_path)
    if not source.exists() or not source.is_dir():
        raise ValueError(f"Local path does not exist or is not a directory: {local_path}")
    return str(source)
