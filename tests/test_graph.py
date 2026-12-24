from __future__ import annotations

import pytest
from conftest import Make

from coderag import graph
from coderag.store import Store


def links(store: Store, kind: str = "") -> dict[tuple[str, str], bool]:
    rows = store.all("SELECT a.qualname AS src, b.qualname AS dst, e.kind, e.sure FROM edges e JOIN symbols a ON a.id = e.src JOIN symbols b ON b.id = e.dst")
    return {(row["src"], row["dst"]): bool(row["sure"]) for row in rows if row["kind"] == kind or not kind}


def test_calls_are_followed_through_imports_and_classes(shop: Store) -> None:
    calls = links(shop, "call")
    assert calls["Order.total", "add"]  # import under another name
    assert calls["Order.checkout", "Order.total"]  # self
    assert calls["Order.checkout", "Base.save"]  # self, from the base class
    assert calls["Order.checkout", "send_receipt"]  # function of an imported module
    assert calls["show", "Order.total"]  # a parameter with a type
    assert calls["test_total", "Order.total"]  # a new object
    assert links(shop, "inherit")["Order", "Base"]
    assert links(shop, "override")["Base.store", "Order.store"]


def test_names_that_only_look_alike_are_not_linked(make: Make) -> None:
    store = make(
        {
            "a.py": "import json\n\n\ndef load():\n    return json.loads('1')\n",
            "b.py": "def loads(text):\n    return text\n\n\ndef get(x):\n    return x\n",
            "c.py": "def use(thing):\n    return thing.get(1)\n",
            "d.go": 'package d\n\nimport "io"\n\nfunc Copy() {}\n\nfunc Run() { io.Copy(nil, nil) }\n',
        }
    )
    found = links(store, "call")
    assert ("load", "loads") not in found  # from the library
    assert ("use", "get") not in found  # could be any object
    assert ("Run", "Copy") not in found


def test_a_guess_is_marked_as_one(make: Make) -> None:
    store = make({"a.py": "class Printer:\n    def print_invoice(self):\n        return 1\n", "b.py": "def run(thing):\n    return thing.print_invoice()\n"})
    assert links(store, "call") == {("run", "Printer.print_invoice"): False}


@pytest.mark.parametrize(
    ("files", "link"),
    [
        ({"a.ts": "import { pay } from './b'\nexport function run() { pay() }\n", "b.ts": "export function pay() {}\n"}, ("run", "pay")),
        ({"a.ts": "import { pay } from './lib'\nexport function run() { pay() }\n", "lib/index.ts": "export { pay } from './b'\n", "lib/b.ts": "export function pay() {}\n"}, ("run", "pay")),
        ({"a.js": "const b = require('./b')\nfunction run() { b.pay() }\n", "b.js": "exports.pay = function pay() {}\n"}, ("run", "pay")),
        (
            {"go.mod": "module example.com/shop\n", "main.go": 'package main\n\nimport "example.com/shop/pay"\n\nfunc run() { pay.Charge() }\n', "pay/pay.go": "package pay\n\nfunc Charge() {}\n"},
            ("run", "Charge"),
        ),
        ({"a.go": "package a\n\ntype Shop struct{ b *box }\n\nfunc (s *Shop) Run() { s.b.open() }\n", "b.go": "package a\n\ntype box struct{}\n\nfunc (b *box) open() {}\n"}, ("Shop.Run", "box.open")),
        ({"A.java": "class A { private Printer p; void run() { p.send(); } }\n", "Printer.java": "class Printer { void send() {} }\n"}, ("A.run", "Printer.send")),
        ({"a.rs": "struct A;\nimpl A { fn run(&self) { self.go(); } fn go(&self) {} }\n"}, ("A.run", "A.go")),
        ({"a.rb": "class A\n  def run\n    charge\n    self.pay\n  end\n  def pay; end\n  def charge; end\nend\n"}, ("A.run", "A.pay")),
        ({"a.php": "<?php\nclass A { function run() { $this->pay(); } function pay() {} }\n"}, ("A.run", "A.pay")),
        (
            {"a.py": "class A:\n    def make(self) -> 'B':\n        return B()\n\n    def run(self):\n        b = self.make()\n        b.pay()\n\n\nclass B:\n    def pay(self):\n        return 1\n"},
            ("A.run", "B.pay"),
        ),
        ({"a.c": '#include "b.h"\nint run() { return pay(); }\n', "b.c": "int pay() { return 1; }\n"}, ("run", "pay")),
    ],
)
def test_calls_between_files(make: Make, files: dict[str, str], link: tuple[str, str]) -> None:
    assert links(make(files), "call").get(link) is not None


def test_symbols_are_found_by_every_way_to_write_them(shop: Store) -> None:
    for name in ("Order.total", "order.TOTAL", "total", "shop/orders.py::Order.total", "shop.orders.Order.total", "Order.total()", "Order#total"):
        found = graph.find_symbols(shop, name)
        assert found, name
        assert found[0]["qualname"] == "Order.total", name
    assert graph.find_symbols(shop, "nothing") == []


def test_reach_and_path(shop: Store) -> None:
    def id_of(name: str) -> int:
        return int(graph.find_symbols(shop, name)[0]["id"])

    found = graph.reach(shop, [id_of("add")], depth=2)
    names = {row["qualname"]: found[row["id"]][0] for row in shop.all("SELECT id, qualname FROM symbols") if row["id"] in found}
    assert names["Order.total"] == 1
    assert names["Order.checkout"] == names["show"] == names["test_total"] == 2
    way = graph.path_between(shop, id_of("Order.checkout"), id_of("add"))
    assert way == [id_of("Order.checkout"), id_of("Order.total"), id_of("add")]
    assert graph.path_between(shop, id_of("add"), id_of("Order.checkout")) == []


def test_recursion_and_circles_end(make: Make) -> None:
    store = make({"a.py": "def a():\n    b()\n\n\ndef b():\n    a()\n    b()\n\n\nclass X(Y):\n    pass\n\n\nclass Y(X):\n    def run(self):\n        self.missing()\n"})
    assert links(store, "call") == {("a", "b"): True, ("b", "a"): True}
    ids = [row["id"] for row in store.all("SELECT id FROM symbols WHERE name = 'a'")]
    assert len(graph.reach(store, ids, depth=6)) == 2


def test_much_used_code_ranks_high(shop: Store) -> None:
    ranks = {row["qualname"]: row["rank"] for row in shop.all("SELECT qualname, rank FROM symbols")}
    assert ranks["add"] > ranks["never_called"]


def test_mermaid_labels_cannot_break_out(shop: Store) -> None:
    text = graph.mermaid([{"id": 1, "qualname": 'a"] --> evil["x\n%%{init}%%', "path": "a.js", "kind": "test"}], [])
    assert len(text.strip().splitlines()) == 2
    assert text.count('"') == 2


def test_descriptions_are_shown_without_markup() -> None:
    assert graph.brief("Sends a :class:`Request <Request>` or ``None``. :param url: the address") == "Sends a Request or None."
    assert graph.brief("Adds. @param a first") == "Adds."


def test_a_type_belongs_to_the_module_it_is_named_with(make: Make) -> None:
    store = make(
        {
            "go.mod": "module example.com/shop\n",
            "web.go": 'package shop\n\nimport "net/http"\n\ntype Site struct {\n\tfiles http.FileSystem\n}\n\nfunc (s *Site) Run() { s.files.OpenFile() }\n',
            "disk/disk.go": "package disk\n\ntype FileSystem struct{}\n\nfunc (f *FileSystem) OpenFile() {}\n",
            "own.go": 'package shop\n\nimport "example.com/shop/disk"\n\ntype Own struct {\n\tfiles *disk.FileSystem\n}\n\nfunc (o *Own) Run() { o.files.OpenFile() }\n',
        }
    )
    assert links(store, "call") == {("Own.Run", "FileSystem.OpenFile"): True}


def test_code_is_not_linked_to_tests(make: Make) -> None:
    store = make(
        {
            "app.py": "from library import Client\n\n\ndef run(callback):\n    callback()\n    Client.from_settings()\n",
            "tests/test_app.py": "def callback():\n    return 1\n",
            "other.py": "class Other:\n    def from_settings(self):\n        return 1\n",
        }
    )
    assert links(store, "call") == {}
