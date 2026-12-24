"""Reads a project into its index. Files that did not change are not read again."""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import time
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from . import embed, graph
from .chunk import chunks_of
from .languages import language_of
from .parse import CONTAINERS, parse
from .store import IndexMissing, Store
from .tokens import words
from .walk import GIT, files_in, read_text

_TEST = re.compile(r"(^|/)(tests?|specs?|__tests__|testing|testdata|fixtures|e2e)(/|$)|(^|/)(test_[^/]+|conftest)\.py$|[._-](test|tests|spec)\.\w+$|Tests?\.(java|kt|cs|swift|scala|php)$", re.I)


Progress = Callable[[str, int, int], None]


@dataclass
class Report:
    added: int = 0
    changed: int = 0
    removed: int = 0
    unchanged: int = 0
    seconds: float = 0.0
    edges: int = 0


def ignored(root: Path) -> tuple[str, ...]:
    """`ignore` from .coderag.toml. Nothing else is read from it: a project must not choose where your code is sent."""
    file = root / ".coderag.toml"
    if not file.is_file():
        return ()
    try:
        value = tomllib.loads(file.read_text(encoding="utf-8")).get("ignore", [])
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as error:
        raise ValueError(f"{file} cannot be read: {error}") from None
    return tuple(item for item in value if isinstance(item, str)) if isinstance(value, list) else ()


def refresh(root: Path, progress: Progress | None = None, embeddings: str = "", model: str = "") -> Report:
    """Brings the index up to date, and keeps the way of searching by meaning that was chosen earlier."""
    root = root.resolve()
    if not embeddings:
        embeddings = "local"
        try:
            with Store(root) as store:
                if before := json.loads(store.meta("embeddings") or "null"):
                    embeddings, model = before["provider"], before["model"]
        except IndexMissing:
            pass
    return index(root, ignore=ignored(root), progress=progress, embeddings=embeddings, model=model)


def is_test(path: str) -> bool:
    return bool(_TEST.search(path))


def index(root: Path, *, ignore: tuple[str, ...] = (), progress: Progress | None = None, path: Path | None = None, embeddings: str = "local", model: str = "") -> Report:
    root = root.resolve()
    if not root.is_dir():
        raise NotADirectoryError(f"{root} is not a folder")
    started = time.perf_counter()
    report = Report()
    with Store(root, create=True, path=path) as store:
        known = {row["path"]: (row["id"], row["hash"]) for row in store.all("SELECT id, path, hash FROM files")}
        seen: set[str] = set()
        files = list(files_in(root, ignore))
        for number, (name, file) in enumerate(files):
            if progress:
                progress("Reading", number, len(files))
            try:
                text = read_text(file)
            except OSError:
                continue
            if text is None or not text.strip():
                continue
            seen.add(name)
            digest = hashlib.sha256(text.encode()).hexdigest()
            old = known.get(name)
            if old and old[1] == digest:
                report.unchanged += 1
                continue
            if old:
                _remove(store, old[0])
                report.changed += 1
            else:
                report.added += 1
            _add(store, name, text, digest)
        for name, (id, _) in known.items():
            if name not in seen:
                _remove(store, id)
                report.removed += 1
        if report.added or report.changed or report.removed or store.meta("edges") is None:
            report.edges = graph.build(store)
            store.set_meta("edges", str(report.edges))
        else:
            report.edges = int(store.meta("edges") or 0)
        embed.update(store, embeddings, model, (lambda done, total: progress("Embedding", done, total)) if progress else None)
        store.set_meta("commit", commit_of(root))
        store.set_meta("indexed_at", datetime.now(UTC).isoformat(timespec="seconds"))
        store.db.commit()
    report.seconds = time.perf_counter() - started
    return report


def commit_of(root: Path) -> str:
    try:
        result = subprocess.run([*GIT, "-C", str(root), "rev-parse", "--short=10", "HEAD"], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return result.stdout.strip() if result.returncode == 0 else ""


def _remove(store: Store, id: int) -> None:
    store.db.execute("DELETE FROM search WHERE rowid IN (SELECT id FROM chunks WHERE file_id = ?)", (id,))
    store.db.execute("DELETE FROM files WHERE id = ?", (id,))


def _add(store: Store, name: str, text: str, digest: str) -> None:
    db = store.db
    parsed = parse(text, language_of(name) or "text")
    lines = text.splitlines()
    file = db.execute(
        "INSERT INTO files (path, language, hash, lines, text, doc, is_test) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (name, parsed.language, digest, len(lines), text, parsed.doc, int(is_test(name))),
    ).lastrowid
    insert = "INSERT INTO symbols (file_id, position, name, qualname, parent, kind, start_line, end_line, signature, doc, returns) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
    db.execute(insert, (file, -1, name.rsplit("/", 1)[-1], name, "", "file", 1, len(lines), "", parsed.doc, ""))
    ids = [
        db.execute(insert, (file, position, item.name, item.qualname, item.parent, item.kind, item.start_line, item.end_line, item.signature, item.doc, item.returns)).lastrowid
        for position, item in enumerate(parsed.symbols)
    ]
    db.executemany("INSERT INTO refs VALUES (?, ?, ?, ?, ?, ?)", [(file, ref.owner, ref.name, ref.receiver, ref.kind, ref.line) for ref in parsed.references])
    db.executemany("INSERT INTO imports VALUES (?, ?, ?, ?)", [(file, item.module, item.name, item.alias) for item in parsed.imports])
    db.executemany("INSERT INTO types VALUES (?, ?, ?, ?)", [(file, owner, variable, kind) for (owner, variable), kind in parsed.types.items()])

    path_words = " ".join(words(name))
    for chunk in chunks_of(text, parsed):
        symbol = parsed.symbols[chunk.symbol] if chunk.symbol >= 0 else None
        id = db.execute(
            "INSERT INTO chunks (file_id, symbol_id, start_line, end_line, title) VALUES (?, ?, ?, ?, ?)",
            (file, ids[chunk.symbol] if symbol else None, chunk.start_line, chunk.end_line, chunk.title),
        ).lastrowid
        body = "\n".join(lines[chunk.start_line - 1 : chunk.end_line])
        members = ""
        if symbol and symbol.kind in CONTAINERS:
            members = " ".join(other.name for other in parsed.symbols if other.parent == symbol.qualname)
        name_words = " ".join(words(f"{symbol.name} {symbol.name} {symbol.parent}" if symbol else chunk.title))
        doc = symbol.doc if symbol else (parsed.doc if chunk.start_line == 1 else "")
        db.execute("INSERT INTO search (rowid, name, path, doc, code) VALUES (?, ?, ?, ?, ?)", (id, name_words, path_words, " ".join(words(doc)), " ".join(words(f"{body} {members}"))))
