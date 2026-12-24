"""Writes a project as one HTML file, with search, code, links and change impact, and no server."""

from __future__ import annotations

import base64
import gzip
import hashlib
import json
import re
from pathlib import Path
from typing import Any

import numpy as np

from .embed import LocalModel
from .graph import brief
from .redact import redact
from .store import Store
from .tokens import STOP_WORDS
from .views import project

WEB = Path(__file__).parent / "web"
#: With more words and pieces than this, the page would be too large. It then searches by words only.
MAX_VECTORS = 20_000


def _small(vectors: np.ndarray) -> tuple[list[float], str]:
    """One byte for each number. The scale brings a row back to its size."""
    top = np.abs(vectors).max(axis=1, keepdims=True)
    top[top == 0] = 1
    data = np.round(vectors / top * 127).astype(np.int8)
    return [round(float(value) / 127, 6) for value in top[:, 0]], base64.b64encode(data.tobytes()).decode()


def _model(store: Store, chunks: list[int]) -> dict[str, Any] | None:
    settings = json.loads(store.meta("embeddings") or "null")
    model = LocalModel.load(store) if settings and settings["provider"] == "local" else None
    if not model or len(chunks) + len(model.terms) > MAX_VECTORS:
        return None
    kept = {row["chunk_id"]: row["vector"] for row in store.all("SELECT chunk_id, vector FROM vectors")}
    size = model.vectors.shape[1]
    rows = np.stack([np.frombuffer(kept[id], np.float32) if id in kept else np.zeros(size, np.float32) for id in chunks])
    scale, vectors = _small(model.vectors)
    # The rows of the pieces have length one, so one scale fits all of them well enough to compare.
    pieces = base64.b64encode(np.round(np.clip(rows, -1, 1) * 127).astype(np.int8).tobytes()).decode()
    return {"size": size, "terms": list(model.terms), "idf": [round(float(value), 3) for value in model.idf], "scale": scale, "vectors": vectors, "chunks": pieces}


def data_of(store: Store, link: str = "") -> dict[str, Any]:
    files = store.all("SELECT id, path, language, text, is_test FROM files ORDER BY id")
    place = {row["id"]: at for at, row in enumerate(files)}
    chunks = store.all("SELECT id, file_id, symbol_id, start_line, end_line, title FROM chunks ORDER BY id")
    return {
        "project": project(store) | {"ai": None, "git": False},
        "link": link.rstrip("/"),
        "files": [{"path": row["path"], "language": row["language"], "text": redact(row["text"]), "is_test": bool(row["is_test"])} for row in files],
        "symbols": [
            [
                row["id"],
                place[row["file_id"]],
                row["name"],
                row["qualname"],
                row["kind"],
                redact(row["signature"]),
                redact(brief(row["doc"])),
                row["start_line"],
                row["end_line"],
                round(row["rank"], 4),
            ]
            for row in store.all("SELECT * FROM symbols ORDER BY id")
        ],
        "edges": [list(row) for row in store.all("SELECT src, dst, kind, sure, line FROM edges")],
        "chunks": [[place[row["file_id"]], row["symbol_id"] or 0, row["start_line"], row["end_line"], row["title"]] for row in chunks],
        "model": _model(store, [row["id"] for row in chunks]),
        "stop_words": sorted(STOP_WORDS),
    }


def _script() -> str:
    """The modules of the page as one module."""
    parts = [(WEB / name).read_text(encoding="utf-8") for name in ("offline.js", "highlight.js", "wall.js", "app.js")]
    return "\n".join(re.sub(r"^export (?=function|class|const)", "", re.sub(r'^import .*? from "\./.*?";\n', "", part, flags=re.M), flags=re.M) for part in parts)


def _hash(text: str) -> str:
    return f"'sha256-{base64.b64encode(hashlib.sha256(text.encode()).digest()).decode()}'"


def page(store: Store, link: str = "") -> str:
    if link and not re.match(r"https?://", link):
        raise ValueError("--link must be an address that starts with https://")
    data = base64.b64encode(gzip.compress(json.dumps(data_of(store, link), ensure_ascii=False, separators=(",", ":")).encode(), mtime=0)).decode()
    script, style = _script(), (WEB / "style.css").read_text(encoding="utf-8")
    icon = f"data:image/svg+xml;base64,{base64.b64encode((WEB / 'icon.svg').read_bytes()).decode()}"
    policy = f"default-src 'none'; script-src {_hash(script)}; style-src {_hash(style)}; img-src data:; base-uri 'none'; form-action 'none'"
    html = (WEB / "index.html").read_text(encoding="utf-8")
    for old, new in (
        ('<meta charset="utf-8" />', f'<meta charset="utf-8" />\n    <meta http-equiv="Content-Security-Policy" content="{policy}" />'),
        ('<link rel="stylesheet" href="style.css" />', f"<style>{style}</style>"),
        ('<script src="app.js" type="module"></script>', f'<script type="text/plain" id="data">{data}</script>\n    <script type="module">{script}</script>'),
    ):
        if html.count(old) != 1:
            raise RuntimeError(f"index.html has no single {old}")
        html = html.replace(old, new)
    return html.replace('"icon.svg"', f'"{icon}"')


def export(store: Store, target: Path, link: str = "") -> tuple[Path, int]:
    """Gives back the file and its size. Without .html at the end, `target` is a folder for the file."""
    html = page(store, link)
    if target.suffix != ".html":
        target = target / "index.html"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(html, encoding="utf-8", newline="\n")
    return target, len(html.encode())
