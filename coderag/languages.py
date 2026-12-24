"""What each language calls its functions, classes, calls and imports in tree-sitter's grammar."""

from __future__ import annotations

import importlib
from dataclasses import dataclass
from functools import cache
from pathlib import PurePosixPath

import tree_sitter


@dataclass(frozen=True)
class Language:
    name: str
    extensions: tuple[str, ...]
    module: str
    #: node type -> kind of symbol
    definitions: dict[str, str]
    #: node type -> field that holds the called expression ("" means the first child)
    calls: dict[str, str]
    #: node types that name the classes a class builds on
    bases: frozenset[str] = frozenset()
    #: node types that import something
    imports: frozenset[str] = frozenset()
    #: other languages whose symbols this one can use
    family: str = ""
    factory: str = "language"
    #: names for "this object"
    this: frozenset[str] = frozenset({"this"})
    #: files in one folder see each other without an import
    folder_scope: bool = False


_JS_DEFINITIONS = {
    "function_declaration": "function",
    "generator_function_declaration": "function",
    "class_declaration": "class",
    "method_definition": "method",
}
_JS_CALLS = {"call_expression": "function", "new_expression": "constructor"}
_JS_IMPORTS = frozenset({"import_statement", "export_statement"})
_TS_DEFINITIONS = _JS_DEFINITIONS | {
    "abstract_class_declaration": "class",
    "interface_declaration": "interface",
    "type_alias_declaration": "type",
    "enum_declaration": "enum",
    "function_signature": "function",
    "abstract_method_signature": "method",
}
_C_DEFINITIONS = {
    "function_definition": "function",
    "struct_specifier": "struct",
    "union_specifier": "struct",
    "enum_specifier": "enum",
}

LANGUAGES: tuple[Language, ...] = (
    Language(
        "python",
        (".py", ".pyi"),
        "tree_sitter_python",
        {"function_definition": "function", "class_definition": "class"},
        {"call": "function", "decorator": ""},
        imports=frozenset({"import_statement", "import_from_statement"}),
        this=frozenset({"self", "cls", "super()"}),
    ),
    Language(
        "javascript",
        (".js", ".jsx", ".mjs", ".cjs"),
        "tree_sitter_javascript",
        _JS_DEFINITIONS,
        _JS_CALLS | {"jsx_opening_element": "name", "jsx_self_closing_element": "name"},
        frozenset({"class_heritage"}),
        _JS_IMPORTS,
        family="web",
    ),
    Language(
        "typescript",
        (".ts", ".mts", ".cts"),
        "tree_sitter_typescript",
        _TS_DEFINITIONS,
        _JS_CALLS,
        frozenset({"class_heritage", "extends_type_clause"}),
        _JS_IMPORTS,
        family="web",
        factory="language_typescript",
    ),
    Language(
        "tsx",
        (".tsx",),
        "tree_sitter_typescript",
        _TS_DEFINITIONS,
        _JS_CALLS | {"jsx_opening_element": "name", "jsx_self_closing_element": "name"},
        frozenset({"class_heritage", "extends_type_clause"}),
        _JS_IMPORTS,
        family="web",
        factory="language_tsx",
    ),
    Language(
        "go",
        (".go",),
        "tree_sitter_go",
        {"function_declaration": "function", "method_declaration": "method", "type_spec": "type"},
        {"call_expression": "function"},
        imports=frozenset({"import_spec"}),
        this=frozenset(),
        folder_scope=True,
    ),
    Language(
        "rust",
        (".rs",),
        "tree_sitter_rust",
        {
            "function_item": "function",
            "function_signature_item": "function",
            "struct_item": "struct",
            "enum_item": "enum",
            "trait_item": "trait",
            "type_item": "type",
            "macro_definition": "macro",
        },
        {"call_expression": "function", "macro_invocation": "macro"},
        imports=frozenset({"use_declaration"}),
        this=frozenset({"self", "Self"}),
    ),
    Language(
        "java",
        (".java",),
        "tree_sitter_java",
        {
            "class_declaration": "class",
            "interface_declaration": "interface",
            "enum_declaration": "enum",
            "record_declaration": "class",
            "annotation_type_declaration": "interface",
            "method_declaration": "method",
            "constructor_declaration": "method",
        },
        {"method_invocation": "", "object_creation_expression": "type"},
        frozenset({"superclass", "super_interfaces", "extends_interfaces"}),
        frozenset({"import_declaration"}),
        family="jvm",
        folder_scope=True,
    ),
    Language(
        "kotlin",
        (".kt", ".kts"),
        "tree_sitter_kotlin",
        {
            "class_declaration": "class",
            "object_declaration": "class",
            "function_declaration": "function",
        },
        {"call_expression": ""},
        frozenset({"delegation_specifiers"}),
        frozenset({"import"}),
        family="jvm",
        folder_scope=True,
    ),
    Language(
        "scala",
        (".scala", ".sc"),
        "tree_sitter_scala",
        {
            "class_definition": "class",
            "object_definition": "class",
            "trait_definition": "trait",
            "enum_definition": "enum",
            "function_definition": "function",
            "function_declaration": "function",
        },
        {"call_expression": "function", "instance_expression": ""},
        frozenset({"extends_clause"}),
        frozenset({"import_declaration"}),
        family="jvm",
        folder_scope=True,
    ),
    Language(
        "c",
        (".c", ".h"),
        "tree_sitter_c",
        _C_DEFINITIONS,
        {"call_expression": "function"},
        imports=frozenset({"preproc_include"}),
        family="c",
    ),
    Language(
        "cpp",
        (".cpp", ".cc", ".cxx", ".hpp", ".hh", ".hxx", ".ipp"),
        "tree_sitter_cpp",
        _C_DEFINITIONS | {"class_specifier": "class"},
        {"call_expression": "function", "new_expression": "type"},
        frozenset({"base_class_clause"}),
        frozenset({"preproc_include"}),
        family="c",
    ),
    Language(
        "csharp",
        (".cs",),
        "tree_sitter_c_sharp",
        {
            "class_declaration": "class",
            "struct_declaration": "struct",
            "record_declaration": "class",
            "interface_declaration": "interface",
            "enum_declaration": "enum",
            "method_declaration": "method",
            "constructor_declaration": "method",
            "local_function_statement": "function",
        },
        {"invocation_expression": "function", "object_creation_expression": "type"},
        frozenset({"base_list"}),
        frozenset({"using_directive"}),
        folder_scope=True,
    ),
    Language(
        "ruby",
        (".rb", ".rake"),
        "tree_sitter_ruby",
        {
            "class": "class",
            "module": "module",
            "method": "function",
            "singleton_method": "function",
        },
        {"call": ""},
        frozenset({"superclass"}),
        this=frozenset({"self"}),
    ),
    Language(
        "php",
        (".php",),
        "tree_sitter_php",
        {
            "class_declaration": "class",
            "interface_declaration": "interface",
            "trait_declaration": "trait",
            "enum_declaration": "enum",
            "method_declaration": "method",
            "function_definition": "function",
        },
        {
            "function_call_expression": "function",
            "member_call_expression": "",
            "nullsafe_member_call_expression": "",
            "scoped_call_expression": "",
            "object_creation_expression": "",
        },
        frozenset({"base_clause", "class_interface_clause"}),
        frozenset({"namespace_use_declaration"}),
        factory="language_php",
        this=frozenset({"$this", "self", "static", "parent"}),
        folder_scope=True,
    ),
    Language(
        "swift",
        (".swift",),
        "tree_sitter_swift",
        {
            "class_declaration": "class",
            "protocol_declaration": "interface",
            "function_declaration": "function",
            "protocol_function_declaration": "function",
            "init_declaration": "method",
        },
        {"call_expression": ""},
        frozenset({"inheritance_specifier"}),
        frozenset({"import_declaration"}),
        this=frozenset({"self", "Self"}),
        folder_scope=True,
    ),
    Language(
        "bash",
        (".sh", ".bash", ".zsh"),
        "tree_sitter_bash",
        {"function_definition": "function"},
        {"command": "name"},
        this=frozenset(),
    ),
    Language(
        "lua",
        (".lua",),
        "tree_sitter_lua",
        {"function_declaration": "function"},
        {"function_call": "name"},
        this=frozenset({"self"}),
    ),
)

BY_EXTENSION = {extension: language for language in LANGUAGES for extension in language.extensions}
BY_NAME = {language.name: language for language in LANGUAGES}

#: Text files that are worth searching, although they have no functions.
TEXT_EXTENSIONS = {
    ".md": "markdown",
    ".mdx": "markdown",
    ".rst": "text",
    ".txt": "text",
    ".toml": "config",
    ".yaml": "config",
    ".yml": "config",
    ".json": "config",
    ".ini": "config",
    ".cfg": "config",
    ".sql": "sql",
    ".graphql": "config",
    ".proto": "config",
    ".prisma": "config",
    ".tf": "config",
    ".html": "markup",
    ".vue": "markup",
    ".svelte": "markup",
    ".css": "markup",
    ".scss": "markup",
}
TEXT_NAMES = {"go.mod", "Dockerfile", "Makefile", "Procfile", "Jenkinsfile", "Rakefile", "Gemfile"}


def language_of(path: str) -> str | None:
    """The language of a file by its name, or None when it is not worth indexing."""
    file = PurePosixPath(path)
    extension = file.suffix.lower()
    if extension in BY_EXTENSION:
        return BY_EXTENSION[extension].name
    if extension in TEXT_EXTENSIONS:
        return TEXT_EXTENSIONS[extension]
    return "config" if file.name in TEXT_NAMES else None


@cache
def parser_for(name: str) -> tree_sitter.Parser:
    language = BY_NAME[name]
    grammar = getattr(importlib.import_module(language.module), language.factory)()
    return tree_sitter.Parser(tree_sitter.Language(grammar))
