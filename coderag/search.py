"""Finds the pieces of code that answer a question."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from .embed import embedder
from .graph import brief
from .store import Store
from .tokens import identifiers, query_words, words

#: How much a word counts by where it is found: name, path, doc, code.
WEIGHTS = (6.0, 2.0, 3.0, 1.0)
CANDIDATES = 200


@dataclass
class Hit:
    chunk: int
    path: str
    start_line: int
    end_line: int
    score: float
    text: str
    language: str
    symbol: dict[str, Any] | None = None
    title: str = ""
    why: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "path": self.path, "start_line": self.start_line, "end_line": self.end_line, "score": round(self.score, 4), "language": self.language,
            "symbol": self.symbol, "title": self.title, "why": self.why, "text": self.text,
        }  # fmt: skip


def search(store: Store, question: str, limit: int = 10, *, tests: bool | None = None, path: str = "", semantic: bool = True, options: dict[str, Any] | None = None) -> list[Hit]:
    """`tests`: True for tests only, False for no tests, None to rank them lower unless the question is about them."""
    settings = {"names": 1.0, "rank": 0.1, "semantic": 1.0, "test_penalty": 0.4, "text_penalty": 0.6, "coverage": 1.0, "graph": 0.2} | (options or {})
    terms = query_words(question)
    if not terms:
        return []
    scores: dict[int, float] = {}
    why: dict[int, list[str]] = {}

    match = " OR ".join('"' + term.replace('"', "") + '"' for term in terms)
    rows = store.all(f"SELECT rowid, bm25(search, {', '.join(map(str, WEIGHTS))}) AS score FROM search WHERE search MATCH ? ORDER BY score LIMIT {CANDIDATES}", (match,))
    if rows:
        best = -rows[0]["score"]
        for row in rows:
            scores[row["rowid"]] = -row["score"] / best
            why[row["rowid"]] = ["words"]

    embed = embedder(store) if semantic else None
    vectors = _vectors(store) if embed else None
    if embed and vectors:
        ids, matrix = vectors
        near = matrix @ embed(question)
        order = np.argsort(-near)[:CANDIDATES]
        top, floor = float(near[order[0]]), float(np.median(near))
        for index in order:
            value = (float(near[index]) - floor) / (top - floor + 1e-9)
            if value < 0.1:
                break  # not about the same thing
            id = int(ids[index])
            scores[id] = scores.get(id, 0.0) + settings["semantic"] * value
            if value > 0.6:
                why.setdefault(id, []).append("meaning")

    # A name in the question is the strongest hint there is.
    for name in identifiers(question):
        plain = re.sub(r"::|#", ".", name)
        for row in store.all(
            "SELECT c.id, s.name = ? AS exact FROM symbols s JOIN chunks c ON c.symbol_id = s.id WHERE s.qualname = ? COLLATE NOCASE OR s.name = ? COLLATE NOCASE OR s.qualname LIKE ? LIMIT 40",
            (plain, plain, plain, f"%.{plain}"),
        ):
            scores[row["id"]] = scores.get(row["id"], 0.0) + settings["names"] * (1.0 if row["exact"] or "." in plain else 0.6)
            why.setdefault(row["id"], []).insert(0, "name")
    if not scores:
        return []

    marks = ",".join("?" * len(scores))
    found = store.all(
        "SELECT c.id, c.start_line, c.end_line, c.title, f.path, f.text, f.language, f.is_test, s.id AS symbol_id, s.name, s.qualname, s.kind, s.signature, s.doc, s.rank "
        f"FROM chunks c JOIN files f ON f.id = c.file_id LEFT JOIN symbols s ON s.id = c.symbol_id WHERE c.id IN ({marks})",
        list(scores),
    )
    about_tests = tests if tests is not None else bool({"test", "tests", "testing", "spec", "specs"} & set(words(question)))
    hits = []
    for row in found:
        if tests is not None and bool(row["is_test"]) != tests:
            continue
        if path and not row["path"].startswith(path):
            continue
        score = scores[row["id"]]
        if row["symbol_id"]:
            own = set(words(f"{row['qualname']} {row['doc'][:300]}"))
            stems = {term[:5] for term in terms}
            score += settings["coverage"] * sum(1 for stem in stems if any(word.startswith(stem) for word in own)) / len(stems)
            score += settings["rank"] * row["rank"] ** 0.5
        elif row["language"] not in ("markdown", "text"):
            score *= settings["text_penalty"]
        else:
            score *= 0.8
        if row["is_test"] and not about_tests:
            score *= settings["test_penalty"]
        text = "\n".join(row["text"].splitlines()[row["start_line"] - 1 : row["end_line"]])
        symbol = {key: row[key] for key in ("name", "qualname", "kind", "signature")} | {"id": row["symbol_id"], "doc": brief(row["doc"])} if row["symbol_id"] else None
        hits.append(Hit(row["id"], row["path"], row["start_line"], row["end_line"], score, text, row["language"], symbol, row["title"], why.get(row["id"], [])))

    _spread(store, hits, settings["graph"])
    hits.sort(key=lambda hit: (-hit.score, hit.path, hit.start_line))
    kept: list[Hit] = []
    for hit in hits:
        # A function inside a better result says nothing new.
        if any(hit.path == other.path and hit.start_line <= other.end_line and other.start_line <= hit.end_line for other in kept):
            continue
        kept.append(hit)
        if len(kept) == limit:
            break
    return kept


def _spread(store: Store, hits: list[Hit], part: float) -> None:
    """Two good results that call each other support each other."""
    strong = sorted((hit for hit in hits if hit.symbol), key=lambda hit: -hit.score)[:80]
    by_symbol: dict[int, Hit] = {}
    for hit in strong:
        if hit.symbol:
            by_symbol.setdefault(hit.symbol["id"], hit)
    marks = ",".join("?" * len(by_symbol))
    gain: dict[int, float] = {}
    for row in store.all(f"SELECT src, dst FROM edges WHERE kind = 'call' AND sure AND src IN ({marks}) AND dst IN ({marks})", [*by_symbol, *by_symbol]):
        a, b = by_symbol[row["src"]], by_symbol[row["dst"]]
        gain[a.chunk] = max(gain.get(a.chunk, 0.0), part * b.score)
        gain[b.chunk] = max(gain.get(b.chunk, 0.0), part * a.score)
    for hit in strong:
        if hit.chunk in gain:
            hit.score += gain[hit.chunk]
            hit.why.append("graph")


def _vectors(store: Store) -> tuple[np.ndarray, np.ndarray] | None:
    rows = store.all("SELECT chunk_id, vector FROM vectors")
    if not rows:
        return None
    return np.array([row["chunk_id"] for row in rows]), np.stack([np.frombuffer(row["vector"], np.float32) for row in rows])
