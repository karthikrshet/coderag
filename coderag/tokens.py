"""Splits code and questions into the words that search compares."""

from __future__ import annotations

import re
from functools import lru_cache

_WORDS = re.compile(r"[^\W_]+(?:_+[^\W_]+)*|\d+", re.UNICODE)
_PARTS = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+|[^\W\d_a-zA-Z]+")

#: Words of a question that say nothing about the code.
STOP_WORDS = frozenset(
    "a an and are as at be been being but by can could did do does doing for from get gets had has have having how i if in "
    "into is it its me my of on or our shall should show so than that the their them then there these they this those to "
    "us was we were what when where which while who whom why will with would you your happens happen used using use uses "
    "code implemented implement implementation defined definition work works explain tell find please".split()
)


@lru_cache(maxsize=200_000)
def _split(word: str) -> tuple[str, ...]:
    parts = tuple(part.lower() for part in _PARTS.findall(word))
    return (*parts, "".join(parts)) if len(parts) > 1 else parts


def words(text: str) -> list[str]:
    """`getUserById` and `get_user_by_id` both give get, user, by, id and the whole name."""
    return [part for word in _WORDS.findall(text) for part in _split(word)]


def query_words(text: str) -> list[str]:
    everything = list(dict.fromkeys(words(text)))
    useful = [word for word in everything if word not in STOP_WORDS and (len(word) > 1 or word.isdigit())]
    return useful or everything


def identifiers(text: str) -> list[str]:
    """Names in a question that look like code: `Session.request`, get_user, HTTPAdapter, `run`."""
    quoted = [name.rstrip("()") for name in re.findall(r"`([^`\s]+)`", text)]
    shaped = [
        name.rstrip("()")
        for name in re.findall(r"[A-Za-z_$][\w$]*(?:(?:\.|::|#)[A-Za-z_$][\w$]*)*(?:\(\))?", text)
        if name.endswith("()") or "_" in name.strip("_") or "." in name or "::" in name or re.search(r"[a-z][A-Z]|[A-Z]{2,}[a-z]", name)
    ]
    capital = [name for name in re.findall(r"(?<=\s)[A-Z][a-z]+\b(?!\.\w)", text) if name.lower() not in STOP_WORDS]
    return list(dict.fromkeys(quoted + shaped + capital))
