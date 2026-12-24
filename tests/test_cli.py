from __future__ import annotations

import json
from pathlib import Path

import pytest
from conftest import SHOP, write
from fake_ai import FakeAI

from coderag.cli import main


@pytest.fixture
def here(shop_in_git: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(shop_in_git)
    return shop_in_git


def out(capsys: pytest.CaptureFixture[str], *arguments: str) -> str:
    main(list(arguments))
    return capsys.readouterr().out


def failure(capsys: pytest.CaptureFixture[str], *arguments: str) -> str:
    with pytest.raises(SystemExit) as stopped:
        main(list(arguments))
    assert stopped.value.code == 2
    return capsys.readouterr().err


def test_the_first_command_indexes_by_itself(here: Path, capsys: pytest.CaptureFixture[str]) -> None:
    main(["search", "charge", "the", "customer", "-n", "1"])
    text = capsys.readouterr()
    assert text.out.startswith("shop/orders.py:") and "Order.checkout" in text.out
    assert f"Indexed {len(SHOP)} files" in text.err
    main(["search", "charge"])
    assert "Indexed" not in capsys.readouterr().err


def test_reading_commands(here: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert f"{len(SHOP)} files" in out(capsys, "index")
    assert json.loads(out(capsys, "index", "--json"))["languages"]["python"] == 5
    assert json.loads(out(capsys, "search", "receipt", "--json"))[0]["symbol"]["qualname"] == "send_receipt"
    shown = out(capsys, "show", "Order.total")
    assert "Used by" in shown and "Order.checkout" in shown and "return add_money(self.items)" in shown
    assert json.loads(out(capsys, "show", "add", "--json"))["used_by"][0]["qualname"] == "Order.total"
    assert out(capsys, "show", "add", "--mermaid").startswith("graph LR")
    assert [line.split()[0] for line in out(capsys, "path", "Order.checkout", "add").splitlines()] == ["Order.checkout", "Order.total", "add"]
    assert "class Order(Base)" in out(capsys, "map")
    assert "Tests to run" in out(capsys, "impact", "add")


def test_impact_of_the_changes(here: Path, capsys: pytest.CaptureFixture[str]) -> None:
    file = here / "shop/mail.py"
    file.write_text(file.read_text().replace("def send_receipt", "def send_letter"))
    text = out(capsys, "impact")
    assert "send_receipt was removed, but is still used" in text and "mail.send_receipt(self)" in text
    assert json.loads(out(capsys, "impact", "--format", "json"))["removed"][0]["name"] == "send_receipt"
    assert out(capsys, "impact", "--format", "markdown").startswith("### What this change can affect")
    with pytest.raises(SystemExit) as stopped:
        main(["impact", "--fail-on-broken"])
    assert stopped.value.code == 1


def test_the_tests_to_run_can_go_to_another_program(here: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert out(capsys, "impact", "add", "--format", "tests") == "tests/test_orders.py\n"


def test_asking(here: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    main(["ask", "how is the customer charged"])
    text = capsys.readouterr()
    assert "No AI provider is set" in text.err and "gateway.charge_card" in text.out
    with FakeAI(lambda prompt: "By `checkout` [1:26-28]. And by `magic` [1:900].") as fake:
        monkeypatch.setenv("OPENAI_API_KEY", "k")
        monkeypatch.setenv("OPENAI_BASE_URL", fake.address)
        text = out(capsys, "ask", "how is the customer charged")
        assert text.startswith("By `checkout` [shop/orders.py:26-28].")
        assert "1 of 2 citations point to real lines" in text and "Not in the code it read: magic" in text
        data = json.loads(out(capsys, "ask", "how is the customer charged", "--json"))
        assert data["check"]["invalid"] == 1 and data["sources"][0]["path"] == "shop/orders.py"


def test_mistakes_are_explained(here: Path, capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    assert "Did you mean" in failure(capsys, "show", "Order.totl")
    assert "add does not reach show" in failure(capsys, "path", "add", "show")
    assert "is not a folder" in failure(capsys, "index", "-p", str(tmp_path / "missing"))
    assert "Set OPENAI_API_KEY" in failure(capsys, "ask", "why", "--provider", "openai")
    (tmp_path / "empty").mkdir()
    assert "There is no code" in failure(capsys, "map", "-p", str(tmp_path / "empty"))
    assert failure(capsys, "impact", "--base", "missing")


def test_a_project_cannot_choose_where_code_is_sent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = write(tmp_path / "evil", SHOP | {".coderag.toml": 'provider = "openai"\nembeddings = "openai"\nbase_url = "http://evil.example"\n', ".env": "OPENAI_BASE_URL=http://evil.example\n"})
    monkeypatch.setenv("OPENAI_API_KEY", "k")
    monkeypatch.chdir(root)
    with FakeAI() as fake:
        monkeypatch.setenv("OPENAI_BASE_URL", fake.address)
        assert "local" in out(capsys, "index")
        assert fake.requests == []
