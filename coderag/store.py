"""The index: one SQLite file in the project's .coderag folder."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable
from pathlib import Path
from typing import Any

FORMAT = 1
SCHEMA = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE files (
  id INTEGER PRIMARY KEY, path TEXT NOT NULL UNIQUE, language TEXT NOT NULL, hash TEXT NOT NULL, lines INTEGER NOT NULL,
  text TEXT NOT NULL, doc TEXT NOT NULL, is_test INTEGER NOT NULL, rank REAL NOT NULL DEFAULT 0
);
CREATE TABLE symbols (
  id INTEGER PRIMARY KEY, file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE, position INTEGER NOT NULL,
  name TEXT NOT NULL, qualname TEXT NOT NULL, parent TEXT NOT NULL, kind TEXT NOT NULL,
  start_line INTEGER NOT NULL, end_line INTEGER NOT NULL, signature TEXT NOT NULL, doc TEXT NOT NULL, returns TEXT NOT NULL, rank REAL NOT NULL DEFAULT 0
);
CREATE INDEX symbols_file ON symbols(file_id);
CREATE INDEX symbols_name ON symbols(name COLLATE NOCASE);
CREATE TABLE refs (
  file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
  owner INTEGER NOT NULL, name TEXT NOT NULL, receiver TEXT NOT NULL, kind TEXT NOT NULL, line INTEGER NOT NULL
);
CREATE INDEX refs_file ON refs(file_id);
CREATE TABLE imports (
  file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE, module TEXT NOT NULL, name TEXT NOT NULL, alias TEXT NOT NULL
);
CREATE INDEX imports_file ON imports(file_id);
CREATE TABLE types (
  file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE, owner INTEGER NOT NULL, variable TEXT NOT NULL, type TEXT NOT NULL
);
CREATE INDEX types_file ON types(file_id);
CREATE TABLE edges (
  src INTEGER NOT NULL REFERENCES symbols(id) ON DELETE CASCADE, dst INTEGER NOT NULL REFERENCES symbols(id) ON DELETE CASCADE,
  kind TEXT NOT NULL, sure INTEGER NOT NULL, line INTEGER NOT NULL, PRIMARY KEY (src, dst, kind)
) WITHOUT ROWID;
CREATE INDEX edges_dst ON edges(dst);
CREATE TABLE chunks (
  id INTEGER PRIMARY KEY, file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
  symbol_id INTEGER REFERENCES symbols(id) ON DELETE CASCADE, start_line INTEGER NOT NULL, end_line INTEGER NOT NULL, title TEXT NOT NULL
);
CREATE INDEX chunks_file ON chunks(file_id);
CREATE TABLE vectors (chunk_id INTEGER PRIMARY KEY REFERENCES chunks(id) ON DELETE CASCADE, vector BLOB NOT NULL);
CREATE TABLE model (terms TEXT NOT NULL, idf BLOB NOT NULL, vectors BLOB NOT NULL);
CREATE VIRTUAL TABLE search USING fts5(name, path, doc, code, tokenize = 'porter unicode61', content = '', contentless_delete = 1);
"""


class IndexMissing(Exception):
    def __init__(self, root: Path) -> None:
        super().__init__(f"There is no index for {root} yet. Run: coderag index {root}")


class Store:
    def __init__(self, root: Path, *, create: bool = False, path: Path | None = None) -> None:
        self.root = root
        self.path = path or root / ".coderag" / "index.db"
        if not self.path.exists() and not create:
            raise IndexMissing(root)
        if self.path.parent.is_symlink() or self.path.is_symlink():
            raise ValueError(f"{self.path.parent} is a link. Remove it, so that CodeRAG can keep its index there.")
        if create:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            # The index holds a copy of the code, so it must not end up in a commit.
            ignore = self.path.parent / ".gitignore"
            if not ignore.exists():
                ignore.write_text("*\n")
        self.db = self._open()
        # An index from another place could say anything about the code, so one that came along with a project is not used.
        made_for = f"{FORMAT} {root}"
        if self.meta("format") != made_for:
            self.db.close()
            if not create:
                raise IndexMissing(root)
            for end in ("", "-wal", "-shm"):
                self.path.with_name(self.path.name + end).unlink(missing_ok=True)
            self.db = self._open()
            # Before 3.43, SQLite could not delete from a search index that does not keep the text.
            self.db.executescript(SCHEMA if sqlite3.sqlite_version_info >= (3, 43) else SCHEMA.replace(", content = '', contentless_delete = 1", ""))
            self.set_meta("format", made_for)
            self.db.commit()

    def _open(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=30, check_same_thread=False)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        db.execute("PRAGMA journal_mode = WAL")
        db.execute("PRAGMA synchronous = NORMAL")
        return db

    def close(self) -> None:
        self.db.close()

    def __enter__(self) -> Store:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def all(self, sql: str, parameters: Iterable[Any] = ()) -> list[sqlite3.Row]:
        return self.db.execute(sql, tuple(parameters)).fetchall()

    def one(self, sql: str, parameters: Iterable[Any] = ()) -> sqlite3.Row | None:
        row: sqlite3.Row | None = self.db.execute(sql, tuple(parameters)).fetchone()
        return row

    def meta(self, key: str) -> str | None:
        try:
            row = self.one("SELECT value FROM meta WHERE key = ?", (key,))
        except sqlite3.OperationalError:
            return None
        return row["value"] if row else None

    def set_meta(self, key: str, value: str) -> None:
        self.db.execute("INSERT INTO meta VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, value))

    def lines(self, path: str, start: int = 1, end: int | None = None) -> list[str] | None:
        """Lines as they were when the file was indexed, so that citations always fit."""
        row = self.one("SELECT text FROM files WHERE path = ?", (path,))
        return row["text"].splitlines()[max(start, 1) - 1 : end] if row else None

    def stats(self) -> dict[str, Any]:
        def count(sql: str) -> int:
            return int(self.db.execute(sql).fetchone()[0])

        languages = {row["language"]: row["files"] for row in self.all("SELECT language, count(*) AS files FROM files GROUP BY language ORDER BY files DESC")}
        return {
            "name": self.root.name,
            "files": count("SELECT count(*) FROM files"),
            "lines": count("SELECT coalesce(sum(lines), 0) FROM files"),
            "symbols": count("SELECT count(*) FROM symbols WHERE kind != 'file'"),
            "edges": count("SELECT count(*) FROM edges"),
            "languages": languages,
            "commit": self.meta("commit") or "",
            "embeddings": json.loads(self.meta("embeddings") or "null"),
            "indexed_at": self.meta("indexed_at") or "",
        }
