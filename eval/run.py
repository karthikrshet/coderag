"""Measures how often search finds the right function.

Two sets of questions:
- written: 67 plain-language questions about five projects, with the functions that answer them (questions.json)
- docs: the first sentence of each function's own description. The descriptions are removed from the index first.
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import subprocess
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from coderag import index as indexer
from coderag.languages import language_of
from coderag.parse import parse
from coderag.search import search
from coderag.store import Store
from coderag.tokens import query_words, words
from coderag.walk import files_in, read_text

HERE = Path(__file__).parent
PROJECTS = {
    "requests": ("psf/requests", "76dfda3dbbe33933fa68700320ad889a3b97aa6a"),
    "flask": ("pallets/flask", "49943b5a94413a530761350f04e896f76e8d620e"),
    "click": ("pallets/click", "656c391b60c93f2cb052967f7e9c66a8d678900d"),
    "express": ("expressjs/express", "43fca52d28a422c8be48fd489cbd4f2d6152bab6"),
    "gin": ("gin-gonic/gin", "dd330f4d351a98936b2845097d7be21759bdea19"),
}
Ranked = list[tuple[str, int, int]]  # path, first line, last line


def fetch(folder: Path) -> None:
    for name, (repository, commit) in PROJECTS.items():
        target = folder / name
        if not target.exists():
            subprocess.run(["git", "init", "-q", str(target)], check=True)
            subprocess.run(["git", "-C", str(target), "fetch", "-q", "--depth", "1", f"https://github.com/{repository}", commit], check=True)
            subprocess.run(["git", "-C", str(target), "checkout", "-q", "FETCH_HEAD"], check=True)


def fixed_windows(root: Path, size: int = 40) -> Callable[[str], Ranked]:
    """The usual way: cut files every 40 lines, and search the pieces with BM25."""
    db = sqlite3.connect(":memory:")
    db.execute("CREATE VIRTUAL TABLE t USING fts5(path UNINDEXED, a UNINDEXED, b UNINDEXED, body, tokenize = 'porter unicode61')")
    for name, path in files_in(root):
        lines = (read_text(path) or "").splitlines()
        for start in range(0, len(lines), size):
            piece = lines[start : start + size]
            db.execute("INSERT INTO t VALUES (?, ?, ?, ?)", (name, start + 1, start + len(piece), " ".join(words("\n".join(piece)))))

    def run(question: str) -> Ranked:
        match = " OR ".join(f'"{term}"' for term in query_words(question))
        return [(row[0], int(row[1]), int(row[2])) for row in db.execute("SELECT path, a, b FROM t WHERE t MATCH ? ORDER BY bm25(t) LIMIT 10", (match,))]

    return run


def ours(store: Store, **options: object) -> Callable[[str], Ranked]:
    return lambda question: [(hit.path, hit.start_line, hit.end_line) for hit in search(store, question, 10, options=options or None)]


def score(run: Callable[[str], Ranked], cases: list[tuple[str, set[tuple[str, int]]]]) -> dict[str, float]:
    """A result is right when it holds the first line of a right function."""
    ranks = []
    for question, wanted in cases:
        ranks.append(next((at for at, (path, start, end) in enumerate(run(question), 1) if any(path == file and start <= line <= end for file, line in wanted)), 0))
    total = len(cases)
    return {f"top {k}": sum(1 for rank in ranks if 0 < rank <= k) / total for k in (1, 3, 5, 10)} | {"MRR": sum(1 / rank for rank in ranks if rank) / total, "questions": total}


def written(store: Store, project: str) -> list[tuple[str, set[tuple[str, int]]]]:
    cases = []
    for question, names in json.loads((HERE / "questions.json").read_text())[project]:
        rows = store.all(f"SELECT f.path, s.start_line, s.kind FROM symbols s JOIN files f ON f.id = s.file_id WHERE NOT f.is_test AND s.qualname IN ({','.join('?' * len(names))})", names)
        assert rows, f"{project}: {names} do not exist"
        cases.append((question, {(row["path"], row["start_line"]) for row in rows}))
    return cases


def without_docs(root: Path, target: Path) -> list[tuple[str, set[tuple[str, int]]]]:
    """Copies a project without the descriptions of its functions, and returns them as questions."""
    cases = []
    for name, path in files_in(root):
        text = read_text(path)
        if text is None:
            continue
        lines = text.splitlines()
        if not indexer.is_test(name):
            parsed = parse(text, language_of(name) or "text")
            for symbol in parsed.symbols:
                first, last = symbol.doc_lines
                sentence = re.split(r"(?<=[.!?])\s|\s:param|\s@", symbol.doc)[0].strip()
                if not first:
                    continue
                for line in range(first, last + 1):
                    lines[line - 1] = ""
                # A name in the sentence would give the answer away.
                sentence = re.sub(rf"\b{re.escape(symbol.name)}\b", "", sentence, flags=re.I)
                if symbol.kind in ("function", "method") and 5 <= len(sentence.split()) <= 40:
                    cases.append((sentence, {(name, symbol.start_line)}))
        (target / name).parent.mkdir(parents=True, exist_ok=True)
        (target / name).write_text("\n".join(lines) + "\n")
    return cases


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--projects", type=Path, default=HERE / ".projects", help="where the five projects are kept")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--misses", action="store_true", help="print the written questions that failed")
    arguments = parser.parse_args()
    arguments.projects.mkdir(exist_ok=True)
    fetch(arguments.projects)

    results: dict[str, list[tuple[dict[str, float], dict[str, float]]]] = {"written": [], "docs": []}
    for project in PROJECTS:
        root = arguments.projects / project
        with tempfile.TemporaryDirectory() as temporary:
            database = Path(temporary) / "index.db"
            indexer.index(root, path=database)
            store = Store(root, path=database)
            cases = written(store, project)
            results["written"].append((score(fixed_windows(root), cases), score(ours(store), cases)))
            if arguments.misses:
                for case in cases:
                    if not score(ours(store), [case])["top 5"]:
                        print(f"{project}: {case[0]}\n   got", [f"{path}:{start}" for path, start, _ in ours(store)(case[0])[:4]], "\n   want", sorted(case[1])[:3])
            store.close()
            copy = Path(temporary) / "copy"
            copy.mkdir()
            cases = without_docs(root, copy)
            indexer.index(copy)
            with Store(copy) as bare:
                results["docs"].append((score(fixed_windows(copy), cases), score(ours(bare), cases)))

    summary = {}
    for name, rows in results.items():
        total = sum(row[0]["questions"] for row in rows)
        for column, label in enumerate(("40-line pieces, BM25", "CodeRAG")):
            summary[f"{name} | {label}"] = {key: round(sum(row[column][key] * row[column]["questions"] for row in rows) / total, 3) for key in ("top 1", "top 3", "top 5", "top 10", "MRR")} | {
                "questions": total
            }
    if arguments.json:
        print(json.dumps(summary, indent=2))
    else:
        for label, values in summary.items():
            print(f"{label:34}", "  ".join(f"{key} {value:.0%}" if key != "questions" else f"n={value:.0f}" for key, value in values.items()))


if __name__ == "__main__":
    main()
