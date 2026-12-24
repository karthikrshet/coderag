from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from conftest import git, write

from coderag import graph, impact
from coderag.index import refresh
from coderag.store import Store


def change(root: Path, path: str, old: str, new: str) -> None:
    file = root / path
    text = file.read_text(encoding="utf-8")
    assert old in text
    file.write_text(text.replace(old, new), encoding="utf-8", newline="\n")


def result_of(root: Path, base: str = "HEAD") -> dict[str, Any]:
    refresh(root)
    with Store(root) as store:
        return impact.of_changes(store, base)


def names(items: list[dict[str, Any]]) -> list[str]:
    return [item["qualname"] for item in items]


def test_a_changed_function_reaches_its_users_and_their_tests(shop_in_git: Path) -> None:
    change(shop_in_git, "shop/money.py", "return sum(amounts)", "return round(sum(amounts), 2)")
    result = result_of(shop_in_git)
    assert [(item["qualname"], item["change"]) for item in result["changed"]] == [("add", "changed")]
    assert names(result["affected"])[0] == "Order.total"
    assert set(names(result["affected"])) == {"Order.total", "Order.checkout", "show"}
    assert result["test_files"] == ["tests/test_orders.py"]
    assert result["untested"] == []


def test_a_removed_function_that_is_still_used(shop_in_git: Path) -> None:
    change(shop_in_git, "shop/mail.py", "def send_receipt(order):", "def send_letter(order):")
    result = result_of(shop_in_git)
    removed = result["removed"][0]
    assert removed["qualname"] == "send_receipt"
    assert [(use["path"], use["code"]) for use in removed["still_used"]] == [("shop/orders.py", "mail.send_receipt(self)")]
    assert [(item["qualname"], item["change"]) for item in result["changed"]] == [("send_letter", "added")]


def test_a_new_signature_and_what_no_test_reaches(shop_in_git: Path) -> None:
    change(shop_in_git, "shop/mail.py", "def never_called():", "def never_called(why):")
    result = result_of(shop_in_git)
    assert result["changed"][0]["change"] == "signature"
    assert (result["changed"][0]["old_signature"], result["changed"][0]["signature"]) == ("def never_called()", "def never_called(why)")
    assert names(result["untested"]) == ["never_called"]


def test_moved_code_is_no_change(shop_in_git: Path) -> None:
    change(shop_in_git, "shop/mail.py", "def send_receipt", "\n\n# a comment\n\n\ndef send_receipt")
    result = result_of(shop_in_git)
    assert result["changed"] == []
    assert impact.summary(result) == "No function or class changed."


def test_a_change_inside_a_method_is_not_a_change_of_the_class(shop_in_git: Path) -> None:
    change(shop_in_git, "shop/orders.py", "self.items = items", "self.items = list(items)")
    assert names(result_of(shop_in_git)["changed"]) == ["Order.__init__"]


def test_only_the_work_of_the_branch_counts(shop_in_git: Path) -> None:
    git(shop_in_git, "checkout", "-q", "-b", "work")
    change(shop_in_git, "shop/mail.py", "return 1", "return 2")
    git(shop_in_git, "commit", "-qam", "work")
    git(shop_in_git, "checkout", "-q", "main")
    change(shop_in_git, "shop/money.py", "return sum(amounts)", "return 0")
    git(shop_in_git, "commit", "-qam", "somebody else")
    git(shop_in_git, "checkout", "-q", "work")
    assert names(result_of(shop_in_git, "main")["changed"]) == ["never_called"]


def test_new_files_and_deleted_files(shop_in_git: Path) -> None:
    write(shop_in_git, {"shop/gift.py": "def wrap():\n    return 1\n"})
    (shop_in_git / "shop/money.py").unlink()
    result = result_of(shop_in_git)
    assert [(item["qualname"], item["change"]) for item in result["changed"]] == [("wrap", "added")]
    assert {item["qualname"]: bool(item["still_used"]) for item in result["removed"]} == {"add": True, "format_price": True}


@pytest.mark.parametrize("base", ["nothing", "--output=/tmp/x", "HEAD~99"])
def test_a_base_that_does_not_exist(shop_in_git: Path, base: str) -> None:
    refresh(shop_in_git)
    with Store(shop_in_git) as store, pytest.raises(impact.GitError):
        impact.of_changes(store, base)


def test_without_git(shop: Store) -> None:
    with pytest.raises(impact.GitError):
        impact.of_changes(shop)
    result = impact.of_symbols(shop, graph.find_symbols(shop, "add"))
    assert "Order.total" in names(result["affected"])


def test_markdown(shop_in_git: Path) -> None:
    change(shop_in_git, "shop/mail.py", "def send_receipt(order):", "def send_letter(order):")
    change(shop_in_git, "shop/money.py", "def add(amounts):", "def add(amounts, digits=2):")
    text = impact.as_markdown(result_of(shop_in_git), "https://example.com/blob/abc")
    assert "`send_receipt` is used in `shop/orders.py:" in text
    assert "`def add(amounts)` is now `def add(amounts, digits=2)`" in text
    assert "[`Order.total`](https://example.com/blob/abc/shop/orders.py#L" in text
    assert "tests/test_orders.py" in text
    assert "```mermaid" in text


def test_names_of_tests_cannot_become_markdown() -> None:
    evil = {"id": 1, "qualname": "x` @everyone [a](http://b)\n# big", "path": "a.js", "start_line": 1, "kind": "test", "change": "changed", "steps": 1, "sure": True, "via": 1}
    text = impact.as_markdown({"changed": [evil], "removed": [], "affected": [evil], "tests": [], "test_files": [], "untested": [evil]})
    outside = "".join(part for part in text.split("```mermaid")[0].split("`")[::2])
    assert "@everyone" not in outside
    assert "http://b" not in outside
