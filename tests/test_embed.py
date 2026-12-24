from __future__ import annotations

import json
from itertools import combinations
from pathlib import Path

import pytest
from conftest import SHOP, write
from fake_ai import FakeAI

from coderag import embed
from coderag.index import refresh
from coderag.search import search
from coderag.store import Store

COLORS = "red green blue black white pink grey gold teal plum rust sand mint navy".split()


@pytest.mark.parametrize("name", list(embed.PROVIDERS))
def test_every_provider(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    root = write(tmp_path, SHOP).resolve()
    if variable := embed.PROVIDERS[name][2]:
        monkeypatch.setenv(variable, "key-123")
    with FakeAI() as fake:
        monkeypatch.setenv(f"{name.upper()}_BASE_URL", fake.address)
        refresh(root, embeddings=name)
        sent = len(fake.requests)
        assert sent == 1
        refresh(root)  # nothing changed, so nothing is sent, and the choice stays
        assert len(fake.requests) == sent
        write(root, {"shop/mail.py": "def send_letter(order):\n    return order\n"})
        refresh(root)
        assert "send_letter" in str(fake.requests[-1][2])
        assert "format_price" not in str(fake.requests[-1][2])  # only what changed
        with Store(root) as store:
            assert json.loads(store.meta("embeddings") or "")["provider"] == name
            assert search(store, "send letter")[0].symbol["name"] == "send_letter"  # type: ignore[index]
            assert any("meaning" in hit.why for hit in search(store, "send letter"))


def test_a_missing_key_is_named(tmp_path: Path) -> None:
    write(tmp_path, SHOP)
    with pytest.raises(RuntimeError, match="Set VOYAGE_API_KEY"):
        refresh(tmp_path, embeddings="voyage")
    with pytest.raises(ValueError, match="Unknown embeddings provider"):
        refresh(tmp_path, embeddings="skynet")
    refresh(tmp_path)  # and nothing is broken


def test_the_same_project_gives_the_same_model(tmp_path: Path) -> None:
    found = []
    for name in ("a", "b"):
        root = write(tmp_path / name, {f"m{at}.py": f"def {a}_{b}({b}):\n    return {a} + {b}\n" for at, (a, b) in enumerate(combinations(COLORS, 2))}).resolve()
        refresh(root)
        with Store(root) as store:
            found.append([row["vector"] for row in store.all("SELECT vector FROM vectors ORDER BY chunk_id")])
    assert found[0] == found[1]
    assert found[0]
