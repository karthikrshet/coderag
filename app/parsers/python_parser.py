"""
Python source parser built on tree-sitter.

Extracts: functions, classes, methods, decorators, docstrings, parameters,
base classes (inheritance), function calls, and imports.

Verified against tree-sitter==0.21.3 / tree-sitter-languages==1.10.2 (newer
tree-sitter releases changed the Language() constructor ABI and break
tree-sitter-languages' prebuilt grammars -- see requirements.txt note).
"""

from __future__ import annotations

from tree_sitter import Node
from tree_sitter_languages import get_parser

from app.parsers.base import BaseParser, ParseResult, Symbol

_parser = get_parser("python")


def _text(node: Node, source: bytes) -> str:
    return source[node.start_byte : node.end_byte].decode("utf-8", errors="replace")


def _find_child(node: Node, type_: str) -> Node | None:
    for c in node.children:
        if c.type == type_:
            return c
    return None


def _extract_docstring(body_block: Node | None, source: bytes) -> str | None:
    if body_block is None:
        return None
    for child in body_block.children:
        if child.type == "expression_statement":
            string_node = child.children[0] if child.children else None
            if string_node is not None and string_node.type == "string":
                raw = _text(string_node, source)
                return raw.strip("\"' \n")
        break  # only the first statement can be a docstring
    return None


def _extract_parameters(params_node: Node | None, source: bytes) -> list[str]:
    if params_node is None:
        return []
    names: list[str] = []
    for child in params_node.children:
        if child.type in ("identifier",):
            names.append(_text(child, source))
        elif child.type in (
            "typed_parameter",
            "default_parameter",
            "typed_default_parameter",
        ):
            ident = _find_child(child, "identifier")
            if ident is not None:
                names.append(_text(ident, source))
    return names


def _extract_calls(node: Node, source: bytes) -> list[str]:
    calls: list[str] = []

    def walk(n: Node) -> None:
        if n.type == "call":
            fn = n.children[0] if n.children else None
            if fn is not None:
                if fn.type == "identifier":
                    calls.append(_text(fn, source))
                elif fn.type == "attribute":
                    # attribute := <object> "." <field identifier>
                    # the field (method name) is the LAST identifier child,
                    # not the first (which is the object being called on,
                    # e.g. `self` in `self.dense_search(x)`).
                    id_children = [c for c in fn.children if c.type == "identifier"]
                    if id_children:
                        calls.append(_text(id_children[-1], source))
        for c in n.children:
            walk(c)

    walk(node)
    return sorted(set(calls))


def _extract_bases(class_node: Node, source: bytes) -> list[str]:
    arg_list = _find_child(class_node, "argument_list")
    if arg_list is None:
        return []
    return [_text(c, source) for c in arg_list.children if c.type == "identifier"]


class PythonParser(BaseParser):
    language = "python"

    def parse(self, source: str) -> ParseResult:
        source_bytes = source.encode("utf-8")
        tree = _parser.parse(source_bytes)
        root = tree.root_node

        symbols: list[Symbol] = []
        imports: list[str] = []

        def visit(node: Node, parent_class: str | None, pending_decorators: list[str]) -> None:
            if node.type == "decorated_definition":
                decorators = [
                    "@" + _text(c, source_bytes).lstrip("@")
                    for c in node.children
                    if c.type == "decorator"
                ]
                inner = next(
                    (
                        c
                        for c in node.children
                        if c.type in ("function_definition", "class_definition")
                    ),
                    None,
                )
                if inner is not None:
                    visit(inner, parent_class, decorators)
                return

            if node.type == "import_statement":
                dotted = _find_child(node, "dotted_name")
                if dotted is not None:
                    imports.append(_text(dotted, source_bytes))

            elif node.type == "import_from_statement":
                dotted_names = [c for c in node.children if c.type == "dotted_name"]
                if dotted_names:
                    imports.append(_text(dotted_names[0], source_bytes))

            elif node.type == "function_definition":
                name_node = _find_child(node, "identifier")
                params_node = _find_child(node, "parameters")
                body = _find_child(node, "block")
                symbols.append(
                    Symbol(
                        kind="method" if parent_class else "function",
                        name=_text(name_node, source_bytes) if name_node else "<anonymous>",
                        start_line=node.start_point[0] + 1,
                        end_line=node.end_point[0] + 1,
                        start_byte=node.start_byte,
                        end_byte=node.end_byte,
                        docstring=_extract_docstring(body, source_bytes),
                        parameters=_extract_parameters(params_node, source_bytes),
                        decorators=pending_decorators,
                        parent=parent_class,
                        calls=_extract_calls(node, source_bytes),
                    )
                )
                return  # don't descend further -- nested defs handled via calls, not symbols

            elif node.type == "class_definition":
                name_node = _find_child(node, "identifier")
                body = _find_child(node, "block")
                class_name = _text(name_node, source_bytes) if name_node else "<anonymous>"
                symbols.append(
                    Symbol(
                        kind="class",
                        name=class_name,
                        start_line=node.start_point[0] + 1,
                        end_line=node.end_point[0] + 1,
                        start_byte=node.start_byte,
                        end_byte=node.end_byte,
                        docstring=_extract_docstring(body, source_bytes),
                        decorators=pending_decorators,
                        bases=_extract_bases(node, source_bytes),
                    )
                )
                if body is not None:
                    for c in body.children:
                        visit(c, class_name, [])
                return

            for c in node.children:
                visit(c, parent_class, [])

        visit(root, None, [])

        return ParseResult(
            language=self.language,
            symbols=symbols,
            imports=sorted(set(imports)),
            source=source,
        )
