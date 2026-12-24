from __future__ import annotations

import subprocess
import textwrap
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from coderag.index import refresh
from coderag.store import Store

SHOP = {
    "shop/__init__.py": "from .orders import Order\n",
    "shop/money.py": '''
        """Amounts of money."""


        def add(amounts):
            """Adds up amounts of money."""
            return sum(amounts)


        def format_price(amount, currency="EUR"):
            return f"{amount} {currency}"
        ''',
    "shop/orders.py": '''
        from . import mail
        from .money import add as add_money, format_price


        class Base:
            def save(self):
                """Writes the record to the database."""
                return self.store()

            def store(self):
                raise NotImplementedError


        class Order(Base):
            """One order of a customer."""

            def __init__(self, items):
                self.items = items

            def store(self):
                return len(self.items)

            def total(self):
                return add_money(self.items)

            def checkout(self, gateway):
                """Charges the customer and sends the receipt."""
                gateway.charge_card(self.total())
                self.save()
                mail.send_receipt(self)


        def show(order: Order):
            return format_price(order.total())
        ''',
    "shop/mail.py": '''
        def send_receipt(order):
            """Sends an e-mail with the receipt."""
            return order


        def never_called():
            return 1
        ''',
    "tests/test_orders.py": """
        from shop.orders import Order


        def test_total():
            assert Order([1, 2]).total() == 3
        """,
    "README.md": "# Shop\n\nHow to run it.\n\n## Refunds\n\nRefunds take five days.\n",
}


@pytest.fixture(autouse=True)
def alone(monkeypatch: pytest.MonkeyPatch, tmp_path_factory: pytest.TempPathFactory) -> None:
    """No key and no proxy of the computer may change a test."""
    from coderag import embed, llm

    for _, _, _, variable in llm.PROVIDERS.values():
        if variable:
            monkeypatch.delenv(variable, raising=False)
    for name in [*llm.PROVIDERS, *embed.PROVIDERS]:
        monkeypatch.delenv(f"{name.upper()}_BASE_URL", raising=False)
    for name in ("VOYAGE_API_KEY", "CODERAG_PROVIDER", "CODERAG_MODEL", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("NO_COLOR", "1")
    monkeypatch.setenv("CODERAG_CACHE", str(tmp_path_factory.mktemp("cache")))


def write(root: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text).lstrip("\n"), encoding="utf-8", newline="\n")
    return root


def git(root: Path, *arguments: str) -> str:
    settings = ["-c", "user.name=Test", "-c", "user.email=test@example.com", "-c", "commit.gpgsign=false", "-c", "core.autocrlf=false"]
    return subprocess.run(["git", "-C", str(root), *settings, *arguments], check=True, capture_output=True, text=True).stdout


Make = Callable[[dict[str, str]], Store]


@pytest.fixture
def make(tmp_path: Path) -> Iterator[Make]:
    """Writes files, indexes them, and opens the index."""
    stores: list[Store] = []

    def build(files: dict[str, str]) -> Store:
        root = write(tmp_path / "project", files)
        refresh(root)
        stores.append(Store(root.resolve()))
        return stores[-1]

    yield build
    for store in stores:
        store.close()


@pytest.fixture
def shop(make: Make) -> Store:
    return make(SHOP)


@pytest.fixture
def shop_in_git(tmp_path: Path) -> Path:
    root = write(tmp_path / "shop", SHOP).resolve()
    git(root, "init", "-q", "-b", "main")
    git(root, "add", ".")
    git(root, "commit", "-q", "-m", "first")
    return root
