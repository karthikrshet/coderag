"""Turns a source file into symbols, and into the names those symbols use."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field

from tree_sitter import Node

from .languages import BY_NAME, Language, parser_for

CONTAINERS = {"class", "interface", "struct", "trait", "enum", "module", "type"}
#: Deeper trees than this come from generated files, and would not help anybody.
MAX_DEPTH = 400

_IDENTIFIER = r"[^\W\d][\w$]*[?!]?"
_CALLEE = re.compile(rf"^(?:(?P<receiver>.*?)\s*(?:\?\.|\.|::|->|:)\s*)?(?P<name>{_IDENTIFIER})$", re.S)
_WORD = re.compile(rf"[$@]*{_IDENTIFIER}")
_FUNCTION_VALUES = {
    "arrow_function",
    "function_expression",
    "function",
    "generator_function",
    "function_definition",
}
_WRAPPERS = {"decorated_definition", "export_statement", "ambient_declaration", "type_declaration", "template_declaration"}
_COMMENTS = {"comment", "line_comment", "block_comment", "documentation_comment", "multiline_comment"}
GO_TYPES = {"string", "int", "bool", "error", "any", "byte", "rune", "int64", "int32", "float64", "uint", "func", "map", "chan", "interface", "struct"}
_TYPED = {
    "typed_parameter", "typed_default_parameter", "parameter", "required_parameter", "optional_parameter",
    "parameter_declaration", "formal_parameter", "simple_parameter", "property_promotion_parameter",
    "class_parameter", "field_declaration", "local_variable_declaration", "variable_declaration",
    "public_field_definition", "property_declaration", "var_spec", "let_declaration", "assignment",
    "variable_declarator", "short_var_declaration", "assignment_expression", "val_definition", "as_pattern",
}  # fmt: skip


@dataclass
class Symbol:
    name: str
    kind: str
    start_line: int
    end_line: int
    parent: str = ""
    signature: str = ""
    doc: str = ""
    doc_lines: tuple[int, int] = (0, 0)
    #: the class of what it returns, where the code says so
    returns: str = ""

    @property
    def qualname(self) -> str:
        return f"{self.parent}.{self.name}" if self.parent else self.name


@dataclass
class Reference:
    """A name that a symbol uses. `owner` is the position of that symbol, or -1 for the file itself."""

    owner: int
    name: str
    receiver: str
    kind: str  # call, inherit, use
    line: int


@dataclass
class Import:
    module: str
    name: str  # what is taken from the module, "" for the module itself, "*" for everything
    alias: str  # how this file calls it


@dataclass
class Parsed:
    language: str
    symbols: list[Symbol] = field(default_factory=list)
    references: list[Reference] = field(default_factory=list)
    imports: list[Import] = field(default_factory=list)
    #: (owner, variable) -> name of its class, where the code says so
    types: dict[tuple[int, str], str] = field(default_factory=dict)
    doc: str = ""


def parse(text: str, language_name: str) -> Parsed:
    if language_name not in BY_NAME:
        return Parsed(language_name)
    source = text.encode()
    tree = parser_for(language_name).parse(source)
    walker = _Walker(BY_NAME[language_name], source)
    walker.visit(tree.root_node, -1, "", 0)
    walker.result.doc = walker.file_doc(tree.root_node)
    walker.result.imports += _plain_imports(text, language_name)
    return walker.result


class _Walker:
    def __init__(self, language: Language, source: bytes) -> None:
        self.language = language
        self.source = source
        self.result = Parsed(language.name)

    def text(self, node: Node | None) -> str:
        return self.source[node.start_byte : node.end_byte].decode(errors="replace") if node else ""

    # Walking through the tree

    def visit(self, node: Node, owner: int, parent: str, depth: int) -> None:
        if depth > MAX_DEPTH:
            return
        kind = node.type
        if kind in self.language.imports:
            self.result.imports += _imports(self.language.name, node, self.text)
            if kind != "export_statement":
                return
        if kind in self.language.calls:
            self.call(node, owner)
        if kind in _TYPED:
            self.typed(node, owner)

        symbol = self.definition(node, parent)
        if symbol:
            index = len(self.result.symbols)
            self.result.symbols.append(symbol)
            self.inherit(node, index)
            inner = symbol.qualname if symbol.kind in CONTAINERS else parent
            for child in node.children:
                self.visit(child, index, inner, depth + 1)
            return
        if kind == "impl_item":
            target = _last_word(self.text(node.child_by_field_name("type")))
            trait = _last_word(self.text(node.child_by_field_name("trait")))
            if trait:
                self.result.references.append(Reference(owner, trait, target, "implement", node.start_point.row + 1))
            parent = target
        for child in node.children:
            self.visit(child, owner, parent, depth + 1)

    # Definitions

    def definition(self, node: Node, parent: str) -> Symbol | None:
        kind = self.language.definitions.get(node.type)
        name = ""
        if kind:
            name = self.name_of(node)
            if node.type in ("struct_specifier", "union_specifier", "enum_specifier", "class_specifier") and not node.child_by_field_name("body"):
                return None  # a mention of the type, not its definition
        elif node.type == "call_expression" and self.language.family == "web":
            return self.block(node)
        elif node.type in ("variable_declarator", "assignment_expression", "pair", "public_field_definition", "field_definition", "assignment_statement"):
            name = self.assigned_function(node)
            kind = "function"
        if not kind or not name:
            return None

        name, parent = self.placed(node, name, parent)
        if self.language.name == "go" and kind == "type":
            shape = node.child_by_field_name("type")
            kind = {"struct_type": "struct", "interface_type": "interface"}.get(shape.type if shape else "", "type")
        if self.language.name in ("kotlin", "swift") and kind == "class":
            kind = next((word for word in ("interface", "enum", "struct") if any(child.type == word for child in node.children)), kind)
        if kind == "function" and parent and node.type not in ("variable_declarator",):
            kind = "method"
        whole = node
        while whole.parent and whole.parent.type in _WRAPPERS and whole.parent.start_point.row >= whole.start_point.row - 30:
            whole = whole.parent
        if node.type == "variable_declarator" and node.parent:
            whole = node.parent.parent if node.parent.parent and node.parent.parent.type == "export_statement" else node.parent
        doc, doc_lines = self.doc(node, whole)
        return Symbol(
            name=name,
            kind=kind,
            start_line=whole.start_point.row + 1,
            end_line=max(whole.end_point.row + (whole.end_point.column > 0), whole.start_point.row + 1),
            parent=parent,
            signature=self.signature(node),
            doc=doc,
            doc_lines=doc_lines,
            returns=self.returned(node) if kind in ("function", "method") else "",
        )

    def block(self, node: Node) -> Symbol | None:
        """`it("saves", () => {...})` and `app.get("/users", handler)` have a name too: their text."""
        arguments = node.child_by_field_name("arguments")
        given = arguments.named_children if arguments else []
        body = next((item for item in given if item.type in _FUNCTION_VALUES), None)
        label = next((item for item in given[:2] if item.type in ("string", "template_string")), None)
        if not body or not label:
            return None
        name = re.sub(r"\s+", " ", self.text(label)[1:-1]).strip()[:120]
        receiver, function = split_callee(self.text(node.child_by_field_name("function")))
        kind, parent = "block", ""
        if (receiver or function).split(".")[0] in ("it", "test", "describe", "context", "suite", "specify", "bench"):
            kind = "test"
        elif function in ("get", "post", "put", "patch", "delete", "head", "options", "all") and name.startswith("/"):
            kind, name = "route", f"{function.upper()} {name}"
        elif given[0] is not label and re.fullmatch(r"[\w$.]+", self.text(given[0])):
            parent = self.text(given[0])
        if not name or (kind == "block" and body.end_point.row == body.start_point.row):
            return None
        return Symbol(name, kind, node.start_point.row + 1, node.end_point.row + 1, parent, re.sub(r"\s+", " ", self.text(node).split("\n")[0])[:300])

    def name_of(self, node: Node) -> str:
        if node.type == "init_declaration":
            return "init"
        found = node.child_by_field_name("name")
        if not found:
            found = node.child_by_field_name("declarator")
            while found and found.child_by_field_name("declarator"):
                found = found.child_by_field_name("declarator")
            # A reference or pointer result hides the name one level deeper.
            while found and found.type.endswith("_declarator") and found.named_children:
                found = found.named_children[0]
        return re.sub(r"\s+", "", self.text(found)).split("<")[0]

    def assigned_function(self, node: Node) -> str:
        """The name of `x = function () {}` and `x = () => {}`."""
        if node.type == "assignment_statement":  # Lua
            lists = node.named_children
            if len(lists) != 2 or not lists[1].named_children or lists[1].named_children[0].type != "function_definition":
                return ""
            return self.text(lists[0].named_children[0])
        value = node.child_by_field_name("value") or node.child_by_field_name("right")
        if not value or value.type not in _FUNCTION_VALUES:
            return ""
        target = node.child_by_field_name("name") or node.child_by_field_name("left") or node.child_by_field_name("key") or node.child_by_field_name("property")
        text = self.text(target).strip("'\"")
        return text if re.fullmatch(r"[\w$.#]+", text) else ""

    def placed(self, node: Node, name: str, parent: str) -> tuple[str, str]:
        """Splits `Engine::update` and `M.start`, and finds the type of a Go method."""
        if self.language.name == "go" and node.type == "method_declaration":
            words = _WORD.findall(self.text(node.child_by_field_name("receiver")))
            return name, words[1] if len(words) > 1 else (words[0] if words else "")
        parts = re.split(r"::|\.|:", name)
        if len(parts) > 1 and parts[-1]:
            owner = ".".join(part for part in parts[:-1] if part not in ("exports", "module", "prototype"))
            return parts[-1], owner or parent
        return name, parent

    def signature(self, node: Node) -> str:
        body = node.child_by_field_name("body") or next(
            (child for child in node.children if child.type in ("function_body", "class_body", "block", "body_statement", "enum_class_body", "template_body")), None
        )
        if not body:
            value = node.child_by_field_name("value") or node.child_by_field_name("right")
            body = value.child_by_field_name("body") if value else None
        start = node.start_byte
        end = body.start_byte if body else node.end_byte
        text = self.source[start:end].decode(errors="replace")
        lines = [line for line in text.splitlines() if not re.match(r"\s*(@|#\[|//|/?\*)", line)] or text.splitlines()
        if self.language.name in ("ruby", "bash", "lua"):
            lines = lines[:1]
        flat = re.sub(r"\s+", " ", " ".join(lines)).strip()
        return re.sub(r"\s*(=>|[{:=]|then|do)$", "", flat)[:300] if body else flat.split("{")[0].strip()[:300]

    def doc(self, node: Node, whole: Node) -> tuple[str, tuple[int, int]]:
        """The description of a symbol, and the lines it is on."""
        if self.language.name == "python":
            body = node.child_by_field_name("body")
            text = self.docstring(body)
            return text, (body.named_children[0].start_point.row + 1, body.named_children[0].end_point.row + 1) if text and body else (0, 0)
        lines: list[str] = []
        first = 0
        anchor, before = whole, whole.prev_sibling
        if not before and whole.parent and whole.parent.type == "body_statement":
            before = whole.parent.prev_sibling  # Ruby puts the first comment outside the body
        while before and (before.type in _COMMENTS or before.type in ("attribute_item", "annotation")):
            if anchor.start_point.row - before.end_point.row > 1:
                break
            if before.type in _COMMENTS:
                lines.insert(0, self.text(before))
                first = before.start_point.row + 1
            anchor, before = before, before.prev_sibling
        return clean_comment("\n".join(lines)), (first, whole.start_point.row) if first else (0, 0)

    def returned(self, node: Node) -> str:
        value = node.child_by_field_name("value") or node.child_by_field_name("right")
        for holder in (node, value):
            if not holder:
                continue
            for name in ("return_type", "result", "returns", "type"):
                if (found := holder.child_by_field_name(name)) and (kind := self.type_name(found)):
                    return kind
        return ""

    def type_name(self, node: Node) -> str:
        text = self.text(node)
        if self.language.name != "go":
            found = _main_type(text)
            module = re.search(rf"(\w+)\.{re.escape(found)}\b", text) if found else None
            return f"{module[1]}.{found}" if module else found
        # Types of the package itself can be in lower case, and `http.Handler` is not our own Handler.
        word = re.match(r"\(?(?:\w+\s+)?\*?(\w+(?:\.\w+)?)", text)
        return word[1] if word and word[1] not in GO_TYPES else ""

    def docstring(self, body: Node | None) -> str:
        first = body.named_children[0] if body and body.named_children else None
        if first and first.type == "expression_statement" and first.named_children:
            first = first.named_children[0]
        if not first or first.type != "string":
            return ""
        return re.sub(r"\s+", " ", re.sub(r'^[rRuUbB]*("""|\'\'\'|"|\')|("""|\'\'\'|"|\')$', "", self.text(first))).strip()[:1500]

    def file_doc(self, root: Node) -> str:
        if self.language.name == "python":
            return self.docstring(root)
        first = next((child for child in root.children if child.type not in ("hash_bang_line", "php_tag", "\n")), None)
        if first and first.type in _COMMENTS:
            # A comment right above a definition describes that, not the file.
            following = first.next_named_sibling
            if not following or following.start_point.row - first.end_point.row > 1 or following.type in self.language.imports or following.type.startswith("package"):
                return clean_comment(self.text(first))
        return ""

    # Uses of other names

    def call(self, node: Node, owner: int) -> None:
        where = self.language.calls[node.type]
        line = node.start_point.row + 1
        if where:
            target = node.child_by_field_name(where)
            callee = self.text(target)
        else:
            callee = self.called_name(node)
        receiver, name = split_callee(callee)
        if name:
            self.result.references.append(Reference(owner, name, receiver, "call", line))
        if node.type == "decorator":
            return
        arguments = node.child_by_field_name("arguments") or next((child for child in node.children if child.type in ("arguments", "argument_list", "value_arguments", "call_suffix")), None)
        for argument in arguments.named_children if arguments else ():
            # `run(handler)` uses handler, although it does not call it here.
            value = argument.child_by_field_name("value") if argument.type == "keyword_argument" else argument
            if value and value.type in ("identifier", "simple_identifier", "member_expression", "attribute", "selector_expression"):
                receiver, name = split_callee(self.text(value))
                if name:
                    self.result.references.append(Reference(owner, name, receiver, "use", line))

    def called_name(self, node: Node) -> str:
        if node.type == "method_invocation":
            holder = self.text(node.child_by_field_name("object"))
            return (f"{holder}." if holder else "") + self.text(node.child_by_field_name("name"))
        if node.type == "call" and self.language.name == "ruby":
            method = self.text(node.child_by_field_name("method"))
            holder = self.text(node.child_by_field_name("receiver"))
            if method in ("require", "require_relative", "include", "extend", "attr_reader", "attr_accessor", "private"):
                return ""
            return f"{holder}.{method}" if holder else method
        if node.type.endswith("member_call_expression") or node.type == "scoped_call_expression":
            holder = self.text(node.child_by_field_name("object") or node.child_by_field_name("scope"))
            return f"{holder}.{self.text(node.child_by_field_name('name'))}"
        named = [child for child in node.named_children if child.type not in _COMMENTS]
        if node.type == "decorator" and named and named[0].type == "call":
            return ""  # found again as a call
        return self.text(named[0]) if named else ""

    def inherit(self, node: Node, index: int) -> None:
        places = [child for child in node.children if child.type in self.language.bases]
        if self.language.name == "python" and node.type == "class_definition":
            superclasses = node.child_by_field_name("superclasses")
            for base in superclasses.named_children if superclasses else ():
                if base.type in ("identifier", "attribute"):
                    receiver, name = split_callee(self.text(base))
                    self.result.references.append(Reference(index, name, receiver, "inherit", base.start_point.row + 1))
            return
        for place in places:
            for base in _type_names(place):
                self.result.references.append(Reference(index, _last_word(self.text(base)), "", "inherit", base.start_point.row + 1))

    def typed(self, node: Node, owner: int) -> None:
        """Remembers `x: Store`, `Store x` and `x = Store()`, so that `x.save()` finds the right save."""
        name = node.child_by_field_name("name") or node.child_by_field_name("pattern") or node.child_by_field_name("left") or node.child_by_field_name("declarator")
        kind = node.child_by_field_name("type")
        value = node.child_by_field_name("value") or node.child_by_field_name("right")
        if node.type in ("typed_parameter", "class_parameter", "parameter") and not name:
            name = next((child for child in node.named_children if "identifier" in child.type), None)
            kind = kind or next((child for child in node.named_children if child.type == "user_type"), None)
        if name and name.child_by_field_name("name"):
            value = value or name.child_by_field_name("value")
            name = name.child_by_field_name("name")
        if node.type == "as_pattern" and len(node.named_children) == 2:  # with Session() as session
            value, name = node.named_children
        if node.type == "short_var_declaration" and value and value.type == "expression_list":  # Go: a, err := f()
            value = value.named_children[0]
            name = name.named_children[0] if name and name.named_children else name
        variable = self.text(name).lstrip("*&").strip()
        if not name or not re.fullmatch(r"[$@]?[\w$.]+(->\w+)?", variable):
            return
        found = ""
        if kind:
            found = self.type_name(kind)
        elif value:
            made = re.match(r"(?:await\s+)?(?:new\s+|&)?([\w$.:\\]*?)([A-Z][\w$]*)\s*(?:<[^()]*>)?\s*[({]", self.text(value)[:200])
            if made:
                module = re.fullmatch(r"(\w+)\.", made[1])
                found = f"{module[1]}.{made[2]}" if module else made[2]
            elif value.type == "await" or value.type in self.language.calls:
                # Its class is what the called function returns. The graph finds out which.
                called = value.named_children[0] if value.type == "await" and value.named_children else value
                if called.type in self.language.calls and (where := self.language.calls[called.type]):
                    receiver, function = split_callee(self.text(called.child_by_field_name(where)))
                    found = f"={receiver}|{function}" if function else ""
        if found:
            key = re.sub(r"^(self|this|\$this|@)(\.|->)?", "self.", variable) if re.match(r"(self|this|\$this)\b|@", variable) else variable
            member = node.type in ("field_declaration", "public_field_definition", "property_declaration", "class_parameter")
            self.result.types.setdefault((owner, f"self.{key}" if member and not key.startswith("self.") else key), found)
            # TypeScript and PHP can declare a field in the constructor.
            if node.type in ("required_parameter", "property_promotion_parameter") and re.match(r"(public|private|protected|readonly)\b", self.text(node)):
                self.result.types.setdefault((owner, f"self.{key.lstrip('$')}"), found)


def split_callee(text: str) -> tuple[str, str]:
    """`self.store.save` -> (`self.store`, `save`). Empty when the name is computed."""
    flat = re.sub(r"\s+", "", re.sub(r"\bnew\s+", "", text))
    if flat.endswith(">"):
        flat = re.sub(r"(::)?<[^()]*>$", "", flat)
    match = _CALLEE.match(flat) if len(flat) < 400 else re.match(rf"^(?P<receiver>.*)[.>:](?P<name>{_IDENTIFIER})$", flat[-200:], re.S)
    if not match:
        return "", ""
    receiver = match["receiver"] or ""
    # `a.b(c).d`: match the last separator, not the first.
    parts = re.split(r"\?\.|\.|::|->|(?<=\w):(?=\w)", flat)
    if len(parts) > 1 and re.fullmatch(_IDENTIFIER, parts[-1]):
        name = parts[-1]
        return flat[: -len(name)].rstrip("?.:->"), name
    return receiver, match["name"].lstrip("$")


def clean_comment(text: str) -> str:
    lines = [re.sub(r"^\s*(/\*+!?|\*+/|///?!?|\*(?!/)|#+!?|--+|\"\"\")\s?|\s*\*+/\s*$", "", line) for line in text.splitlines()]
    return re.sub(r"\s+", " ", re.sub(r"</?[a-zA-Z]+[^<>]*>", " ", " ".join(lines))).strip()[:1500]


def _type_names(node: Node) -> Iterator[Node]:
    if node.type in ("type_arguments", "type_parameters", "arguments", "value_arguments", "argument_list"):
        return
    if node.type in ("qualified_name", "scoped_type_identifier", "member_expression", "user_type", "scope_resolution", "qualified_identifier", "stable_type_identifier"):
        yield node
        return
    if node.type in ("identifier", "type_identifier", "constant", "name", "simple_identifier"):
        yield node
        return
    for child in node.named_children:
        yield from _type_names(child)


def _last_word(text: str) -> str:
    words = _WORD.findall(re.sub(r"<.*", "", text, flags=re.S))
    return words[-1].lstrip("$@") if words else ""


def _main_type(text: str) -> str:
    """`Optional[Store]`, `*pay.Store`, `Store | None` and `Vec<Store>` are about Store."""
    names = [name for name in re.findall(r"[A-Za-z_]\w*", text) if name[0].isupper()]
    plain = [
        name
        for name in names
        if name
        not in (
            "Optional",
            "List",
            "Dict",
            "Promise",
            "Array",
            "Vec",
            "Option",
            "Box",
            "Arc",
            "Rc",
            "Result",
            "None",
            "Any",
            "Map",
            "Set",
            "String",
            "Union",
            "Sequence",
            "Iterable",
            "Iterator",
            "Awaitable",
            "Annotated",
            "ClassVar",
            "Final",
            "Type",
            "Partial",
            "Readonly",
            "Integer",
            "Boolean",
            "Int",
            "Bool",
            "Double",
            "Float",
            "Long",
        )
    ]
    return plain[0] if plain else ""


def _imports(language: str, node: Node, text: Callable[[Node], str]) -> list[Import]:
    source = text(node)
    found: list[Import] = []
    if language == "python":
        flat = re.sub(r"#[^\n]*", "", source)
        flat = re.sub(r"[()\\\n]", " ", flat)
        take = re.match(r"\s*from\s+([.\w]+)\s+import\s+(.+)", flat)
        for part in (take[2] if take else re.sub(r"^\s*import\s+", "", flat)).split(","):
            words = part.split()
            if not words:
                continue
            alias = words[2] if len(words) > 2 else words[0]
            found.append(Import(take[1], words[0], alias) if take else Import(words[0], "", alias))
        return found
    if language in ("javascript", "typescript", "tsx"):
        where = re.search(r"""(?:from|import)\s*["']([^"']+)["']\s*;?\s*$""", source[-600:]) or re.search(r"""from\s*["']([^"']+)["']""", source[:4000])
        if not where or (source.startswith("export") and " from" not in source and "}from" not in source):
            return found
        module, head = where[1], source.split("{")[0]
        braces = re.search(r"\{([^}]*)\}", source)
        for part in braces[1].split(",") if braces else ():
            words = re.sub(r"^\s*type\s+", "", part).split()
            if words:
                found.append(Import(module, words[0], words[2] if len(words) > 2 else words[0]))
        if everything := re.search(r"\*\s+as\s+([\w$]+)", source):
            found.append(Import(module, "", everything[1]))
        elif re.search(r"export\s*\*", head):
            found.append(Import(module, "*", "*"))
        if default := re.match(r"import\s+(?:type\s+)?([\w$]+)\s*(?:,|from)", source):
            found.append(Import(module, "default", default[1]))
        return found or [Import(module, "", "")]
    if language == "go":
        path = re.search(r'"([^"]+)"', source)
        alias = re.match(r"\s*([\w.]+)\s+\"", source)
        return [Import(path[1], "", alias[1] if alias else path[1].split("/")[-1])] if path else []
    if language in ("c", "cpp"):
        path = re.search(r'"([^"]+)"', source)
        return [Import(path[1], "*", "*")] if path else []
    if language == "rust":
        body = re.sub(r"^\s*(pub(\([^)]*\))?\s+)?use\s+|;\s*$", "", source).strip()
        return [Import("::".join(path[:-1]), path[-1], alias) for path, alias in _rust_paths(body)]
    flat = re.sub(r"^\s*(import|using|use)\s+(static\s+|function\s+|const\s+)?|;\s*$", "", source.strip())
    alias_match = re.match(r"(\w+)\s*=\s*(.+)", flat)
    for part in flat.split(",") if language == "php" and "{" not in flat else [flat]:
        words = re.split(r"\s+as\s+|\s*=>\s*", (alias_match[2] if alias_match else part).strip())
        *above, last = re.split(r"[.\\]", words[0].strip().rstrip(".*{} \\"))
        if last:
            found.append(Import(".".join(above), last, words[1] if len(words) > 1 else (alias_match[1] if alias_match else last)))
    return found


def _rust_paths(text: str) -> list[tuple[list[str], str]]:
    brace = text.find("{")
    if brace == -1:
        words = re.split(r"\s+as\s+", text.strip())
        path = [part.strip() for part in words[0].split("::") if part.strip()]
        return [(path, words[1] if len(words) > 1 else path[-1])] if path else []
    prefix = [part for part in text[:brace].split("::") if part.strip()]
    depth, start, found = 0, brace + 1, []
    for at in range(brace, len(text)):
        if text[at] == "{":
            depth += 1
        elif text[at] == "}" or (text[at] == "," and depth == 1):
            depth -= text[at] == "}"
            if depth in (0, 1) and text[start:at].strip():
                found += [(prefix + path, alias) for path, alias in _rust_paths(text[start:at])]
            start = at + 1
            if depth == 0:
                break
    return found


def _plain_imports(text: str, language: str) -> list[Import]:
    """Imports that are ordinary calls in the grammar."""
    if language in ("javascript", "typescript", "tsx"):
        found = []
        for match in re.finditer(r"""(?:(?:const|let|var)\s+(?:([\w$]+)|\{([^}]*)\})\s*=\s*)?require\(\s*["']([^"']+)["']\s*\)""", text):
            if match[2]:
                for part in match[2].split(","):
                    names = [name.strip() for name in part.split("=")[0].split(":")]
                    if names[0]:
                        found.append(Import(match[3], names[0], names[-1]))
            else:
                found.append(Import(match[3], "", match[1] or ""))
        return found
    if language == "ruby":
        return [Import(match[1], "*", "*") for match in re.finditer(r"""require_relative\s*\(?["']([^"']+)["']""", text)]
    if language == "lua":
        return [Import(match[2], "", match[1] or "") for match in re.finditer(r"""(?:local\s+(\w+)\s*=\s*)?require\s*\(?\s*["']([^"']+)["']""", text)]
    if language == "bash":
        return [Import(match[1], "*", "*") for match in re.finditer(r"""^\s*(?:source|\.)\s+["']?([^\s"']+)""", text, re.M)]
    return []
