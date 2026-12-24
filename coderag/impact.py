"""What a change can break: the changed functions, everything that uses them, and the tests that reach them."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Any
from urllib.parse import quote

from .graph import CARD, card, mermaid, reach
from .languages import language_of
from .parse import CONTAINERS, parse
from .store import Store
from .walk import GIT, decode


class GitError(RuntimeError):
    pass


def git(root: Path, *arguments: str) -> str:
    return git_bytes(root, *arguments).decode(errors="replace")


def git_bytes(root: Path, *arguments: str) -> bytes:
    try:
        result = subprocess.run([*GIT, "-C", str(root), *arguments], capture_output=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise GitError(f"git could not be run: {error}") from None
    if result.returncode:
        raise GitError(result.stderr.decode(errors="replace").strip().splitlines()[-1] if result.stderr else "git failed")
    return result.stdout


def base_of(root: Path, base: str) -> str:
    """The commit where this branch left `base`, so that new work on `base` does not count as a change."""
    if base.startswith("-"):
        raise GitError(f"{base!r} is not a branch or commit")
    try:
        return git(root, "merge-base", base, "HEAD").strip()
    except GitError:
        return git(root, "rev-parse", "--verify", f"{base}^{{commit}}").strip()


def of_changes(store: Store, base: str = "HEAD", depth: int = 3) -> dict[str, Any]:
    root = store.root
    # The index can be a folder inside the repository.
    commit = base_of(root, base)
    listing = git(root, "diff", "--no-ext-diff", "--name-status", "--no-renames", "-z", "--relative", commit, "--", ".").split("\0")[:-1]
    for path in git(root, "ls-files", "--others", "--exclude-standard", "-z").split("\0")[:-1]:
        listing += ["A", path]
    changed: list[dict[str, Any]] = []
    removed: list[dict[str, Any]] = []
    other: list[str] = []
    for status, path in zip(listing[::2], listing[1::2], strict=False):
        language = language_of(path)
        before = _symbols_before(root, commit, path, language) if status != "A" else {}
        now = {
            row["qualname"]: card(row) for row in store.all(f"SELECT {CARD} FROM symbols s JOIN files f ON f.id = s.file_id WHERE f.path = ? AND s.kind != 'file' ORDER BY s.start_line DESC", (path,))
        }
        if not before and not now:
            other.append(path)
            continue
        touched = _touched(root, commit, path) if status != "D" else []
        for name, symbol in now.items():
            old = before.get(name)
            if old is None:
                changed.append(symbol | {"change": "added"})
            elif old["body"] != "\n".join(store.lines(path, symbol["start_line"], symbol["end_line"]) or []):
                inner = [item for item in now.values() if item is not symbol and symbol["start_line"] <= item["start_line"] and item["end_line"] <= symbol["end_line"]]
                own = [line for line in touched if symbol["start_line"] <= line <= symbol["end_line"] and not any(item["start_line"] <= line <= item["end_line"] for item in inner)]
                if inner and not own:
                    continue  # only something inside it changed, and that is listed on its own
                new_signature = old["signature"] != symbol["signature"]
                changed.append(symbol | {"change": "signature" if new_signature else "changed"} | ({"old_signature": old["signature"]} if new_signature else {}))
        for name, old in before.items():
            if name not in now:
                removed.append(
                    {"name": old["name"], "qualname": name, "kind": old["kind"], "path": path, "signature": old["signature"], "still_used": _still_used(store, old["name"], old["parent"], language)}
                )

    result = _affected(store, [item for item in changed if item["change"] != "added"], depth)
    return {"base": base, "commit": commit[:10], "changed": changed, "removed": removed, "other_files": other} | result


def of_symbols(store: Store, symbols: list[dict[str, Any]], depth: int = 3) -> dict[str, Any]:
    changed = [symbol | {"change": "changed"} for symbol in symbols]
    return {"base": "", "commit": "", "changed": changed, "removed": [], "other_files": []} | _affected(store, changed, depth)


def _affected(store: Store, changed: list[dict[str, Any]], depth: int) -> dict[str, Any]:
    starts = {item["id"] for item in changed}
    for item in changed:
        # Whoever changes a class changes its methods for the callers.
        if item["kind"] in CONTAINERS and item["change"] == "signature":
            starts |= {row["id"] for row in store.all("SELECT id FROM symbols WHERE parent = ? AND file_id = (SELECT file_id FROM symbols WHERE id = ?)", (item["qualname"], item["id"]))}
    found = reach(store, sorted(starts), depth)
    reached = {id: value for id, value in found.items() if id not in starts}
    affected: list[dict[str, Any]] = []
    tests: list[dict[str, Any]] = []
    if reached:
        marks = ",".join("?" * len(reached))
        for row in store.all(f"SELECT {CARD} FROM symbols s JOIN files f ON f.id = s.file_id WHERE s.id IN ({marks})", list(reached)):
            steps, via, sure = reached[row["id"]]
            (tests if row["is_test"] else affected).append(card(row) | {"steps": steps, "via": via, "sure": sure})
    affected.sort(key=lambda item: (item["steps"], not item["sure"], -item["rank"], item["path"]))
    tests.sort(key=lambda item: (item["steps"], item["path"], item["start_line"]))
    changed_code = [item for item in changed if not item["is_test"]]
    tested = {id for test in tests for id in _way(found, test["id"])}
    return {
        "affected": affected,
        "tests": tests,
        "test_files": sorted({item["path"] for item in tests} | {item["path"] for item in changed if item["is_test"]}),
        "untested": [item for item in changed_code if item["kind"] not in CONTAINERS and item["id"] not in tested],
    }


def _way(found: dict[int, tuple[int, int, bool]], id: int) -> list[int]:
    way = [id]
    while found[way[-1]][0]:
        way.append(found[way[-1]][1])
    return way


def _symbols_before(root: Path, commit: str, path: str, language: str | None) -> dict[str, dict[str, Any]]:
    if not language:
        return {}
    try:
        text = decode(git_bytes(root, "show", f"{commit}:./{path}"))
    except GitError:
        return {}
    lines = text.splitlines()
    return {
        item.qualname: {"name": item.name, "parent": item.parent, "kind": item.kind, "signature": item.signature, "body": "\n".join(lines[item.start_line - 1 : item.end_line])}
        for item in reversed(parse(text, language).symbols)
    }


def _touched(root: Path, commit: str, path: str) -> list[int]:
    """Lines of the new file that were added, changed, or stand where something was deleted."""
    found: list[int] = []
    for match in re.finditer(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", git(root, "diff", "--no-ext-diff", "--no-textconv", "-U0", "--no-color", "--relative", commit, "--", path), re.M):
        start, count = int(match[1]), int(match[2]) if match[2] is not None else 1
        found += range(start, start + max(count, 1))
    return found


def _still_used(store: Store, name: str, parent: str, language: str | None) -> list[dict[str, Any]]:
    """Places that still use a name that no longer exists anywhere in the project."""
    if store.one("SELECT 1 FROM symbols WHERE name = ? AND kind != 'file'", (name,)):
        return []
    owner = parent.split(".")[-1]
    places = [
        (row["is_test"], row["path"], row["line"])
        for row in store.all("SELECT f.path, f.is_test, r.line, r.receiver FROM refs r JOIN files f ON f.id = r.file_id WHERE r.name = ? AND f.language = ?", (name, language))
        if bool(row["receiver"]) == bool(owner) or not owner
    ]
    if not owner:  # an import of something that is gone fails on its own, also when it gets another name
        for row in store.all("SELECT DISTINCT f.path, f.is_test, f.text FROM imports i JOIN files f ON f.id = i.file_id WHERE i.name = ? AND f.language = ?", (name, language)):
            line = next((at for at, text in enumerate(row["text"].splitlines(), 1) if re.search(rf"\b{re.escape(name)}\b", text)), 0)
            places += [(row["is_test"], row["path"], line)] * bool(line)
    return [{"path": path, "line": line, "code": (store.lines(path, line, line) or [""])[0].strip()[:120]} for _, path, line in sorted(set(places))[:20]]


# Showing it


def summary(result: dict[str, Any]) -> str:
    parts = []
    counts = {kind: sum(item["change"] == kind for item in result["changed"]) for kind in ("changed", "signature", "added")}
    for kind, label in (("changed", "changed"), ("signature", "with a new signature"), ("added", "added")):
        if counts[kind]:
            parts.append(f"{counts[kind]} {label}")
    if result["removed"]:
        parts.append(f"{len(result['removed'])} removed")
    if not parts:
        return "No function or class changed."
    files = len({item["path"] for item in result["affected"]})
    return f"{', '.join(parts)}. {len(result['affected'])} other places in {files} files use them, and {len(result['tests'])} tests reach them."


def _code(text: str) -> str:
    """Names of JavaScript tests are free text, and must not become Markdown."""
    return "`" + re.sub(r"[`\r\n]+", " ", text)[:160].strip() + "`"


def as_markdown(result: dict[str, Any], link: str = "") -> str:
    """For a pull request comment. `link` is the address of the files at this commit."""

    def place(item: dict[str, Any]) -> str:
        where = f"{item['path']}:{item['start_line']}"
        return f"[{_code(item['qualname'])}]({link}/{quote(item['path'])}#L{item['start_line']})" if link else f"{_code(item['qualname'])} ({where})"

    lines = ["### What this change can affect", "", summary(result), ""]
    broken = [item for item in result["removed"] if item["still_used"]]
    if broken:
        lines += ["**Removed, but still used:**", ""]
        for item in broken:
            uses = ", ".join(_code(f"{use['path']}:{use['line']}") for use in item["still_used"][:5])
            lines.append(f"- {_code(item['qualname'])} is used in {uses}")
        lines.append("")
    signatures = [item for item in result["changed"] if item["change"] == "signature"]
    if signatures:
        lines += ["**New signatures, check the callers:**", ""]
        lines += [f"- {place(item)}: {_code(item['old_signature'])} is now {_code(item['signature'])}" for item in signatures[:10]]
        lines.append("")
    if result["affected"]:
        nearest = [item for item in result["affected"] if item["kind"] != "file"][:12]
        lines += ["**Most used code that depends on it:**", ""]
        lines += [f"- {place(item)}, {_steps(item)}{'' if item['sure'] else ' (likely)'}" for item in nearest]
        rest = len(result["affected"]) - len(nearest)
        lines += [f"- and {rest} more"] * (rest > 0) + [""]
        lines += ["<details><summary>Graph</summary>", "", "```mermaid", diagram(result), "```", "", "</details>", ""]
    if result["test_files"]:
        lines += ["**Tests to run:**", "", "```", *result["test_files"][:20], "```", ""]
    if result["untested"]:
        lines += [f"**No test found that reaches:** {', '.join(place(item) for item in result['untested'][:10])}", ""]
    return "\n".join(lines).rstrip() + "\n"


def _steps(item: dict[str, Any]) -> str:
    return "uses it directly" if item["steps"] == 1 else f"{item['steps']} steps away"


def diagram(result: dict[str, Any], limit: int = 24) -> str:
    changed = [item for item in result["changed"] if item["change"] != "added"][:8]
    shown = {item["id"]: item for item in changed}
    edges = []
    for item in result["affected"]:
        if len(shown) >= limit:
            break
        if item["via"] in shown and item["kind"] != "file":
            shown[item["id"]] = item
            edges.append((item["id"], item["via"], "uses"))
    text = mermaid(list(shown.values()), edges)
    return "\n".join([text, "  classDef changed fill:#f59e0b,stroke:#b45309,color:#111", f"  class {','.join('s' + str(item['id']) for item in changed)} changed"]) if changed else text
