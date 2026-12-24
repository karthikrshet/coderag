"""What the web interface shows, as plain data. The server and the exported website share it."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from .graph import CARD, card, neighbors
from .store import Store

MAX_MAP_FILES = 1000
_BASE = 40


def project(store: Store) -> dict[str, Any]:
    return store.stats() | {"map": wall(store), "top": top_symbols(store)}


def shape(text: str) -> str:
    """Two characters for each line: how far it is indented, and how long it is."""
    out = []
    for line in text.splitlines():
        line = line.expandtabs(4)
        length = len(line.strip())
        indent = len(line) - len(line.lstrip()) if length else 0
        out.append(chr(_BASE + min(indent, 80)) + chr(_BASE + min(length, 80)))
    return "".join(out)


def wall(store: Store) -> dict[str, Any]:
    """Everything needed to draw the project as a wall of code: the shape of each file, its functions, and their links."""
    rows = store.all(
        "SELECT f.id, f.path, f.is_test, f.text FROM files f WHERE EXISTS (SELECT 1 FROM symbols s WHERE s.file_id = f.id AND s.kind != 'file') ORDER BY f.is_test, f.rank DESC, f.lines DESC LIMIT ?",
        (MAX_MAP_FILES,),
    )
    symbols: dict[int, list[list[Any]]] = defaultdict(list)
    shown = {row["id"] for row in rows}
    known: set[int] = set()
    for row in store.all("SELECT id, file_id, qualname, start_line, end_line FROM symbols WHERE kind != 'file' ORDER BY start_line, end_line DESC"):
        if row["file_id"] in shown:
            known.add(row["id"])
            symbols[row["file_id"]].append([row["id"], row["qualname"], row["start_line"], row["end_line"]])
    edges = {(row["src"], row["dst"]) for row in store.all("SELECT src, dst FROM edges WHERE sure AND kind != 'import' AND src != dst") if row["src"] in known and row["dst"] in known}
    return {
        "files": [{"path": row["path"], "test": bool(row["is_test"]), "shape": shape(row["text"]), "symbols": symbols[row["id"]]} for row in rows],
        "edges": sorted(edges),
        "left_out": store.one("SELECT count(DISTINCT file_id) AS n FROM symbols WHERE kind != 'file'")["n"] - len(rows),  # type: ignore[index]
    }


def top_symbols(store: Store, limit: int = 8) -> list[dict[str, Any]]:
    rows = store.all(f"SELECT {CARD} FROM symbols s JOIN files f ON f.id = s.file_id WHERE NOT f.is_test AND s.kind NOT IN ('file', 'test', 'block') ORDER BY s.rank DESC LIMIT ?", (limit,))
    return [card(row) for row in rows]


def symbol(store: Store, id: int) -> dict[str, Any] | None:
    row = store.one(f"SELECT {CARD} FROM symbols s JOIN files f ON f.id = s.file_id WHERE s.id = ?", (id,))
    if not row:
        return None
    around = {name: [item for item in neighbors(store, id, direction) if item["edge"] != "import"] for name, direction in (("used_by", "in"), ("uses", "out"))}
    return card(row) | around


def file(store: Store, path: str) -> dict[str, Any] | None:
    row = store.one("SELECT id, path, language, text, doc FROM files WHERE path = ?", (path,))
    if not row:
        return None
    symbols = store.all("SELECT id, name, qualname, kind, start_line, end_line, parent FROM symbols WHERE file_id = ? AND kind != 'file' ORDER BY start_line, end_line DESC", (row["id"],))
    links = store.all(
        "SELECT DISTINCT e.line, b.name, b.id, b.qualname, f.path FROM edges e JOIN symbols a ON a.id = e.src JOIN symbols b ON b.id = e.dst JOIN files f ON f.id = b.file_id WHERE a.file_id = ? AND e.line > 0 AND e.kind IN ('call', 'use', 'inherit')",
        (row["id"],),
    )
    return {
        "path": row["path"],
        "language": row["language"],
        "text": row["text"],
        "symbols": [dict(item) for item in symbols],
        "links": [[item["line"], item["name"], item["id"], item["qualname"], item["path"]] for item in links],
    }
