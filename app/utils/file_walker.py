"""Walks a repository directory, yielding indexable source files."""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

from app.parsers.registry import EXTENSION_TO_LANGUAGE

_IGNORE_DIRS = {
    ".git",
    "node_modules",
    "__pycache__",
    ".venv",
    "venv",
    "dist",
    "build",
    ".next",
    ".pytest_cache",
    ".mypy_cache",
    "target",
    "vendor",
    ".idea",
    ".vscode",
}


def walk_repository(root: str, max_file_size_mb: int = 5) -> Iterator[tuple[str, str]]:
    """Yields (relative_path, content) for every parseable source file
    under `root`, skipping vendor/build directories and oversized files."""
    root_path = Path(root)
    max_bytes = max_file_size_mb * 1024 * 1024

    for dirpath, dirnames, filenames in os.walk(root_path):
        dirnames[:] = [d for d in dirnames if d not in _IGNORE_DIRS and not d.startswith(".")]

        for filename in filenames:
            ext = Path(filename).suffix
            if ext not in EXTENSION_TO_LANGUAGE:
                continue

            full_path = Path(dirpath) / filename
            try:
                if full_path.stat().st_size > max_bytes:
                    continue
                content = full_path.read_text(encoding="utf-8", errors="ignore")
            except (OSError, UnicodeDecodeError):
                continue

            rel_path = str(full_path.relative_to(root_path))
            yield rel_path, content
