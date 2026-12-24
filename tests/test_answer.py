from __future__ import annotations

import pytest
from conftest import Make
from fake_ai import FakeAI

from coderag import answer, llm
from coderag.answer import Source
from coderag.redact import HIDDEN, redact
from coderag.store import Store

SOURCES = [
    Source(1, "shop/orders.py", 10, 14, "Order.total", "def total(self):\n    return add_money(self.items)\n\n\nx = 1"),
    Source(2, "shop/mail.py", 1, 3, "send_receipt", "def send_receipt(order):\n    pass\n#"),
]


def test_citations_are_checked_against_the_lines() -> None:
    result = answer.check("The sum comes from `add_money` [1:11]. Then the mail is sent by `send_receipt` [2:1-3].", SOURCES)
    assert result["ok"]
    assert [(item["path"], item["start_line"], item["end_line"]) for item in result["citations"]] == [("shop/orders.py", 11, 11), ("shop/mail.py", 1, 3)]


@pytest.mark.parametrize("citation", ["[1:9]", "[1:11-15]", "[3:1]", "[1:13-11]", "[0:0]"])
def test_wrong_citations_are_found(citation: str) -> None:
    result = answer.check(f"The sum comes from there {citation}.", SOURCES)
    assert (result["valid"], result["invalid"], result["ok"]) == (0, 1, False)


def test_names_that_do_not_exist_are_found() -> None:
    result = answer.check("`Order.total` calls `apply_discount` with `a sentence, not a name` [1:10].", SOURCES)
    assert result["unknown_names"] == ["apply_discount"]
    assert not result["ok"]


def test_statements_without_a_citation_are_found() -> None:
    text = "The order adds up its items with a helper [1:11]. It also sends a pigeon to the customer afterwards.\n\n1. The mail goes out with the receipt. [2:1]"
    assert answer.check(text, SOURCES)["without_citation"] == ["It also sends a pigeon to the customer afterwards."]


def test_several_citations_in_one_bracket() -> None:
    assert answer.split_citations("Here [1:11-12, 2:3; 2:1].") == "Here [1:11-12][2:3][2:1]."
    assert answer.readable("Here [1:11-12][7:1].", [source.as_dict() for source in SOURCES]) == "Here [shop/orders.py:11-12][?:1]."


@pytest.mark.parametrize("name", list(llm.PROVIDERS))
def test_every_provider_streams_an_answer(shop: Store, monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    variable = llm.PROVIDERS[name][3]
    if variable:
        monkeypatch.setenv(variable, "key-123")
    with FakeAI(lambda prompt: "It uses `add_money` [1:23-24].") as fake:
        monkeypatch.setenv(f"{name.upper()}_BASE_URL", fake.address)
        provider = llm.choose(name, "some-model")
        assert provider
        events = list(answer.ask(shop, "how is Order.total computed", provider))
    assert [event["type"] for event in events[:2]] == ["sources", "text"]
    assert len([event for event in events if event["type"] == "text"]) > 2
    assert events[-1]["answer"] == "It uses `add_money` [1:23-24]."
    assert events[-1]["check"]["ok"], events
    path, headers, body = fake.requests[0]
    assert "some-model" in path + str(body.get("model"))
    assert ("key-123" in str(headers)) == bool(variable)
    assert "key-123" not in path + str(body)


def test_the_question_can_be_searched_wider(shop: Store) -> None:
    def reply(prompt: str) -> str:
        return "It is sent there [1:1]." if "<source" in prompt else 'Sure: {"searches": ["send receipt mail", 7], "names": ["never_called"]}'

    with FakeAI(reply) as fake:
        events = list(answer.ask(shop, "what happens after paying", llm.Provider("ollama", "openai", fake.address, "m", ""), deep=True))
    assert events[0]["searches"] == ["send receipt mail", "`never_called`"]
    assert {"send_receipt", "never_called"} <= {source["name"] for source in events[0]["sources"]}


def test_a_follow_up_question_knows_the_one_before(shop: Store) -> None:
    history = [{"role": "user", "content": "how is the receipt sent"}, {"role": "assistant", "content": "By `send_receipt` [1:1]."}]
    with FakeAI() as fake:
        events = list(answer.ask(shop, "and who calls it", llm.Provider("ollama", "openai", fake.address, "m", ""), history=history))
    assert "send_receipt" in {source["name"] for source in events[0]["sources"]}
    assert [item["role"] for item in fake.requests[0][2]["messages"]] == ["system", "user", "assistant", "user"]


def test_no_question_is_sent_when_nothing_fits(shop: Store) -> None:
    with FakeAI() as fake:
        events = list(answer.ask(shop, "zzzqqq", llm.Provider("ollama", "openai", fake.address, "m", "")))
    assert fake.requests == []
    assert events[-1]["answer"].startswith("Nothing in this project matches")


def test_secrets_stay_here(make: Make) -> None:
    key = "sk-" + "a1B2c3D4" * 5
    store = make({"pay.py": f'def pay():\n    """Pays the bill."""\n    key = """-----BEGIN PRIVATE KEY-----\nabc\ndef\n-----END PRIVATE KEY-----"""\n    return "{key}"\n'})
    with FakeAI() as fake:
        list(answer.ask(store, "how is the bill paid", llm.Provider("ollama", "openai", fake.address, "m", "")))
    sent = str(fake.requests[0][2])
    assert key not in sent
    assert "BEGIN PRIVATE KEY" not in sent
    assert f'7|     return "{HIDDEN}"' in sent  # the line numbers are still right


def test_redaction() -> None:
    assert redact("postgres://app:hunter22@db/shop") == f"postgres://app:{HIDDEN}@db/shop"
    assert HIDDEN in redact("ghp_" + "a" * 36)
    assert HIDDEN in redact('api_key = "9fK2mQ7xZ1pL8vB4nR6t"')
    for harmless in ('password = "password"', 'token = "your-token-goes-here"', "def token(self): return self.api_key", 'secret = "${SECRET_FROM_VAULT}"'):
        assert redact(harmless) == harmless


def test_errors_are_readable_and_do_not_show_the_key(monkeypatch: pytest.MonkeyPatch) -> None:
    with FakeAI(status=401) as fake:
        provider = llm.Provider("anthropic", "anthropic", fake.address, "m", "very-secret")
        with pytest.raises(llm.ProviderError, match=r"status 401. Bad key \[key\]"):
            list(llm.stream(provider, "", [{"role": "user", "content": "hi"}]))
    with pytest.raises(llm.ProviderError, match="could not be reached"):
        list(llm.stream(llm.Provider("ollama", "openai", "http://127.0.0.1:9", "m", ""), "", []))


def test_choosing_a_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    assert llm.choose() is None
    with pytest.raises(llm.ProviderError, match="Set OPENAI_API_KEY"):
        llm.choose("openai")
    with pytest.raises(llm.ProviderError, match="Unknown provider"):
        llm.choose("skynet")
    monkeypatch.setenv("GROQ_API_KEY", " k ")
    provider = llm.choose()
    assert provider and (provider.name, provider.key) == ("groq", "k")
    monkeypatch.setenv("CODERAG_PROVIDER", "ollama")
    provider = llm.choose()
    assert provider and provider.name == "ollama"
