"""Search by meaning.

The default needs no key and no download: it learns from the project itself which words appear together
(latent semantic analysis, a truncated SVD of the TF-IDF matrix). A neural model can take its place.
"""

from __future__ import annotations

import json
import math
import os
from collections import Counter
from collections.abc import Callable, Iterator
from functools import lru_cache
from typing import Any

import httpx
import numpy as np

from .redact import redact
from .store import Store
from .tokens import STOP_WORDS, query_words, words

DIMENSIONS = 128
MAX_TERMS = 60_000
#: Learn again when more than this part of the project changed. Until then, new code uses the old model.
RELEARN = 0.1

#: name -> (address, model, variable with the key)
PROVIDERS = {
    "openai": ("https://api.openai.com/v1", "text-embedding-3-small", "OPENAI_API_KEY"),
    "gemini": ("https://generativelanguage.googleapis.com/v1beta", "gemini-embedding-001", "GEMINI_API_KEY"),
    "voyage": ("https://api.voyageai.com/v1", "voyage-code-3", "VOYAGE_API_KEY"),
    "ollama": ("http://localhost:11434", "nomic-embed-text", ""),
}
Embed = Callable[[str], np.ndarray]


@lru_cache(maxsize=200_000)
def _stem(word: str) -> str:
    for ending in ("ations", "ation", "ings", "ing", "ied", "ies", "ers", "er", "ed", "es", "s", "e"):
        if word.endswith(ending) and len(word) - len(ending) >= 3:
            return word[: -len(ending)]
    return word


def _counts(text: str) -> Counter[str]:
    return Counter(_stem(word) for word in words(text) if len(word) > 1 and word not in STOP_WORDS)


class LocalModel:
    def __init__(self, terms: list[str], idf: np.ndarray, vectors: np.ndarray) -> None:
        self.terms = {term: index for index, term in enumerate(terms)}
        self.idf = idf
        self.vectors = vectors  # one row per term

    @classmethod
    def learn(cls, documents: list[Counter[str]], dimensions: int = DIMENSIONS) -> LocalModel | None:
        count = len(documents)
        frequency = Counter(term for document in documents for term in document)
        terms = [term for term, seen in frequency.most_common(MAX_TERMS) if 2 <= seen < max(count * 0.4, 3)]
        # Fewer dimensions than words, because only then words that go together end up close to each other.
        dimensions = min(dimensions, count - 1, len(terms) // 3)
        if dimensions < 4:
            return None
        idf = np.array([math.log(count / frequency[term]) for term in terms], np.float32)
        model = cls(terms, idf, np.zeros((len(terms), 0), np.float32))
        rows, columns, values = model._matrix(documents)
        by_column = np.argsort(columns, kind="stable")
        times = _product(rows, columns, values, count)
        transposed = _product(columns[by_column], rows[by_column], values[by_column], len(terms))
        # Randomized SVD: the same start every time, so the same project gives the same index.
        start = np.random.default_rng(0).standard_normal((len(terms), dimensions + 10)).astype(np.float32)
        basis = np.linalg.qr(times(start))[0]
        for _ in range(3):
            basis = np.linalg.qr(times(np.linalg.qr(transposed(basis))[0]))[0]
        _, _, right = np.linalg.svd(transposed(basis).T, full_matrices=False)
        model.vectors = right[:dimensions].T.astype(np.float32)
        return model

    def _matrix(self, documents: list[Counter[str]]) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        rows: list[int] = []
        columns: list[int] = []
        values: list[float] = []
        for index, document in enumerate(documents):
            known = [(self.terms[term], (1 + math.log(seen)) * float(self.idf[self.terms[term]])) for term, seen in document.items() if term in self.terms]
            length = math.sqrt(sum(value * value for _, value in known)) or 1.0
            rows += [index] * len(known)
            columns += [column for column, _ in known]
            values += [value / length for _, value in known]
        return np.array(rows, np.int64), np.array(columns, np.int64), np.array(values, np.float32)

    def encode(self, documents: list[Counter[str]]) -> np.ndarray:
        rows, columns, values = self._matrix(documents)
        return _normal(_product(rows, columns, values, len(documents))(self.vectors))

    def query(self, text: str) -> np.ndarray:
        found = [self.terms[term] for term in map(_stem, query_words(text)) if term in self.terms]
        total = (self.idf[found][:, None] * self.vectors[found]).sum(axis=0) if found else np.zeros(self.vectors.shape[1], np.float32)
        vector: np.ndarray = _normal(total[None])[0]
        return vector

    def save(self, store: Store) -> None:
        store.db.execute("DELETE FROM model")
        store.db.execute("INSERT INTO model VALUES (?, ?, ?)", (json.dumps(list(self.terms)), self.idf.tobytes(), self.vectors.tobytes()))

    @classmethod
    def load(cls, store: Store) -> LocalModel | None:
        row = store.one("SELECT * FROM model")
        if not row:
            return None
        terms = json.loads(row["terms"])
        return cls(terms, np.frombuffer(row["idf"], np.float32), np.frombuffer(row["vectors"], np.float32).reshape(len(terms), -1))


def _product(rows: np.ndarray, columns: np.ndarray, values: np.ndarray, size: int) -> Callable[[np.ndarray], np.ndarray]:
    """Multiplies a sparse matrix, given as sorted rows, with a dense one."""
    used, starts = np.unique(rows, return_index=True)

    def times(dense: np.ndarray) -> np.ndarray:
        result = np.zeros((size, dense.shape[1]), np.float32)
        if len(rows):
            # In parts, so that a large project does not need gigabytes at once.
            step = 2_000
            for at in range(0, len(used), step):
                first = starts[at]
                last = starts[at + step] if at + step < len(used) else len(rows)
                piece = values[first:last, None] * dense[columns[first:last]]
                result[used[at : at + step]] = np.add.reduceat(piece, starts[at : at + step] - first, axis=0)
        return result

    return times


def _normal(matrix: np.ndarray) -> np.ndarray:
    scaled: np.ndarray = matrix / (np.linalg.norm(matrix, axis=1, keepdims=True) + 1e-9)
    return scaled.astype(np.float32)


# Keeping the vectors of an index up to date


def update(store: Store, provider: str = "local", model: str = "", progress: Callable[[int, int], None] | None = None) -> None:
    settings = {"provider": provider, "model": model or (PROVIDERS[provider][1] if provider in PROVIDERS else "")}
    if provider != "local" and provider not in PROVIDERS:
        raise ValueError(f"Unknown embeddings provider {provider!r}. Choose local, {', '.join(PROVIDERS)}.")
    before = json.loads(store.meta("embeddings") or "null")
    if before != settings:
        store.db.execute("DELETE FROM vectors")
    missing = store.all("SELECT id FROM chunks WHERE id NOT IN (SELECT chunk_id FROM vectors)")
    if not missing:
        return
    total = store.all("SELECT count(*) AS n FROM chunks")[0]["n"]
    if provider == "local":
        old = LocalModel.load(store)
        if old and before == settings and len(missing) < total * RELEARN:
            ids, texts = _texts(store, only_missing=True)
            _keep(store, ids, old.encode([_counts(text) for text in texts]))
            return
        store.db.execute("DELETE FROM vectors")
        ids, texts = _texts(store)
        documents = [_counts(text) for text in texts]
        learned = LocalModel.learn(documents)
        store.db.execute("DELETE FROM model")
        if learned:
            learned.save(store)
            _keep(store, ids, learned.encode(documents))
    else:
        ids, texts = _texts(store, only_missing=True)
        size = 64
        for at in range(0, len(ids), size):
            if progress:
                progress(at, len(ids))
            batch = [redact(text)[:6000] for text in texts[at : at + size]]
            _keep(store, ids[at : at + size], _normal(_remote(provider, settings["model"], batch, "document")))
            store.db.commit()  # a stopped run goes on where it was
    store.set_meta("embeddings", json.dumps(settings))


def _texts(store: Store, only_missing: bool = False) -> tuple[list[int], list[str]]:
    where = "WHERE c.id NOT IN (SELECT chunk_id FROM vectors)" if only_missing else ""
    ids, texts = [], []
    path, lines = "", []
    for row in store.db.execute(
        "SELECT c.id, c.start_line, c.end_line, c.title, f.path, s.qualname, s.doc FROM chunks c JOIN files f ON f.id = c.file_id "
        f"LEFT JOIN symbols s ON s.id = c.symbol_id {where} ORDER BY f.path, c.start_line"
    ):
        if row["path"] != path:
            path, lines = row["path"], store.lines(row["path"]) or []
        name = f"{row['qualname']} {row['qualname']} {row['qualname']}\n{row['doc']}" if row["qualname"] else row["title"]
        ids.append(row["id"])
        texts.append(f"{name}\n" + "\n".join(lines[row["start_line"] - 1 : row["end_line"]]))
    return ids, texts


def _keep(store: Store, ids: list[int], vectors: np.ndarray) -> None:
    store.db.executemany("INSERT OR REPLACE INTO vectors VALUES (?, ?)", [(id, vector.tobytes()) for id, vector in zip(ids, vectors, strict=True)])


def embedder(store: Store) -> Embed | None:
    """How to turn a question into a vector for this index. None when it has no vectors."""
    settings = json.loads(store.meta("embeddings") or "null")
    if not settings:
        return None
    if settings["provider"] == "local":
        model = LocalModel.load(store)
        return model.query if model else None
    return lambda text: _normal(_remote(settings["provider"], settings["model"], [text], "query"))[0]


def _remote(provider: str, model: str, texts: list[str], purpose: str) -> np.ndarray:
    address, _, variable = PROVIDERS[provider]
    key = os.environ.get(variable, "") if variable else ""
    if variable and not key:
        raise RuntimeError(f"Set {variable} to use {provider} embeddings.")
    address = (os.environ.get(f"{provider.upper()}_BASE_URL") or address).rstrip("/")
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    if provider == "gemini":
        headers = {"x-goog-api-key": key}
        task = "RETRIEVAL_DOCUMENT" if purpose == "document" else "CODE_RETRIEVAL_QUERY"
        body: dict[str, Any] = {"requests": [{"model": f"models/{model}", "content": {"parts": [{"text": text or " "}]}, "taskType": task} for text in texts]}
        data = _post(f"{address}/models/{model}:batchEmbedContents", headers, body)
        found: Iterator[Any] = (item["values"] for item in data["embeddings"])
    elif provider == "ollama":
        data = _post(f"{address}/api/embed", headers, {"model": model, "input": texts})
        found = iter(data["embeddings"])
    else:
        body = {"model": model, "input": [text or " " for text in texts]}
        if provider == "voyage":
            body["input_type"] = purpose
        data = _post(f"{address}/embeddings", headers, body)
        found = (item["embedding"] for item in sorted(data["data"], key=lambda item: item["index"]))
    return np.array(list(found), np.float32)


def _post(url: str, headers: dict[str, str], body: dict[str, Any]) -> Any:
    try:
        response = httpx.post(url, headers=headers, json=body, timeout=120)
    except httpx.HTTPError as error:
        raise RuntimeError(f"{url.split('/')[2]} could not be reached: {type(error).__name__}") from None
    if response.is_error:
        raise RuntimeError(f"{url.split('/')[2]} answered with status {response.status_code}: {redact(response.text[:300])}")
    return response.json()
