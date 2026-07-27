"""
JavaScript / TypeScript parser built on tree-sitter.

One implementation backs both languages since the TS grammar is a
superset of the JS grammar (identical node shapes for the constructs we
extract: functions, classes, interfaces, imports, calls).
"""

from __future__ import annotations

from tree_sitter import Node
from tree_sitter_languages import get_parser

from app.parsers.base import BaseParser, ParseResult, Symbol


def _text(node: Node, source: bytes) -> str:
    return source[node.start_byte : node.end_byte].decode("utf-8", errors="replace")


def _find_child(node: Node, type_: str) -> Node | None:
    for c in node.children:
        if c.type == type_:
            return c
    return None


def _find_children(node: Node, type_: str) -> list[Node]:
    return [c for c in node.children if c.type == type_]


def _preceding_docstring(node: Node, source: bytes) -> str | None:
    """JSDoc-style /** ... */ comment immediately preceding a declaration."""
    prev = node.prev_sibling
    if prev is not None and prev.type == "comment":
        text = _text(prev, source)
        if text.startswith("/**"):
            return text.strip("/* \n").replace("\n", " ").strip()
    return None


def _extract_params(params_node: Node | None, source: bytes) -> list[str]:
    if params_node is None:
        return []
    names: list[str] = []
    for child in params_node.children:
        if child.type in ("required_parameter", "optional_parameter"):
            ident = _find_child(child, "identifier")
            if ident is not None:
                names.append(_text(ident, source))
        elif child.type == "identifier":
            names.append(_text(child, source))
    return names


def _extract_calls(node: Node, source: bytes) -> list[str]:
    calls: list[str] = []

    def walk(n: Node) -> None:
        if n.type == "call_expression":
            fn = n.children[0] if n.children else None
            if fn is not None:
                if fn.type == "identifier":
                    calls.append(_text(fn, source))
                elif fn.type == "member_expression":
                    prop = _find_child(fn, "property_identifier")
                    if prop is not None:
                        calls.append(_text(prop, source))
        for c in n.children:
            walk(c)

    walk(node)
    return sorted(set(calls))


class JavaScriptParser(BaseParser):
    """Handles .js / .jsx. Set `language` per-instance for TS/TSX variants."""

    language = "javascript"
    _grammar = "javascript"

    def __init__(self) -> None:
        self._parser = get_parser(self._grammar)

    def parse(self, source: str) -> ParseResult:
        source_bytes = source.encode("utf-8")
        tree = self._parser.parse(source_bytes)
        root = tree.root_node

        symbols: list[Symbol] = []
        imports: list[str] = []

        def visit(node: Node, parent_class: str | None, doc_override: str | None = None) -> None:
            # unwrap `export` / `export default`
            if node.type in ("export_statement",):
                doc = _preceding_docstring(node, source_bytes)
                for c in node.children:
                    if c.type not in ("export", "default"):
                        visit(c, parent_class, doc_override=doc)
                return

            if node.type == "import_statement":
                string_node = _find_child(node, "string")
                if string_node is not None:
                    imports.append(_text(string_node, source_bytes).strip("\"'"))
                return

            if node.type in ("function_declaration", "generator_function_declaration"):
                name_node = _find_child(node, "identifier")
                params = _find_child(node, "formal_parameters")
                symbols.append(
                    Symbol(
                        kind="function",
                        name=_text(name_node, source_bytes) if name_node else "<anonymous>",
                        start_line=node.start_point[0] + 1,
                        end_line=node.end_point[0] + 1,
                        start_byte=node.start_byte,
                        end_byte=node.end_byte,
                        docstring=doc_override or _preceding_docstring(node, source_bytes),
                        parameters=_extract_params(params, source_bytes),
                        parent=parent_class,
                        calls=_extract_calls(node, source_bytes),
                    )
                )
                return

            if node.type in ("class_declaration",):
                name_node = _find_child(node, "type_identifier") or _find_child(node, "identifier")
                class_name = _text(name_node, source_bytes) if name_node else "<anonymous>"
                heritage = _find_child(node, "class_heritage")
                bases: list[str] = []
                if heritage is not None:
                    extends = _find_child(heritage, "extends_clause")
                    if extends is not None:
                        ident = _find_child(extends, "identifier")
                        if ident is not None:
                            bases.append(_text(ident, source_bytes))
                    implements = _find_child(heritage, "implements_clause")
                    if implements is not None:
                        for t in _find_children(implements, "type_identifier"):
                            bases.append(_text(t, source_bytes))

                symbols.append(
                    Symbol(
                        kind="class",
                        name=class_name,
                        start_line=node.start_point[0] + 1,
                        end_line=node.end_point[0] + 1,
                        start_byte=node.start_byte,
                        end_byte=node.end_byte,
                        docstring=doc_override or _preceding_docstring(node, source_bytes),
                        bases=bases,
                    )
                )
                body = _find_child(node, "class_body")
                if body is not None:
                    for c in body.children:
                        if c.type == "method_definition":
                            m_name = _find_child(c, "property_identifier")
                            m_params = _find_child(c, "formal_parameters")
                            symbols.append(
                                Symbol(
                                    kind="method",
                                    name=_text(m_name, source_bytes) if m_name else "<anonymous>",
                                    start_line=c.start_point[0] + 1,
                                    end_line=c.end_point[0] + 1,
                                    start_byte=c.start_byte,
                                    end_byte=c.end_byte,
                                    docstring=_preceding_docstring(c, source_bytes),
                                    parameters=_extract_params(m_params, source_bytes),
                                    parent=class_name,
                                    calls=_extract_calls(c, source_bytes),
                                )
                            )
                return

            if node.type == "interface_declaration":
                name_node = _find_child(node, "type_identifier")
                symbols.append(
                    Symbol(
                        kind="interface",
                        name=_text(name_node, source_bytes) if name_node else "<anonymous>",
                        start_line=node.start_point[0] + 1,
                        end_line=node.end_point[0] + 1,
                        start_byte=node.start_byte,
                        end_byte=node.end_byte,
                        docstring=doc_override or _preceding_docstring(node, source_bytes),
                    )
                )
                return

            for c in node.children:
                visit(c, parent_class)

        visit(root, None)

        return ParseResult(
            language=self.language,
            symbols=symbols,
            imports=sorted(set(imports)),
            source=source,
        )


class TypeScriptParser(JavaScriptParser):
    language = "typescript"
    _grammar = "typescript"


class TSXParser(JavaScriptParser):
    language = "tsx"
    _grammar = "tsx"
