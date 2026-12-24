from __future__ import annotations

from pathlib import Path

import pytest

from coderag.languages import LANGUAGES, language_of
from coderag.parse import parse

SAMPLES = Path(__file__).parent / "samples"

#: file -> some of its symbols, calls (who>what), base classes, and imports
EXPECTED = {
    "shop.py": ("class Order 13-23, method Order.checkout 20-23, function helper 31-31", "Order.checkout>self.save, Order.total>add_money", "Order>Base", ".money:add"),
    "app.js": ("function listen 4-4, method app.handle 6-6, method Queue.push 7-7", "create>listen, Queue.push>this.flush", "", "./router:"),
    "view.jsx": ("function Total 2-2, function Price 3-3", "Total>useCart, Total>Price", "", "./cart:useCart"),
    "cart.ts": ("interface Cart 5-5, enum Status 7-7, method CartService.add 12-12", "CartService.add>this.notify", "CartService>BaseService, CartService>Closeable", "./money:Money"),
    "server.go": ("struct Server 9-9, method Server.Handle 14-18, function NewServer 22-22", "Server.Handle>s.log, Server.Handle>pay.Charge", "", "example.com/shop/payments:"),
    "lib.rs": ("struct Account 4-4, trait Ledger 6-6, method Account.post 12-12", "Account.post>self.check, Account.check>helper", "", "crate::money:Money"),
    "Invoice.java": ("class Invoice 6-17, method Invoice.print 12-12", "Invoice.print>render, Invoice.print>printer.send", "Invoice>Document, Invoice>Printable", "shop.money:Money"),
    "Player.kt": ("class Player 6-9, method Player.jump 7-7, function start 17-17", "Player.jump>play, start>Player", "Player>Entity, Player>Movable", "game.audio:Sound"),
    "Bank.scala": ("class Bank 6-9, trait Audited 12-12, method Bank.open 7-7", "Bank.open>check", "Bank>Institution, Bank>Audited", "bank.money:Money"),
    "list.c": ("struct node 4-4, function push 7-9, function size 11-11", "push>make, size>size", "", "list.h:*"),
    "engine.cpp": ("class Engine 5-9, method Engine.update 11-11", "Engine.step>update, Engine.update>render", "Engine>Base", "engine.hpp:*"),
    "Basket.cs": ("class Basket 5-10, interface IBasket 11-11, method Basket.Sum 8-8", "Basket.Basket>Reset, Basket.Reset>store.Save", "Basket>Entity, Basket>IBasket", "Shop:Money"),
    "ticket.rb": ("module Shop 3-21, class Shop.Ticket 5-20, method Shop.Ticket.find 15-17", "Shop.Ticket.sell>charge, Shop.Ticket.sell>Mailer.deliver", "Shop.Ticket>Base", "money:*"),
    "Mailer.php": ("class Mailer 7-17, trait Logs 20-20, function deliver 21-21", "Mailer.send>$this.log, Mailer.send>deliver", "Mailer>Base, Mailer>Sender", "App.Money:Price"),
    "Playlist.swift": ("class Playlist 4-8, struct Song 10-10, interface Playable 11-11", "Playlist.load>self.sort, start>Playlist", "Playlist>Collection, Song>Playable", ""),
    "deploy.sh": ("function build 5-8, function clean 10-10", "build>clean", "", "./lib.sh:*"),
    "game.lua": ("method M.start 5-8, method M.stop 10-10, function helper 12-12", "M.start>M.load, M.stop>helper", "", "lib.util:"),
}


def items(text: str) -> set[str]:
    return {item for item in text.split(", ") if item}


@pytest.mark.parametrize("name", EXPECTED)
def test_every_language(name: str) -> None:
    language = language_of(name)
    assert language
    parsed = parse((SAMPLES / name).read_text(encoding="utf-8"), language)

    def owner(position: int) -> str:
        return parsed.symbols[position].qualname if position >= 0 else ""

    symbols, calls, bases, imports = map(items, EXPECTED[name])
    assert symbols <= {f"{item.kind} {item.qualname} {item.start_line}-{item.end_line}" for item in parsed.symbols}
    assert calls <= {f"{owner(ref.owner)}>{ref.receiver + '.' if ref.receiver else ''}{ref.name}" for ref in parsed.references if ref.kind == "call"}
    assert bases <= {f"{owner(ref.owner)}>{ref.name}" for ref in parsed.references if ref.kind == "inherit"}
    assert imports <= {f"{item.module}:{item.name}" for item in parsed.imports}


def test_no_language_is_untested() -> None:
    tested = {language_of(name) for name in EXPECTED} | {"tsx"}
    assert tested >= {language.name for language in LANGUAGES}


def test_descriptions_and_signatures() -> None:
    parsed = parse('def pay(\n    amount: int,\n    currency="EUR",\n) -> bool:\n    """Takes the money.\n\n    More.\n    """\n    return True\n', "python")
    pay = parsed.symbols[0]
    assert pay.signature == 'def pay( amount: int, currency="EUR", ) -> bool'
    assert pay.doc.startswith("Takes the money.")
    commented = parse("// Pay takes the money.\n// It is slow.\nfunc Pay(amount int) bool { return true }\n", "go")
    assert commented.symbols[0].doc == "Pay takes the money. It is slow."


def test_broken_code_still_gives_the_rest() -> None:
    parsed = parse("def good():\n    return 1\n\ndef broken(:\n    pass\n\ndef also_good():\n    return 2\n", "python")
    assert {"good", "also_good"} <= {item.name for item in parsed.symbols}


def test_javascript_tests_and_routes_have_a_name() -> None:
    parsed = parse("describe('cart', () => { it('adds an item', () => { add(1) }) })\napp.get('/users/:id', (req, res) => { find(req) })\n", "javascript")
    names = {(item.kind, item.name) for item in parsed.symbols}
    assert ("test", "adds an item") in names
    assert any(kind == "route" and "/users/:id" in name for kind, name in names)


def test_deeply_nested_code_does_not_crash() -> None:
    parse("x = " + "(" * 3000 + "1" + ")" * 3000 + "\n", "python")
    parse("a" + ".b()" * 3000 + "\n", "javascript")
