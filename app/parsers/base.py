"""Shared data types for the parsing layer."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Symbol:
    """A structural element extracted from source code (function, class, etc.)."""

    kind: str  # function | class | method | interface | enum | import | export | decorator
    name: str
    start_line: int
    end_line: int
    start_byte: int
    end_byte: int
    docstring: str | None = None
    parameters: list[str] = field(default_factory=list)
    decorators: list[str] = field(default_factory=list)
    parent: str | None = None  # enclosing class name, for methods
    calls: list[str] = field(default_factory=list)  # names of functions this symbol calls
    bases: list[str] = field(default_factory=list)  # base classes (inheritance)

    def to_dict(self) -> dict:
        return {
            "kind": self.kind,
            "name": self.name,
            "start_line": self.start_line,
            "end_line": self.end_line,
            "docstring": self.docstring,
            "parameters": self.parameters,
            "decorators": self.decorators,
            "parent": self.parent,
            "calls": self.calls,
            "bases": self.bases,
        }


@dataclass
class ParseResult:
    language: str
    symbols: list[Symbol]
    imports: list[str]
    source: str

    def to_dict(self) -> dict:
        return {
            "language": self.language,
            "imports": self.imports,
            "symbols": [s.to_dict() for s in self.symbols],
        }


class BaseParser:
    """Interface every language parser implements."""

    language: str = "unknown"

    def parse(self, source: str) -> ParseResult:  # pragma: no cover - interface
        raise NotImplementedError
