"""
Chunking strategies.

AST chunking (default): one chunk per function/method/class, using the
real line ranges tree-sitter reported -- these are the units retrieval
should hit, since they're independently meaningful and directly citable
(file path + start/end line).

Sliding window: line-based fallback for files with no structural
symbols (config files, or languages without a structural parser yet).
"""

from __future__ import annotations

from dataclasses import dataclass

from app.parsers.base import ParseResult, Symbol


@dataclass
class Chunk:
    content: str
    chunk_type: str  # function | method | class | interface | window
    symbol_name: str | None
    start_line: int
    end_line: int


def _lines(source: str) -> list[str]:
    return source.split("\n")


def ast_chunk(parse_result: ParseResult) -> list[Chunk]:
    """One chunk per top-level extracted symbol (class bodies are NOT
    duplicated inside their methods -- each method is its own chunk, and
    the class chunk covers only the class signature + docstring + any
    non-method body, giving citation-friendly line ranges without huge
    overlapping blobs)."""
    src_lines = _lines(parse_result.source)
    chunks: list[Chunk] = []

    # sort by start_line so class bodies are trimmed against their first
    # child method for a tighter class-level chunk.
    methods_by_parent: dict[str, list[Symbol]] = {}
    for sym in parse_result.symbols:
        if sym.parent:
            methods_by_parent.setdefault(sym.parent, []).append(sym)

    for sym in parse_result.symbols:
        if sym.kind == "class" and sym.name in methods_by_parent:
            first_method_line = min(m.start_line for m in methods_by_parent[sym.name])
            end_line = max(sym.start_line, first_method_line - 1)
        else:
            end_line = sym.end_line

        content = "\n".join(src_lines[sym.start_line - 1 : end_line])
        if not content.strip():
            continue
        chunks.append(
            Chunk(
                content=content,
                chunk_type=sym.kind,
                symbol_name=sym.name if not sym.parent else f"{sym.parent}.{sym.name}",
                start_line=sym.start_line,
                end_line=end_line,
            )
        )

    return chunks


def sliding_window_chunk(source: str, window_lines: int = 60, overlap: int = 10) -> list[Chunk]:
    src_lines = _lines(source)
    chunks: list[Chunk] = []
    step = max(window_lines - overlap, 1)
    for start in range(0, len(src_lines), step):
        end = min(start + window_lines, len(src_lines))
        content = "\n".join(src_lines[start:end])
        if content.strip():
            chunks.append(
                Chunk(
                    content=content,
                    chunk_type="window",
                    symbol_name=None,
                    start_line=start + 1,
                    end_line=end,
                )
            )
        if end == len(src_lines):
            break
    return chunks


def chunk_file(parse_result: ParseResult, strategy: str = "ast") -> list[Chunk]:
    if strategy == "ast" and parse_result.symbols:
        return ast_chunk(parse_result)
    return sliding_window_chunk(parse_result.source)
