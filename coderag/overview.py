"""A short map of a project: its most used code, by file."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from .store import Store


def project_map(store: Store, budget: int = 6000, path: str = "") -> str:
    """The symbols that matter most, as signatures, in about `budget` characters. Made for an AI or a new colleague."""
    rows = store.all(
        "SELECT f.path, f.doc AS file_doc, s.qualname, s.signature, s.start_line, s.kind, s.rank FROM symbols s JOIN files f ON f.id = s.file_id "
        "WHERE NOT f.is_test AND s.kind NOT IN ('file', 'test', 'block') AND f.path LIKE ? ORDER BY s.rank DESC LIMIT 600",
        (f"{path}%",),
    )
    chosen: dict[str, list[Any]] = defaultdict(list)
    used = 0
    for row in rows:
        size = len(row["signature"]) + 12 + (0 if row["path"] in chosen else len(row["path"]) + 60)
        if used + size > budget:
            break
        used += size
        chosen[row["path"]].append(row)
    parts = []
    for file, symbols in chosen.items():
        doc = symbols[0]["file_doc"].split(". ")[0][:100]
        lines = [f"{file}{f'  # {doc}' if doc else ''}"]
        lines += [f"  {row['start_line']:>5}  {row['signature'] or row['qualname']}" for row in sorted(symbols, key=lambda row: row["start_line"])]
        parts.append("\n".join(lines))
    return "\n\n".join(parts)
