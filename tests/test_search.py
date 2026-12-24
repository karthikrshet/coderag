from __future__ import annotations

from itertools import permutations

import pytest
from conftest import Make

from coderag.search import search
from coderag.store import Store
from coderag.tokens import identifiers, query_words, words


def names(store: Store, question: str, **options: object) -> list[str]:
    return [hit.symbol["qualname"] if hit.symbol else hit.title for hit in search(store, question, **options)]  # type: ignore[arg-type]


def test_finds_code_by_what_it_does(shop: Store) -> None:
    assert names(shop, "where is the customer charged")[0] == "Order.checkout"
    assert names(shop, "send an email with the receipt")[0] == "send_receipt"
    assert names(shop, "add up money")[0] == "add"


@pytest.mark.parametrize("question", ["Order.total", "`Order.total`", "what does Order.total do", "order.total()"])
def test_finds_code_by_name(shop: Store, question: str) -> None:
    assert names(shop, question)[0] == "Order.total"


def test_documentation_is_found_by_its_heading(shop: Store) -> None:
    hit = search(shop, "how long do refunds take")[0]
    assert (hit.path, hit.start_line) == ("README.md", 5)
    assert "Refunds" in hit.title


def test_tests_come_later_unless_they_are_wanted(shop: Store) -> None:
    assert names(shop, "order total")[0] != "test_total"
    assert "test_total" not in names(shop, "order total", tests=False)
    assert names(shop, "order total", tests=True) == ["test_total"]


def test_a_folder_can_be_chosen(shop: Store) -> None:
    assert {hit.path for hit in search(shop, "order", path="shop/mail")} == {"shop/mail.py"}


@pytest.mark.parametrize("question", ["", "   ", "?!", '"', "a AND OR NOT NEAR(", "'; DROP TABLE files; --", "*", "col:name", "x" * 5000])
def test_strange_questions_do_no_harm(shop: Store, question: str) -> None:
    search(shop, question)
    assert shop.stats()["files"] == 6


def test_the_cited_lines_are_the_real_ones(shop: Store) -> None:
    for hit in search(shop, "order total money receipt", 20):
        assert hit.text == "\n".join(shop.lines(hit.path, hit.start_line, hit.end_line) or [])


def test_words_that_are_never_used_together_can_mean_the_same(make: Make) -> None:
    """The local model learns from the project that `basket` goes with `cart`."""
    subjects = ["basket cart shop", "journal line file", "color pixel screen", "engine wheel road", "letter stamp post", "river boat sail"]
    files = {
        f"{group}_{at}.py": f"def step_{a}_{at}({a}, {b}):\n    return {a} + {b} + {c}\n"
        for group, subject in enumerate(subjects)
        for at, (a, b, c) in enumerate(permutations(subject.split()))
    }
    files["target.py"] = "def empty_cart(cart):\n    return cart.clear()\n"
    store = make(files)
    assert any("meaning" in hit.why for hit in search(store, "basket"))
    assert "empty_cart" in names(store, "basket", limit=20)


def test_splitting_words() -> None:
    assert words("getUserById") == ["get", "user", "by", "id", "getuserbyid"]
    assert words("HTTP_PROXY2") == ["http", "proxy", "2", "httpproxy2"]
    assert query_words("where is the session created?") == ["session", "created"]
    assert query_words("what is it") == ["what", "is", "it"]
    assert identifiers("how does Session.request use get_adapter and HTTPAdapter?") == ["Session.request", "get_adapter", "HTTPAdapter"]
