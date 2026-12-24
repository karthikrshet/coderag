"""Finds code that still uses something that was removed. It only reports what the graph is sure about."""

from __future__ import annotations

import posixpath
import re
from collections import defaultdict
from typing import Any

from .graph import Resolver, Symbol
from .languages import BY_NAME
from .store import Store

_CALLS = ("call", "inherit", "implement")


class Uses:
    def __init__(self, store: Store) -> None:
        self.store = store
        self.graph = Resolver(store)
        list(self.graph.inheritance())
        self.references: dict[str, list[Any]] = defaultdict(list)
        for row in self.graph.references:
            if row["kind"] in _CALLS:
                self.references[row["name"]].append(row)
        self.imports: dict[str, list[tuple[int, Any]]] = defaultdict(list)
        for file, rows in self.graph.imports.items():
            for row in rows:
                self.imports[row["name"]].append((file, row))

    def of(self, name: str, parent: str, path: str, language: str, limit: int = 20) -> list[dict[str, Any]]:
        """Places that use the removed `name`. `parent` is its class, and `path` the file it was in."""
        family = BY_NAME[language].family or language
        owner = parent.split(".")[-1]
        places: set[tuple[int, str, int]] = set()

        def add(file: int, line: int) -> None:
            row = self.graph.files[file]
            places.add((row["is_test"], row["path"], line))

        for row in self.references[name]:
            file = row["file_id"]
            source = self.graph.at.get((file, row["owner"])) or self.graph.at.get((file, -1))
            if source and self.graph.family[file] == family and (self.method(source, name, row["receiver"], owner) if owner else self.function(source, name, row["receiver"], path)):
                add(file, row["line"])
        if not owner:
            for file, row in self.imports[name]:
                if self.graph.family[file] == family and self.means(file, row, path) and not self.graph.visible(file, row["alias"])[0]:
                    text = self.store.all("SELECT text FROM files WHERE id = ?", (file,))[0]["text"]
                    if line := next((at for at, item in enumerate(text.splitlines(), 1) if re.search(rf"\b{re.escape(name)}\b", item)), 0):
                        add(file, line)
        return [{"path": where, "line": line, "code": (self.store.lines(where, line, line) or [""])[0].strip()[:120]} for _, where, line in sorted(places)[:limit]]

    def function(self, source: Symbol, name: str, receiver: str, path: str) -> bool:
        graph, file = self.graph, source.file
        if receiver:  # mail.send_receipt()
            for row in graph.imports[file]:
                if row["alias"] == receiver and self.means(file, row, path, whole=True):
                    return not any(graph.exported(target, name) for target in graph.module_files(file, row["module"], row["name"]))
            return False
        if graph.visible(file, name)[0] or graph.method_by_class(file, graph.class_of(source), name):
            return False
        own = graph.files[file]["path"]
        near = own == path or (BY_NAME[graph.files[file]["language"]].folder_scope and posixpath.dirname(own) == posixpath.dirname(path))
        return near or any(row["alias"] == name and self.means(file, row, path) for row in graph.imports[file])

    def method(self, source: Symbol, name: str, receiver: str, owner: str) -> bool:
        graph, file = self.graph, source.file
        if not receiver:
            return False
        own = receiver in BY_NAME[graph.files[file]["language"]].this
        kind = graph.class_of(source) if own else graph.type_of(source, receiver)
        for symbol in graph.visible_classes(file, kind)[0][:1] if kind else ():
            return self.is_a(symbol, owner) and not graph.method(symbol, name)
        return False

    def is_a(self, symbol: Symbol, owner: str, depth: int = 0) -> bool:
        return symbol.name == owner or (depth < 8 and any(self.is_a(base, owner, depth + 1) for base in self.graph.bases[symbol.id]))

    def means(self, file: int, row: Any, path: str, whole: bool = False) -> bool:
        """Is this an import from the file at `path`? That file can be gone. `whole` is for `from . import mail`, where the name is the file."""
        parts: list[str] = [part for part in re.split(r"[./\\:]+", row["module"]) if part not in ("", "crate", "self", "super")]
        if whole and row["name"] not in ("", "*"):
            parts.append(row["name"])
        if not parts:
            return bool(posixpath.dirname(self.graph.files[file]["path"]) == posixpath.dirname(path))
        return parts[-1] in posixpath.splitext(path)[0].split("/")
