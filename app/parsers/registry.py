"""
Maps file extensions -> language name -> parser implementation.

MVP ships working tree-sitter extraction for Python, JavaScript, TypeScript
and TSX. The remaining languages in SUPPORTED_LANGUAGES (Java, Go, Rust,
C#, C++, PHP, Ruby, Kotlin, Swift) are wired into the extension map and
fall through to `GenericTextParser`, which still yields chunkable,
citable content via sliding-window chunking -- it just doesn't extract
structural symbols (functions/classes) yet. Add a `<lang>_parser.py`
following the pattern in `python_parser.py` / `javascript_parser.py` and
register it below to light up structural extraction for that language.
"""

from __future__ import annotations

from app.parsers.base import BaseParser, ParseResult
from app.parsers.javascript_parser import JavaScriptParser, TSXParser, TypeScriptParser
from app.parsers.python_parser import PythonParser

EXTENSION_TO_LANGUAGE: dict[str, str] = {
    ".py": "python",
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".ts": "typescript",
    ".tsx": "tsx",
    ".java": "java",
    ".go": "go",
    ".rs": "rust",
    ".cs": "csharp",
    ".cpp": "cpp",
    ".cc": "cpp",
    ".hpp": "cpp",
    ".c": "c",
    ".h": "c",
    ".php": "php",
    ".rb": "ruby",
    ".kt": "kotlin",
    ".swift": "swift",
}


class GenericTextParser(BaseParser):
    """Fallback for languages without a structural extractor yet."""

    def __init__(self, language: str) -> None:
        self.language = language

    def parse(self, source: str) -> ParseResult:
        return ParseResult(language=self.language, symbols=[], imports=[], source=source)


_STRUCTURAL_PARSERS: dict[str, type[BaseParser]] = {
    "python": PythonParser,
    "javascript": JavaScriptParser,
    "typescript": TypeScriptParser,
    "tsx": TSXParser,
}

_parser_cache: dict[str, BaseParser] = {}


def language_for_path(file_path: str) -> str | None:
    for ext, lang in EXTENSION_TO_LANGUAGE.items():
        if file_path.endswith(ext):
            return lang
    return None


def get_parser_for_language(language: str) -> BaseParser:
    if language not in _parser_cache:
        cls = _STRUCTURAL_PARSERS.get(language)
        _parser_cache[language] = cls() if cls else GenericTextParser(language)
    return _parser_cache[language]


def parse_file(file_path: str, source: str) -> ParseResult | None:
    language = language_for_path(file_path)
    if language is None:
        return None
    return get_parser_for_language(language).parse(source)
