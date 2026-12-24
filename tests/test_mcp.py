from __future__ import annotations

import io
import json
from typing import Any

import pytest

from coderag.mcp import TOOLS, Server, serve
from coderag.store import Store


@pytest.fixture
def server(shop: Store) -> Server:
    return Server(shop.root)


def call(server: Server, tool: str, **arguments: Any) -> tuple[str, bool]:
    reply = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": arguments}})
    assert reply
    return reply["result"]["content"][0]["text"], reply["result"].get("isError", False)


def test_every_tool(server: Server) -> None:
    text, error = call(server, "search_code", query="charge the customer", limit=2)
    assert text.startswith("shop/orders.py:") and "gateway.charge_card" in text and not error
    text, _ = call(server, "get_symbol", name="Order.total")
    assert "return add_money(self.items)" in text and "Used by:" in text and "Order.checkout" in text and "Uses:" in text
    text, _ = call(server, "impact", symbol="add")
    assert "Order.total" in text and "tests/test_orders.py" in text
    text, _ = call(server, "project_map")
    assert "shop/orders.py" in text and "class Order(Base)" in text
    text, _ = call(server, "find_path", start="Order.checkout", goal="add")
    assert [next(name for name in ("Order.checkout", "Order.total", "add") if name in line) for line in text.splitlines()] == ["Order.checkout", "Order.total", "add"]
    text, _ = call(server, "read_lines", path="shop/money.py", start=1, end=2)
    assert '"""Amounts of money."""' in text


def test_the_index_follows_the_files(server: Server) -> None:
    (server.root / "shop" / "gift.py").write_text("def wrap_gift():\n    return 1\n")
    assert "shop/gift.py" in call(server, "get_symbol", name="wrap_gift")[0]


@pytest.mark.parametrize(
    ("name", "arguments", "message"),
    [
        ("nothing", {}, "There is no tool 'nothing'"),
        ("search_code", {}, "query is required"),
        ("search_code", {"query": "  "}, "query is required"),
        ("search_code", {"query": 5}, "has to be of type string"),
        ("search_code", {"query": "a", "limit": 1000}, "between 1 and 20"),
        ("search_code", {"query": "a", "limit": True}, "has to be of type integer"),
        ("search_code", {"query": "a", "page": 2}, "Unknown argument: page"),
        ("get_symbol", {"name": "missing_thing"}, "missing_thing"),
        ("read_lines", {"path": "../../etc/passwd"}, "is not in the index"),
        ("read_lines", {"path": "/etc/passwd"}, "is not in the index"),
        ("impact", {"base": "--output=x"}, "is not a branch or commit"),
    ],
)
def test_wrong_calls_get_an_answer_the_model_can_use(server: Server, name: str, arguments: dict[str, Any], message: str) -> None:
    text, error = call(server, name, **arguments)
    assert error
    assert message in text


def test_the_protocol(server: Server) -> None:
    lines = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": "two", "method": "tools/list"},
        {"jsonrpc": "2.0", "id": 3, "method": "ping"},
        {"jsonrpc": "2.0", "id": 4, "method": "resources/list"},
        [1, 2],
        {"id": 5},
    ]
    target = io.StringIO()
    serve(server.root, io.StringIO("\n".join([*map(json.dumps, lines), "{broken", ""])), target)
    replies = [json.loads(line) for line in target.getvalue().splitlines()]
    assert replies[0]["result"]["protocolVersion"] == "2025-06-18"
    assert replies[1]["id"] == "two" and {tool["name"] for tool in replies[1]["result"]["tools"]} == {tool["name"] for tool in TOOLS}
    assert replies[2] == {"jsonrpc": "2.0", "id": 3, "result": {}}
    assert replies[3]["error"]["code"] == -32601
    assert replies[-1]["error"]["code"] == -32700
    assert replies[-2]["error"]["code"] == -32600
