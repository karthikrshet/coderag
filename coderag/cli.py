"""The coderag command."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import textwrap
from collections.abc import Callable
from pathlib import Path
from typing import Any

from . import __version__, answer, graph, impact, llm, remote
from .embed import PROVIDERS as EMBEDDINGS
from .index import refresh
from .overview import project_map
from .search import search
from .store import Store

_COLOR = {"bold": "1", "dim": "2", "red": "31", "green": "32", "yellow": "33", "blue": "34", "cyan": "36"}


def paint(text: str, *styles: str) -> str:
    if not sys.stdout.isatty() or os.environ.get("NO_COLOR"):
        return text
    return f"\033[{';'.join(_COLOR[style] for style in styles)}m{text}\033[0m"


class Problem(Exception):
    """Something the person can fix. It is shown without a stack trace."""


def ready(arguments: argparse.Namespace, *, quiet: bool = False) -> Store:
    """Opens the index of the project, after bringing it up to date."""
    place = arguments.project
    if place != "." and remote.is_address(place):
        root = remote.fetch(place)
    else:
        root = Path(place).expanduser().resolve()
    if not root.is_dir():
        raise Problem(f"{place} is not a folder")
    first = not (root / ".coderag" / "index.db").exists()
    interactive = sys.stderr.isatty() and not quiet

    def progress(what: str, done: int, total: int) -> None:
        if interactive and (done % 20 == 0 or done == total - 1):
            print(f"\r{what} {done + 1} of {total}", end="", file=sys.stderr, flush=True)

    report = refresh(root, progress, getattr(arguments, "embeddings", None) or "", getattr(arguments, "embedding_model", None) or "")
    if interactive:
        print("\r\033[K", end="", file=sys.stderr)
    if first and not quiet:
        print(f"Indexed {report.added} files in {report.seconds:.1f} seconds", file=sys.stderr)
    store = Store(root)
    if not store.one("SELECT 1 FROM files LIMIT 1"):
        raise Problem(f"There is no code in {root} that CodeRAG can read")
    return store


def one_symbol(store: Store, name: str) -> dict[str, Any]:
    found = graph.find_symbols(store, name)
    if found:
        return found[0]
    close = dict.fromkeys(hit.symbol["qualname"] for hit in search(store, name, 5) if hit.symbol)
    raise Problem(f"There is no {name!r} in this project." + (f" Did you mean {', '.join(close)}?" if close else ""))


def code(lines: list[str], start: int, limit: int = 0) -> str:
    shown = lines[:limit] if limit else lines
    text = "\n".join(f"{paint(f'{start + at:>5}', 'dim')}  {line}" for at, line in enumerate(shown))
    return text + (f"\n{paint(f'       {len(lines) - limit} more lines', 'dim')}" if limit and len(lines) > limit else "")


def where(item: dict[str, Any]) -> str:
    return paint(f"{item['path']}:{item['start_line']}", "cyan")


# Commands


def cmd_index(arguments: argparse.Namespace) -> None:
    with ready(arguments) as store:
        stats = store.stats()
        if arguments.json:
            return print(json.dumps(stats | {"root": str(store.root)}, indent=2))
        print(f"{paint(stats['name'], 'bold')}  {stats['files']:,} files, {stats['lines']:,} lines, {stats['symbols']:,} functions and classes, {stats['edges']:,} links")
        print(", ".join(f"{name} {count}" for name, count in stats["languages"].items()))
        embeddings = stats["embeddings"] or {"provider": "none"}
        print(paint(f"Search by meaning: {embeddings['provider']}{' ' + embeddings['model'] if embeddings.get('model') else ''}", "dim"))


def cmd_search(arguments: argparse.Namespace) -> None:
    with ready(arguments) as store:
        hits = search(store, " ".join(arguments.query), arguments.limit, tests=True if arguments.tests else False if arguments.no_tests else None)
        if arguments.json:
            return print(json.dumps([hit.as_dict() for hit in hits], indent=2, ensure_ascii=False))
        for hit in hits:
            name = hit.symbol["qualname"] if hit.symbol else hit.title
            print(f"{where(hit.as_dict())}  {paint(name, 'bold')}  {paint(', '.join(hit.why), 'dim')}")
            print(code(hit.text.splitlines(), hit.start_line, arguments.lines) + "\n")
        if not hits:
            print("Nothing matches. Try other words.")


def cmd_ask(arguments: argparse.Namespace) -> None:
    question = " ".join(arguments.question)
    provider = llm.choose(arguments.provider, arguments.model)
    with ready(arguments) as store:
        if not provider:
            keys = ", ".join(variable for _, _, _, variable in llm.PROVIDERS.values() if variable)
            print(f"No AI provider is set, so here is the code that fits best. For a written answer set one of {keys}, or use --provider ollama.\n", file=sys.stderr)
            for source in answer.sources_for(store, question, 4):
                print(f"{where(source.as_dict())}  {paint(source.name, 'bold')}\n{code(source.text.splitlines(), source.start_line, 24)}\n")
            return
        sources: list[dict[str, Any]] = []
        result: dict[str, Any] = {}
        pending = ""
        for event in answer.ask(store, question, provider, deep=arguments.deep):
            if event["type"] == "sources":
                sources = event["sources"]
            elif event["type"] == "text" and not arguments.json:
                # A citation can arrive in two pieces, so an open bracket waits for its end.
                pending += event["text"]
                cut = pending.rfind("[")
                keep = cut if cut != -1 and "]" not in pending[cut:] and len(pending) - cut < 40 else len(pending)
                print(_cited(answer.readable(answer.split_citations(pending[:keep]), sources)), end="", flush=True)
                pending = pending[keep:]
            elif event["type"] == "done":
                result = event
        if arguments.json:
            return print(json.dumps(result | {"sources": sources}, indent=2, ensure_ascii=False))
        print(_cited(answer.readable(pending, sources)) + "\n")
        checked = result["check"]
        if checked["ok"] and not checked["without_citation"]:
            print(paint(f"All {checked['valid']} citations point to real lines, and every statement has one.", "green"))
        else:
            print(paint(f"{checked['valid']} of {len(checked['citations'])} citations point to real lines.", "green" if not checked["invalid"] and checked["valid"] else "yellow"))
        if checked["without_citation"]:
            print(paint(f"{len(checked['without_citation'])} of {checked['statements']} statements have no citation, so check them yourself.", "yellow"))
        if checked["unknown_names"]:
            print(paint(f"Not in the code it read: {', '.join(checked['unknown_names'])}", "red"))


def _cited(text: str) -> str:
    return re.sub(r"\[([^\]\s]+:\d+(?:-\d+)?)\]", lambda match: paint(match[0], "cyan"), text)


def cmd_show(arguments: argparse.Namespace) -> None:
    with ready(arguments) as store:
        symbol = one_symbol(store, arguments.symbol)
        around = {direction: [item for item in graph.neighbors(store, symbol["id"], direction) if item["edge"] != "import"] for direction in ("in", "out")}
        lines = store.lines(symbol["path"], symbol["start_line"], symbol["end_line"]) or []
        if arguments.json:
            return print(json.dumps(symbol | {"code": "\n".join(lines), "used_by": around["in"], "uses": around["out"]}, indent=2, ensure_ascii=False))
        if arguments.mermaid:
            items = {item["id"]: item for item in [symbol, *around["in"][:15], *around["out"][:15]]}
            edges = [(item["id"], symbol["id"], item["edge"]) for item in around["in"]] + [(symbol["id"], item["id"], item["edge"]) for item in around["out"]]
            return print(graph.mermaid(list(items.values()), edges))
        print(f"{where(symbol)}  {symbol['kind']} {paint(symbol['qualname'], 'bold')}\n{code(lines, symbol['start_line'], arguments.lines)}")
        for direction, title in (("in", "Used by"), ("out", "Uses")):
            if around[direction]:
                print(f"\n{paint(title, 'bold')}")
                for item in around[direction][:25]:
                    print(f"  {item['qualname']}  {where(item)}{'' if item['sure'] else paint('  likely', 'dim')}")
                if len(around[direction]) > 25:
                    print(f"  and {len(around[direction]) - 25} more")


def cmd_impact(arguments: argparse.Namespace) -> None:
    with ready(arguments) as store:
        if arguments.symbol:
            result = impact.of_symbols(store, [one_symbol(store, arguments.symbol)], arguments.depth)
        else:
            result = impact.of_changes(store, arguments.base, arguments.depth)
        if arguments.format == "json":
            print(json.dumps(result, indent=2, ensure_ascii=False))
        elif arguments.format == "markdown":
            print(impact.as_markdown(result, arguments.link), end="")
        elif arguments.format == "tests":
            print("\n".join(result["test_files"]))
        else:
            _print_impact(result)
        broken = [item for item in result["removed"] if item["still_used"]]
        if arguments.fail_on_broken and broken:
            raise SystemExit(1)


def _print_impact(result: dict[str, Any]) -> None:
    print(paint(impact.summary(result), "bold"))
    for item in result["removed"]:
        if item["still_used"]:
            print(f"\n{paint(item['qualname'], 'red', 'bold')} was removed, but is still used")
            for use in item["still_used"]:
                print(f"  {paint(use['path'] + ':' + str(use['line']), 'cyan')}  {use['code']}")
    for item in result["changed"]:
        if item["change"] == "signature":
            print(f"\n{paint(item['qualname'], 'yellow', 'bold')} has a new signature\n  before  {item['old_signature']}\n  now     {item['signature']}")
    if result["affected"]:
        print(f"\n{paint('Affected', 'bold')}")
        for item in result["affected"][:30]:
            print(f"  {'  ' * (item['steps'] - 1)}{item['qualname']}  {where(item)}{'' if item['sure'] else paint('  likely', 'dim')}")
        if len(result["affected"]) > 30:
            print(f"  and {len(result['affected']) - 30} more")
    if result["test_files"]:
        print(f"\n{paint('Tests to run', 'bold')}")
        for path in result["test_files"][:20]:
            print(f"  {path}")
    if result["untested"]:
        print(f"\n{paint('No test found that reaches', 'bold')}")
        for item in result["untested"][:15]:
            print(f"  {item['qualname']}  {where(item)}")


def cmd_path(arguments: argparse.Namespace) -> None:
    with ready(arguments) as store:
        way = graph.path_between(store, one_symbol(store, arguments.start)["id"], one_symbol(store, arguments.goal)["id"])
        if not way:
            raise Problem(f"{arguments.start} does not reach {arguments.goal}, as far as the code shows.")
        for step, id in enumerate(way):
            item = graph.find_symbols(store, str(id))[0]
            print(f"{'  ' * step}{item['qualname']}  {where(item)}")


def cmd_map(arguments: argparse.Namespace) -> None:
    with ready(arguments) as store:
        print(project_map(store, arguments.characters))


def cmd_ui(arguments: argparse.Namespace) -> None:
    from .server import run

    with ready(arguments) as store:
        root = store.root
    run(root, host=arguments.host, port=arguments.port, open_browser=not arguments.no_browser, provider=arguments.provider, model=arguments.model)


def cmd_export(arguments: argparse.Namespace) -> None:
    from .export import export

    with ready(arguments) as store:
        target = Path(arguments.output)
        size = export(store, target, link=arguments.link)
    print(f"Wrote {target} ({size / 1_000_000:.1f} MB). It holds the code of the project, so publish it only if the code is public.")


def cmd_mcp(arguments: argparse.Namespace) -> None:
    from .mcp import serve

    root = Path(arguments.project).expanduser().resolve()
    if not root.is_dir():
        raise Problem(f"{arguments.project} is not a folder")
    serve(root)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="coderag",
        description="Ask questions about a codebase, and see what a change can break.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent("""\
            Every command works on the current folder. Use -p for another folder, or a repository such as -p pallets/flask.

            examples:
              coderag search "where are expired sessions removed"
              coderag ask "how does login work?"
              coderag impact --base main
              coderag ui
            """),
    )
    parser.add_argument("--version", action="version", version=f"coderag {__version__}")
    commands = parser.add_subparsers(dest="command", metavar="command", required=True)

    def add(name: str, run: Callable[[argparse.Namespace], None], help: str, *, json_output: bool = False) -> argparse.ArgumentParser:
        command = commands.add_parser(name, help=help, description=help)
        command.set_defaults(run=run)
        command.add_argument("-p", "--project", default=".", help="folder, or repository such as owner/name (default: this folder)")
        if json_output:
            command.add_argument("--json", action="store_true", help="print JSON")
        return command

    def add_ai(command: argparse.ArgumentParser) -> None:
        command.add_argument("--provider", default="", choices=["", *llm.PROVIDERS], metavar="NAME", help=f"{', '.join(llm.PROVIDERS)} (default: the first one with a key)")
        command.add_argument("--model", default="", help="model of that provider")

    command = add("index", cmd_index, "read a project, and show what is in it", json_output=True)
    command.add_argument("--embeddings", choices=["local", *EMBEDDINGS], help="how to search by meaning (default: local, which needs no key)")
    command.add_argument("--embedding-model", help="model of that provider")
    command = add("search", cmd_search, "find code by what it does, or by name", json_output=True)
    command.add_argument("query", nargs="+")
    command.add_argument("-n", "--limit", type=int, default=5)
    command.add_argument("--lines", type=int, default=12, help="lines of code to show for each result")
    group = command.add_mutually_exclusive_group()
    group.add_argument("--tests", action="store_true", help="search tests only")
    group.add_argument("--no-tests", action="store_true", help="leave tests out")
    command = add("ask", cmd_ask, "get an answer with checked citations", json_output=True)
    command.add_argument("question", nargs="+")
    command.add_argument("--deep", action="store_true", help="let the AI plan several searches first")
    add_ai(command)
    command = add("show", cmd_show, "show a function, what uses it, and what it uses", json_output=True)
    command.add_argument("symbol", help="such as Session.request, or src/app.py::main")
    command.add_argument("--lines", type=int, default=60)
    command.add_argument("--mermaid", action="store_true", help="print a Mermaid graph")
    command = add("impact", cmd_impact, "show what a change can break, and which tests to run")
    command.add_argument("symbol", nargs="?", help="a function you want to change (default: look at the changes in git)")
    command.add_argument("--base", default="HEAD", help="branch or commit to compare with (default: the last commit)")
    command.add_argument("--depth", type=int, default=3, choices=range(1, 7), metavar="1-6")
    command.add_argument("--format", choices=["text", "markdown", "json", "tests"], default="text")
    command.add_argument("--link", default="", help="address of the files, for links in Markdown")
    command.add_argument("--fail-on-broken", action="store_true", help="exit with 1 when something removed is still used")
    command = add("path", cmd_path, "show how one function reaches another")
    command.add_argument("start")
    command.add_argument("goal")
    command = add("map", cmd_map, "print the most used code as a short overview")
    command.add_argument("--characters", type=int, default=6000)
    command = add("ui", cmd_ui, "open the web interface")
    command.add_argument("--port", type=int, default=7007)
    command.add_argument("--host", default="127.0.0.1", help="address to listen on; others then need the link with the secret in it (default: only this computer)")
    command.add_argument("--no-browser", action="store_true")
    add_ai(command)
    command = add("export", cmd_export, "write a website about the project that works without a server")
    command.add_argument("output", nargs="?", default="coderag.html")
    command.add_argument("--link", default="", help="address of the files, such as https://github.com/owner/name/blob/main")
    add("mcp", cmd_mcp, "serve the project to Claude, Cursor and other AI apps over MCP")
    return parser


def main(argv: list[str] | None = None) -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    arguments = build_parser().parse_args(argv)
    try:
        arguments.run(arguments)
    except (Problem, llm.ProviderError, impact.GitError, ValueError, RuntimeError) as error:
        print(f"coderag: {error}", file=sys.stderr)
        raise SystemExit(2) from None
    except KeyboardInterrupt:
        raise SystemExit(130) from None
    except BrokenPipeError:
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())


if __name__ == "__main__":
    main()
