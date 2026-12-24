"""The code graph: which symbol calls, uses or extends which other symbol."""

from __future__ import annotations

import posixpath
import re
from collections import defaultdict, deque
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import numpy as np

from .languages import BY_NAME
from .parse import CONTAINERS
from .store import Store

#: Methods that every library has. Guessing by these names alone would be wrong most of the time.
COMMON = frozenset(
    "get set add put pop push append insert remove delete update clear copy keys values items index count sort sorted join split "
    "strip replace format find search match test map filter reduce forEach some every slice splice concat includes indexOf then catch "
    "finally resolve reject call apply bind log info warn warning error debug trace print println printf sprintf write read readline "
    "open close flush seek send recv receive next done start stop run exec execute init new create make build parse dump dumps load "
    "loads encode decode len size length empty isEmpty contains has equals hashCode toString to_s to_string str string int float bool "
    "list dict range type name value data result body text json status headers path url id key exists mkdir unlink lower upper trim "
    "begin end first last min max sum abs round assert equal expect describe it before after setup teardown main wait sleep lock "
    "unlock emit on off once connect listen use handle render clone unwrap ok err iter collect into from as_str is_empty submit "
    "commit rollback fetch query all any map_err group title description help version reset save register extend each".split()
)
CONSTRUCTORS = ("__init__", "constructor", "init", "initialize", "__construct", "new")
MAX_REEXPORTS = 6


@dataclass(slots=True)
class Symbol:
    id: int
    file: int
    position: int
    name: str
    qualname: str
    parent: str
    kind: str
    returns: str


class Resolver:
    """Finds the definition behind each name. `sure` is false when only the name matched."""

    def __init__(self, store: Store) -> None:
        self.files = {row["id"]: row for row in store.all("SELECT id, path, language, is_test FROM files")}
        self.family = {id: (BY_NAME[row["language"]].family or row["language"]) if row["language"] in BY_NAME else "" for id, row in self.files.items()}
        self.by_path = {row["path"]: id for id, row in self.files.items()}
        self.by_stem: dict[str, list[int]] = defaultdict(list)
        self.by_folder: dict[str, list[int]] = defaultdict(list)
        for id, row in self.files.items():
            self.by_stem[posixpath.splitext(posixpath.basename(row["path"]))[0]].append(id)
            self.by_folder[posixpath.dirname(row["path"])].append(id)
        self.symbols: dict[int, Symbol] = {}
        self.at: dict[tuple[int, int], Symbol] = {}
        self.top: dict[tuple[int, str], list[Symbol]] = defaultdict(list)
        self.named: dict[tuple[str, str], list[Symbol]] = defaultdict(list)
        self.classes: dict[tuple[str, str], list[Symbol]] = defaultdict(list)
        self.members: dict[tuple[str, str, str], list[Symbol]] = defaultdict(list)
        for row in store.all("SELECT id, file_id, position, name, qualname, parent, kind, returns FROM symbols"):
            symbol = Symbol(*row)
            self.symbols[symbol.id] = symbol
            self.at[symbol.file, symbol.position] = symbol
            if symbol.kind == "file":
                continue
            family = self.family[symbol.file]
            self.named[family, symbol.name].append(symbol)
            if symbol.kind in CONTAINERS:
                self.classes[family, symbol.name].append(symbol)
            if symbol.kind not in ("method",):
                self.top[symbol.file, symbol.name].append(symbol)
            if symbol.parent:
                self.members[family, symbol.parent.split(".")[-1], symbol.name].append(symbol)
        self.methods: dict[tuple[str, str], list[tuple[str, list[Symbol]]]] = defaultdict(list)
        for (family, owner, name), methods in self.members.items():
            self.methods[family, owner].append((name, methods))
        self.modules: dict[tuple[str, str, str, str], list[int]] = {}
        self.stems = {id: re.sub(r"(/__init__)?\.pyi?$", "", row["path"]) for id, row in self.files.items() if row["language"] == "python"}
        self.imports: dict[int, list[Any]] = defaultdict(list)
        for row in store.all("SELECT file_id, module, name, alias FROM imports"):
            self.imports[row["file_id"]].append(row)
        self.types = {(row["file_id"], row["owner"], row["variable"]): row["type"] for row in store.all("SELECT * FROM types")}
        self.class_types: dict[tuple[int, str, str], str] = {}
        for (file, owner, variable), kind in self.types.items():
            holder = self.at.get((file, owner))
            if holder and variable.startswith("self."):
                self.class_types.setdefault((file, self.class_of(holder), variable), kind)
        self.go_modules = {}
        for row in store.all("SELECT path, text FROM files WHERE path = 'go.mod' OR path LIKE '%/go.mod'"):
            if module := re.search(r"^module\s+(\S+)", row["text"], re.M):
                self.go_modules[module[1]] = posixpath.dirname(row["path"])
        self.bases: dict[int, list[Symbol]] = defaultdict(list)
        self.references = store.all("SELECT file_id, owner, name, receiver, kind, line FROM refs")

    @staticmethod
    def class_of(symbol: Symbol) -> str:
        return symbol.name if symbol.kind in CONTAINERS else symbol.parent.split(".")[-1]

    def inheritance(self) -> Iterator[tuple[Symbol, Symbol, bool, int]]:
        """Links classes to their base classes, and remembers these for later."""
        for row in self.references:
            if row["kind"] not in ("inherit", "implement"):
                continue
            source = self.at.get((row["file_id"], row["owner"]))
            if row["kind"] == "implement":  # Rust: `impl Trait for Type`
                source = next(iter(self.visible_classes(row["file_id"], row["receiver"])[0]), None)
            targets, sure = self.visible_classes(row["file_id"], row["name"]) if source else ([], False)
            for target in targets[:1]:
                if source and target.id != source.id:
                    self.bases[source.id].append(target)
                    yield source, target, sure, row["line"]

    def edges(self) -> list[tuple[int, int, str, int, int]]:
        found: dict[tuple[int, int, str], tuple[int, int]] = {}

        def add(src: int, dst: int, kind: str, sure: bool, line: int) -> None:
            if src != dst:
                old = found.get((src, dst, kind))
                if not old or sure > old[0]:
                    found[src, dst, kind] = (int(sure), line)

        # Inheritance first, because calls to self.x look into the base classes.
        for child, base, sure, line in self.inheritance():
            add(child.id, base.id, "inherit", sure, line)

        for row in self.references:
            if row["kind"] in ("inherit", "implement"):
                continue
            source = self.at.get((row["file_id"], row["owner"])) or self.at.get((row["file_id"], -1))
            if not source:
                continue
            targets, sure = self.resolve(source, row["name"], row["receiver"])
            if row["kind"] == "use" and not sure:
                continue
            for target in targets:
                add(source.id, target.id, row["kind"], sure, row["line"])
                if target.kind in CONTAINERS and row["kind"] == "call":
                    for constructor in self.constructors(target):
                        add(source.id, constructor.id, "call", sure, row["line"])

        # A call to Base.save may run Order.save.
        for id, bases in self.bases.items():
            child = self.symbols[id]
            family = self.family[child.file]
            for name, methods in self.methods.get((family, child.name), ()):
                if name in CONSTRUCTORS:
                    continue
                for base in bases:
                    for above in self.method(base, name):
                        for method in methods:
                            if method.file == child.file or len(self.classes[family, child.name]) == 1:
                                add(above.id, method.id, "override", True, 0)

        for file, rows in self.imports.items():
            here = self.at.get((file, -1))
            for row in rows:
                for module in self.module_files(file, row["module"], row["name"]) if here else ():
                    there = self.at.get((module, -1))
                    if there and here:
                        add(here.id, there.id, "import", True, 0)
        return [(src, dst, kind, sure, line) for (src, dst, kind), (sure, line) in found.items()]

    def constructors(self, target: Symbol) -> list[Symbol]:
        family = self.family[target.file]
        return [method for name in (*CONSTRUCTORS, target.name) for method in self.members.get((family, target.name, name), ()) if method.file == target.file and method.kind == "method"]

    def resolve(self, source: Symbol, name: str, receiver: str, depth: int = 0) -> tuple[list[Symbol], bool]:
        file = source.file
        language = BY_NAME.get(self.files[file]["language"])
        if not language:
            return [], False
        family = self.family[file]
        own_class = self.class_of(source)

        if not receiver:
            if own_class and language.name not in ("python", "javascript", "typescript", "tsx", "php", "rust", "go"):
                methods = self.method_by_class(file, own_class, name)
                if methods:
                    return methods[:1], True
            symbols, sure = self.visible(file, name)
            if symbols:
                return symbols[:1], sure
            if name in COMMON or (len(name) < 4 and family != "c"):  # in C every function has a name of its own
                return [], False
            everywhere = [symbol for symbol in self.anywhere(file, name) if symbol.kind != "method"]
            return (everywhere, family == "c") if len(everywhere) == 1 else ([], False)

        holder = re.sub(r"^\*|[?!]$", "", receiver).strip("()") if receiver in ("(*self)",) else receiver
        if holder in language.this:
            methods = self.method_by_class(file, own_class, name)
            return (methods[:1], True) if methods else ([], False)
        if holder in ("super", "super()", "parent", "base"):
            for symbol in self.visible_classes(file, own_class)[0][:1]:
                for base in self.bases[symbol.id]:
                    if methods := self.method(base, name):
                        return methods[:1], True
            return [], False

        kind = self.type_of(source, holder, depth)
        if kind:
            classes, sure = self.visible_classes(file, kind)
            for symbol in classes[:1]:
                methods = self.method(symbol, name)
                return (methods[:1], sure) if methods else ([], False)
            if self.declared_type(source, holder)[:1] != "=":
                return [], False  # a class from a library
        for row in self.imports[file]:
            if row["alias"] and row["alias"] == holder.split(".")[0]:
                targets = self.module_files(file, row["module"], row["name"])
                if not targets:
                    return [], False  # a library: `io.Copy` has nothing to do with our own Copy
                for target in targets if row["alias"] == holder else ():
                    if symbols := self.exported(target, name):
                        return symbols[:1], True
        classes, sure = self.visible_classes(file, holder.split(".")[-1])
        for symbol in classes[:1]:
            if methods := self.method(symbol, name):
                return methods[:1], sure
        own = own_class and re.search(rf"(^|\.){re.escape(own_class)}$", holder)
        if own and (methods := self.method_by_class(file, own_class, name)):
            return methods[:1], True

        if name in COMMON or len(name) < 4 or name.startswith("__"):
            return [], False
        everywhere = [symbol for symbol in self.anywhere(file, name) if symbol.kind == "method"]
        return (everywhere, False) if len(everywhere) == 1 else ([], False)

    def anywhere(self, file: int, name: str) -> list[Symbol]:
        """Everything with this name. Code that is no test does not use tests."""
        found = self.named.get((self.family[file], name), [])
        return found if self.files[file]["is_test"] else [symbol for symbol in found if not self.files[symbol.file]["is_test"]]

    def type_of(self, source: Symbol, holder: str, depth: int = 0) -> str:
        kind = self.declared_type(source, holder)
        if depth > 4:
            return ""
        if not kind:
            return self.field_type(source, holder, depth + 1)
        if not kind.startswith("="):
            return kind
        receiver, _, name = kind[1:].partition("|")
        for made_by in self.resolve(source, name, receiver, depth + 1)[0][:1]:
            made = made_by.name if made_by.kind in CONTAINERS else self.class_of(made_by) if made_by.returns == "Self" else made_by.returns
            return f"{made_by.file}@{made}" if made else ""
        return ""

    def field_type(self, source: Symbol, holder: str, depth: int) -> str:
        """`s.store`: the type of s, and then of its field. A field can come from a base class."""
        owner, dot, field = holder.replace("->", ".").rpartition(".")
        if not dot or not re.fullmatch(r"\w+", field):
            return ""
        own = owner in ("self", "this", "$this")
        kind = self.class_of(source) if own else self.type_of(source, owner, depth)
        for symbol in self.visible_classes(source.file, kind)[0][:1] if kind else ():
            for holding in self.bases[symbol.id] if own else (symbol, *self.bases[symbol.id]):
                if found := self.type_of(holding, f"self.{field}", depth):
                    return found if "@" in found else f"{holding.file}@{found}"
        return ""

    def declared_type(self, source: Symbol, holder: str) -> str:
        if made := re.match(r"&?([A-Z]\w*)(<[^()]*>)?\(", holder):
            return made[1]
        file = source.file
        key = re.sub(r"^(self|this|\$this|@)(\.|->)?", "self.", holder) if re.match(r"(self|this|\$this)\b|@", holder) else holder
        key = key.replace("->", ".")
        # Functions inside functions see the variables of the outer one.
        for position in (source.position, -1):
            if known := self.types.get((file, position, key)):
                return str(known)
        own_class = self.class_of(source)
        if not own_class:
            return ""
        language = self.files[file]["language"]
        name = key if key.startswith("self.") else f"self.{key}" if language in ("java", "kotlin", "csharp", "swift", "scala", "cpp") else ""
        return self.class_types.get((file, own_class, name), "") if name else ""

    def method(self, owner: Symbol, name: str, depth: int = 0) -> list[Symbol]:
        """A method of a class or of the classes it builds on."""
        family = self.family[owner.file]
        found = self.members.get((family, owner.name, name), [])
        near = [symbol for symbol in found if symbol.file == owner.file] or (found if len(self.classes[family, owner.name]) <= 1 else [])
        if near or depth > 8:
            return near
        for base in self.bases.get(owner.id, ()):
            if above := self.method(base, name, depth + 1):
                return above
        return []

    def method_by_class(self, file: int, own_class: str, name: str) -> list[Symbol]:
        if not own_class:
            return []
        for symbol in self.visible_classes(file, own_class)[0][:1]:
            if methods := self.method(symbol, name):
                return methods
        # Methods can sit in other files than their class (Go, C++, Swift, Rust).
        found = self.members.get((self.family[file], own_class, name), [])
        return [symbol for symbol in found if symbol.file == file] or (found if len(found) == 1 else [])

    def visible_classes(self, file: int, name: str) -> tuple[list[Symbol], bool]:
        """Classes with this name, as seen from a file. `12@Order` is Order as seen from file 12."""
        if seen_from := re.fullmatch(r"(\d+)@(.+)", name):
            file, name = int(seen_from[1]), seen_from[2]
        module, dot, name = name.rpartition(".")
        if dot:  # `http.Handler`, `types.Choice`
            rows = [row for row in self.imports[file] if row["alias"] == module]
            targets = [target for row in rows for target in self.module_files(file, row["module"], row["name"])]
            if found := [symbol for target in targets for symbol in self.exported(target, name) if symbol.kind in CONTAINERS]:
                return found, True
            if rows and not targets:
                return [], False  # a class from a library
        symbols, sure = self.visible(file, name)
        classes = [symbol for symbol in symbols if symbol.kind in CONTAINERS]
        if classes:
            return classes, sure
        everywhere = self.classes.get((self.family[file], name), [])
        return (everywhere, False) if len(everywhere) == 1 else ([], False)

    def visible(self, file: int, name: str) -> tuple[list[Symbol], bool]:
        """What a plain name means in a file."""
        if found := self.top.get((file, name)):
            return found, True
        for row in self.imports[file]:
            if row["alias"] == name:
                for target in self.module_files(file, row["module"], row["name"]):
                    wanted = row["name"] or name
                    if found := self.exported(target, wanted):
                        return found, True
        language = BY_NAME[self.files[file]["language"]]
        if language.folder_scope:
            for other in self.by_folder[posixpath.dirname(self.files[file]["path"])]:
                if self.family[other] == self.family[file] and (found := self.top.get((other, name))):
                    return found, True
        for row in self.imports[file]:
            if row["name"] == "*":
                for target in self.module_files(file, row["module"], ""):
                    if found := self.exported(target, name):
                        return found, True
        return [], False

    def exported(self, file: int, name: str, depth: int = 0) -> list[Symbol]:
        """A name that a file offers, followed through re-exports."""
        if found := self.top.get((file, name)):
            return found
        if name == "default":
            # `export default` has no name here. One class or function in the file is that one.
            only = [symbols[0] for (where, _), symbols in self.top.items() if where == file]
            return only if len(only) == 1 else []
        if BY_NAME.get(self.files[file]["language"]) and BY_NAME[self.files[file]["language"]].folder_scope:
            for other in self.by_folder[posixpath.dirname(self.files[file]["path"])]:
                if found := self.top.get((other, name)):
                    return found
        if depth >= MAX_REEXPORTS:
            return []
        for row in self.imports[file]:
            if row["alias"] == name or row["name"] == "*":
                for target in self.module_files(file, row["module"], row["name"] if row["name"] != "*" else ""):
                    if target != file and (found := self.exported(target, row["name"] if row["alias"] == name and row["name"] else name, depth + 1)):
                        return found
        return []

    # Which file an import means

    def module_files(self, file: int, module: str, name: str = "") -> list[int]:
        language = self.files[file]["language"]
        folder = posixpath.dirname(self.files[file]["path"])
        key = (language, folder, module, name)
        if key not in self.modules:
            self.modules[key] = self._module_files(file, language, folder, module, name)
        return self.modules[key]

    def _module_files(self, file: int, language: str, folder: str, module: str, name: str) -> list[int]:
        if language == "python":
            return self._python(folder, module, name)
        if language in ("javascript", "typescript", "tsx"):
            if module.startswith("."):
                base = posixpath.normpath(posixpath.join(folder, module))
            elif re.match(r"[@~]/", module):
                base = module[2:]
                nearest = [candidate for candidate in self._script(base, anywhere=True)]
                return nearest[:1]
            else:
                return []
            return self._script(base)
        if language == "go":
            for prefix, where in self.go_modules.items():
                if module == prefix or module.startswith(f"{prefix}/"):
                    target = posixpath.normpath(posixpath.join(where, module[len(prefix) :].strip("/"))).lstrip("./")
                    return [id for id in self.by_folder.get("" if target == "." else target, ()) if self.files[id]["language"] == "go"][:1]
            return []
        if language in ("c", "cpp"):
            near = self.by_path.get(posixpath.normpath(posixpath.join(folder, module)))
            return [near] if near else self._ending(module)[:1]
        if language == "ruby":
            found = self.by_path.get(posixpath.normpath(posixpath.join(folder, module)) + ".rb")
            return [found] if found else []
        if language == "lua":
            return self._ending(module.replace(".", "/") + ".lua")[:1] or self._ending(module.replace(".", "/") + "/init.lua")[:1]
        if language == "bash":
            return self._ending(re.sub(r"^.*\$[^/]*/|^\./", "", module))[:1]
        if language == "rust":
            hints = [part for part in module.split("::") if part not in ("crate", "super", "self")]
            owners = [symbol.file for symbol in self.named.get(("rust", name), ()) if symbol.kind != "method"]
            close = [id for id in owners if hints and hints[-1] in re.split(r"[/.]", self.files[id]["path"])]
            return list(dict.fromkeys(close or (owners if len(set(owners)) == 1 and module.split("::")[0] in ("crate", "super", "self") else [])))[:1]
        # Java, Kotlin, Scala, C# and PHP import a class by its full name.
        owners = [symbol.file for symbol in self.classes.get((self.family[file], name), ())]
        parts = module.replace("\\", ".").split(".")
        close = [id for id in owners if parts and parts[-1].lower() in self.files[id]["path"].lower().split("/")]
        return list(dict.fromkeys(close or (owners if len(set(owners)) == 1 else [])))[:1]

    def _python(self, folder: str, module: str, name: str) -> list[int]:
        dots = len(module) - len(module.lstrip("."))
        parts = [part for part in module.split(".") if part]
        if dots:
            base = folder.split("/") if folder else []
            base = base[: len(base) - (dots - 1)] if dots > 1 else base
            options = ["/".join(base + parts)]
        else:
            # `import json` must not find mypackage/json. The folder above a top package is not a package itself.
            wanted = "/".join(parts)
            options = []
            for id in self.by_stem.get(parts[-1] if parts else "", []) + self.by_stem.get("__init__", []):
                stem = self.stems.get(id, "")
                if stem == wanted or stem.endswith(f"/{wanted}"):
                    above = stem[: len(stem) - len(wanted)].rstrip("/")
                    if f"{above}/__init__.py".lstrip("/") not in self.by_path:
                        options.append(stem)
        for option in options:
            # `from package import module` means the module's file.
            for path in ([f"{option}/{name}.py", f"{option}/{name}/__init__.py"] if name and name != "*" else []) + [f"{option}.py", f"{option}/__init__.py", f"{option}.pyi"]:
                if (match := self.by_path.get(path.lstrip("/"))) is not None:
                    return [match]
        return []

    def _script(self, base: str, anywhere: bool = False) -> list[int]:
        plain = re.sub(r"\.(js|jsx|mjs|cjs)$", "", base)
        ends = [base, *(f"{plain}{end}" for end in (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".d.ts", "/index.ts", "/index.tsx", "/index.js", "/index.jsx"))]
        for path in ends:
            if (id := self.by_path.get(path)) is not None:
                return [id]
            if anywhere and (found := self._ending(path)):
                return found
        return []

    def _ending(self, path: str) -> list[int]:
        stem = posixpath.splitext(posixpath.basename(path))[0]
        return [id for id in self.by_stem.get(stem, ()) if f"/{self.files[id]['path']}".endswith(f"/{path}")]


def build(store: Store) -> int:
    """Finds all edges again. It is fast, and one changed file can change edges anywhere."""
    edges = Resolver(store).edges()
    store.db.execute("DELETE FROM edges")
    store.db.executemany("INSERT INTO edges (src, dst, kind, sure, line) VALUES (?, ?, ?, ?, ?)", edges)
    _rank(store)
    return len(edges)


def _rank(store: Store) -> None:
    """PageRank: a symbol matters when symbols that matter use it. Uses in tests count little."""
    ids = [row["id"] for row in store.all("SELECT id FROM symbols ORDER BY id")]
    if not ids:
        return
    at = {id: index for index, id in enumerate(ids)}
    tests = {row["id"] for row in store.all("SELECT s.id FROM symbols s JOIN files f ON f.id = s.file_id WHERE f.is_test")}
    rows = store.all("SELECT src, dst, sure FROM edges WHERE kind != 'override'")
    size = len(ids)
    rank = np.full(size, 1 / size)
    if rows:
        src = np.array([at[row["src"]] for row in rows])
        dst = np.array([at[row["dst"]] for row in rows])
        weight = np.array([(1.0 if row["sure"] else 0.3) * (0.1 if row["src"] in tests else 1.0) for row in rows])
        out = np.bincount(src, weight, size)
        for _ in range(40):
            flow = np.bincount(dst, rank[src] * weight / out[src], size)
            rank = 0.15 / size + 0.85 * (flow + rank[out == 0].sum() / size)
    rank = rank / rank.max()
    store.db.executemany("UPDATE symbols SET rank = ? WHERE id = ?", [(float(value), id) for id, value in zip(ids, rank, strict=True)])
    store.db.execute("UPDATE files SET rank = (SELECT coalesce(max(rank), 0) FROM symbols WHERE file_id = files.id)")


# Questions about the graph

CARD = "s.id, s.name, s.qualname, s.kind, s.signature, s.doc, s.start_line, s.end_line, s.rank, f.path, f.is_test"


def brief(doc: str) -> str:
    """The description itself, without the list of parameters and without markup."""
    text = re.split(r"\s(?::param|:return|:raises|:rtype|:type|@param|@return|@throws|Args:|Parameters:|Returns:|Usage::|Basic Usage)", doc, maxsplit=1)[0]
    text = re.sub(r":\w+:`~?([^`<]+?)(?:\s*<[^`]*>)?`", r"\1", text)
    return re.sub(r"``([^`]+)``", r"\1", text).strip()


def card(row: Any) -> dict[str, Any]:
    item = {key: row[key] for key in ("id", "name", "qualname", "kind", "signature", "start_line", "end_line", "path")} | {"doc": brief(row["doc"])}
    return item | {"is_test": bool(row["is_test"]), "rank": round(row["rank"], 4)}


def find_symbols(store: Store, name: str, limit: int = 20) -> list[dict[str, Any]]:
    """Symbols by id, `path::name`, `Class.method` or name. The most used one comes first."""
    if name.isdigit():
        rows = store.all(f"SELECT {CARD} FROM symbols s JOIN files f ON f.id = s.file_id WHERE s.id = ?", (int(name),))
        return [card(row) for row in rows]
    path, _, rest = name.rpartition("::") if "/" in name or re.search(r"\.\w+::", name) else ("", "", name)
    wanted = re.sub(r"::|#", ".", rest).removesuffix("()")
    where, values = "(s.qualname = ? COLLATE NOCASE OR s.name = ? COLLATE NOCASE OR s.qualname LIKE ? ESCAPE '\\')", [wanted, wanted, "%." + re.sub(r"([%_\\])", r"\\\1", wanted)]
    if path:
        where += " AND f.path LIKE ? ESCAPE '\\'"
        values.append("%" + re.sub(r"([%_\\])", r"\\\1", path))
    if not re.search(r"[/.]\w+$", wanted) or "/" not in wanted:
        where += " AND s.kind != 'file'"
    rows = store.all(
        f"SELECT {CARD} FROM symbols s JOIN files f ON f.id = s.file_id WHERE {where} ORDER BY s.qualname = ? DESC, s.name = ? DESC, f.is_test, s.rank DESC LIMIT ?", (*values, wanted, wanted, limit)
    )
    if not rows and "." in wanted and not path:
        # `requests.api.get`: the first words can be the module.
        parts = wanted.split(".")
        for cut in range(1, len(parts)):
            for row in store.all(f"SELECT {CARD} FROM symbols s JOIN files f ON f.id = s.file_id WHERE s.qualname = ? ORDER BY s.rank DESC LIMIT 50", (".".join(parts[cut:]),)):
                if re.search(rf"(^|/){re.escape(parts[cut - 1])}(\.\w+$|/)", row["path"]):
                    return [card(row)]
    return [card(row) for row in rows]


def neighbors(store: Store, id: int, direction: str) -> list[dict[str, Any]]:
    """`in`: who uses this symbol. `out`: what it uses."""
    mine, other = ("dst", "src") if direction == "in" else ("src", "dst")
    rows = store.all(
        f"SELECT {CARD}, e.kind AS edge, e.sure, e.line FROM edges e JOIN symbols s ON s.id = e.{other} JOIN files f ON f.id = s.file_id "
        f"WHERE e.{mine} = ? ORDER BY f.is_test, e.sure DESC, s.rank DESC",
        (id,),
    )
    return [card(row) | {"edge": row["edge"], "sure": bool(row["sure"]), "line": row["line"]} for row in rows]


def reach(store: Store, starts: list[int], depth: int = 3, sure_only: bool = False) -> dict[int, tuple[int, int, bool]]:
    """Everything that directly or indirectly uses the given symbols: id -> (steps, reached from, sure)."""
    using: dict[int, list[tuple[int, bool]]] = defaultdict(list)
    for row in store.all("SELECT src, dst, kind, sure FROM edges WHERE kind != 'import'"):
        if row["sure"] or not sure_only:
            using[row["dst"]].append((row["src"], bool(row["sure"])))
    found: dict[int, tuple[int, int, bool]] = {id: (0, id, True) for id in starts}
    queue = deque(starts)
    while queue:
        id = queue.popleft()
        steps, _, sure = found[id]
        if steps >= depth:
            continue
        for user, certain in using[id]:
            if user not in found:
                found[user] = (steps + 1, id, sure and certain)
                queue.append(user)
    return found


def path_between(store: Store, start: int, goal: int, limit: int = 12) -> list[int]:
    """The shortest way from one symbol to another along calls and uses."""
    uses: dict[int, list[int]] = defaultdict(list)
    for row in store.all("SELECT src, dst FROM edges WHERE kind != 'import' ORDER BY sure DESC"):
        uses[row["src"]].append(row["dst"])
    before = {start: start}
    queue = deque([(start, 0)])
    while queue:
        id, steps = queue.popleft()
        if id == goal:
            way = [goal]
            while way[-1] != start:
                way.append(before[way[-1]])
            return way[::-1]
        if steps < limit:
            for other in uses[id]:
                if other not in before:
                    before[other] = id
                    queue.append((other, steps + 1))
    return []


def mermaid(symbols: list[dict[str, Any]], edges: list[tuple[int, int, str]]) -> str:
    def label(text: str) -> str:
        return re.sub(r"\s+", " ", text).replace('"', "'").replace("<", "&lt;")[:120]

    known = {symbol["id"] for symbol in symbols}
    lines = ["graph LR"] + [f'  s{symbol["id"]}["{label(symbol["qualname"])}"]' for symbol in symbols]
    return "\n".join(lines + [f"  s{src} -->|{kind}| s{dst}" for src, dst, kind in edges if src in known and dst in known])
