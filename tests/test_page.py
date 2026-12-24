"""The web interface in a real browser. Skipped where Playwright or Chrome is missing."""

from __future__ import annotations

import os
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from conftest import SHOP, write
from fake_ai import FakeAI

from coderag.export import export
from coderag.index import refresh
from coderag.server import make_server
from coderag.store import Store

sync_api = pytest.importorskip("playwright.sync_api")


@pytest.fixture(scope="module")
def browser() -> Iterator[Any]:
    with sync_api.sync_playwright() as playwright:
        where = {"executable_path": path} if (path := os.environ.get("CODERAG_CHROME")) else {"channel": os.environ.get("CODERAG_BROWSER", "chrome")}
        try:
            started = playwright.chromium.launch(**where, args=["--no-sandbox"] if path else [])
        except sync_api.Error as error:
            if os.environ.get("CODERAG_BROWSER"):
                raise
            pytest.skip(f"no browser: {error}")
        yield started
        started.close()


@pytest.fixture(params=["desktop", "phone"])
def page(browser: Any, request: pytest.FixtureRequest) -> Iterator[Any]:
    context = browser.new_context(viewport={"width": 1280, "height": 800} if request.param == "desktop" else {"width": 360, "height": 780})
    opened = context.new_page()
    problems: list[str] = []
    opened.on("pageerror", lambda error: problems.append(str(error)))
    opened.on("console", lambda message: problems.append(message.text) if message.type in ("error", "warning") and "willReadFrequently" not in message.text else None)
    opened.set_default_timeout(8000)
    yield opened
    assert opened.evaluate("document.documentElement.scrollWidth <= innerWidth"), "the page is wider than the screen"
    context.close()
    assert problems == []


@pytest.fixture
def address(shop_in_git: Path) -> Iterator[str]:
    refresh(shop_in_git)
    server, link = make_server(shop_in_git, port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield link
    server.shutdown()
    server.server_close()


def ask(page: Any, text: str) -> None:
    page.fill("#question", text)
    page.press("#question", "Enter")


def marked(page: Any) -> bool:
    """Is there marker yellow on the map?"""
    return bool(
        page.evaluate(
            """() => { const c = document.querySelector('.wall canvas'); const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
            for (let i = 0; i < d.length; i += 4) if (d[i] === 255 && d[i + 1] === 216 && d[i + 2] === 61) return true; return false; }"""
        )
    )


def walk_through(page: Any) -> None:
    page.wait_for_selector(".wall canvas")
    assert not marked(page)
    ask(page, "charge the customer")
    page.wait_for_selector(".result >> text=Order.checkout")
    assert marked(page)
    page.click(".result >> nth=0")
    page.wait_for_selector(".code .on")
    assert "def checkout" in page.text_content(".code .on >> nth=0")
    sync_api.expect(page.locator(".code .on >> nth=0")).to_be_in_viewport()
    page.click(".code .to >> text=send_receipt")
    page.wait_for_selector(".code .on >> text=def send_receipt")
    page.click("#tab-calls")
    assert "send_receipt" in page.inner_text(".node.center")
    page.click(".node >> text=Order.checkout")
    page.wait_for_selector(".node.center >> text=Order.checkout")
    page.click(".node >> text=Order.total")
    page.wait_for_selector(".node.center >> text=Order.total")
    for spacing in ("1.5px", "0"):  # some systems have wider fonts
        page.evaluate("(spacing) => document.querySelectorAll('.tabs button').forEach((button) => { button.style.letterSpacing = spacing; })", spacing)
        edge = page.evaluate("document.querySelector('.breaks').getBoundingClientRect().right")
        assert edge <= page.viewport_size["width"], "the button runs off the screen"
    page.click(".breaks")
    page.wait_for_selector("text=If you change")
    page.wait_for_selector("text=tests/test_orders.py")
    assert marked(page)
    page.go_back()
    page.wait_for_selector(".node.center >> text=Order.total")
    page.reload()
    page.wait_for_selector(".node.center >> text=Order.total")


def test_the_page_of_the_server(page: Any, address: str, shop_in_git: Path) -> None:
    page.goto(address)
    walk_through(page)
    file = shop_in_git / "shop/mail.py"
    file.write_text(file.read_text().replace("def send_receipt", "def send_letter"))
    page.click("#changes")
    page.wait_for_selector("text=send_receipt is gone, but still used")
    assert page.is_hidden("#ask")


def test_the_exported_page(page: Any, shop: Store, tmp_path: Path) -> None:
    export(shop, tmp_path / "shop.html", link="https://example.com/blob/main")
    page.goto((tmp_path / "shop.html").as_uri())
    walk_through(page)
    assert page.is_hidden("#changes")
    assert page.get_attribute(".source", "href").startswith("https://example.com/blob/main/shop/orders.py#L")


def test_answers(page: Any, address: str, monkeypatch: pytest.MonkeyPatch) -> None:
    text = "It is charged by `Order.checkout` [1:26-28].\n\n1. Then `magic` happens [1:900].\n2. <img src=x onerror=alert(1)> **stays text** [1:27]."
    with FakeAI(lambda prompt: text) as fake:
        monkeypatch.setenv("OPENAI_API_KEY", "k")
        monkeypatch.setenv("OPENAI_BASE_URL", fake.address)
        page.goto(address)
        ask(page, "how is the customer charged")
        page.wait_for_selector("text=1 of 3 citations points to lines that were not in the code")
        assert page.locator(".cite.wrong").count() == 1
        assert page.inner_text("code.unknown") == "magic"
        assert page.locator(".answer img").count() == 0
        assert marked(page)
        page.click("button.cite >> nth=0")
        page.wait_for_selector(".code .on")
        assert page.locator(".code .on").count() == 3
        assert page.is_enabled("#tab-calls")
        ask(page, "and then")
        page.wait_for_selector("text=Start over")
        sync_api.expect(page.locator(".checks")).to_have_count(2)
        assert [item["role"] for item in fake.requests[-1][2]["messages"]] == ["system", "user", "assistant", "user"]


def test_code_is_never_run_as_part_of_the_page(page: Any, tmp_path: Path) -> None:
    evil = "<img src=x onerror=document.title='owned'>"
    files = SHOP | {"evil.js": f'// {evil}\ndescribe("{evil}", () => {{\n  run()\n}})\nfunction run() {{ return `{evil}` }}\n', "a b&c#d.py": f'def odd():\n    """{evil}"""\n    return 1\n'}
    root = write(tmp_path / "p", files).resolve()
    refresh(root)
    with Store(root) as store:
        export(store, tmp_path / "evil.html")
    page.goto((tmp_path / "evil.html").as_uri())
    ask(page, "odd")
    page.click(".result >> text=odd")
    page.wait_for_selector(".code .on")
    ask(page, "onerror")
    page.click(".result >> nth=0")
    page.wait_for_selector(".code .on")
    assert "owned" not in page.title()
    assert page.locator("main img").count() == 0
