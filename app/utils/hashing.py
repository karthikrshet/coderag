"""Content hashing for incremental re-indexing (skip unchanged files)."""

from __future__ import annotations

import hashlib


def sha256_of(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
