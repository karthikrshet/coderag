"""Cuts a file into pieces that make sense alone: one function, one class header, one section."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .parse import CONTAINERS, Parsed

MAX_LINES = 140
WINDOW = 90
OVERLAP = 10


@dataclass
class Chunk:
    start_line: int
    end_line: int
    symbol: int  # position in Parsed.symbols, or -1
    title: str = ""


def chunks_of(text: str, parsed: Parsed) -> list[Chunk]:
    lines = text.splitlines()
    if not parsed.symbols:
        if parsed.language == "markdown":
            return _sections(lines)
        limit = 600 if parsed.language == "config" else len(lines)
        return [Chunk(start, end, -1) for start, end in _windows(1, min(len(lines), limit)) if _useful(lines, start, end)]

    chunks: list[Chunk] = []
    covered = [False] * (len(lines) + 2)
    for position, symbol in enumerate(parsed.symbols):
        start, end = symbol.start_line, min(symbol.end_line, len(lines))
        if symbol.kind in CONTAINERS or symbol.kind in ("test", "block"):
            inner = [other.start_line for other in parsed.symbols if other is not symbol and start < other.start_line <= end and (other.kind not in CONTAINERS or symbol.kind not in CONTAINERS)]
            end = max(start, min(inner) - 1) if inner else end
        chunks += [Chunk(a, b, position) for a, b in _windows(start, end)]
        for line in range(start, end + 1):
            covered[line] = True

    # What is left: imports, constants, and code that runs when the file loads.
    start = 0
    for line in range(1, len(lines) + 2):
        free = line <= len(lines) and not covered[line]
        if free and not start:
            start = line
        elif not free and start:
            chunks += [Chunk(a, b, -1) for a, b in _windows(start, line - 1) if _useful(lines, a, b)]
            start = 0
    return chunks


def _windows(start: int, end: int) -> list[tuple[int, int]]:
    if end - start + 1 <= MAX_LINES:
        return [(start, end)] if end >= start else []
    return [(at, min(at + WINDOW - 1, end)) for at in range(start, end - OVERLAP + 1, WINDOW - OVERLAP)]


def _useful(lines: list[str], start: int, end: int) -> bool:
    return sum(1 for line in lines[start - 1 : end] if re.search(r"\w", line)) >= 2


def _sections(lines: list[str]) -> list[Chunk]:
    """Markdown: one piece per heading, with the headings above it as its title."""
    chunks: list[Chunk] = []
    trail: list[tuple[int, str]] = []
    start, fenced = 1, False

    def close(end: int) -> None:
        title = " > ".join(name for _, name in trail)
        chunks.extend(Chunk(a, b, -1, title) for a, b in _windows(start, end) if _useful(lines, a, b))

    for number, line in enumerate(lines, 1):
        if re.match(r"\s*(```|~~~)", line):
            fenced = not fenced
        heading = None if fenced else re.match(r"(#{1,6})\s+(.+?)\s*#*$", line)
        if heading:
            close(number - 1)
            level = len(heading[1])
            trail = [item for item in trail if item[0] < level] + [(level, heading[2])]
            start = number
    close(len(lines))
    return chunks
