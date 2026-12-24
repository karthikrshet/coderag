"""The web interface, for one person on their own computer."""

from __future__ import annotations

import json
import re
import secrets
import threading
import webbrowser
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from . import answer, graph, impact, llm, views
from .index import refresh
from .search import search
from .store import Store

WEB = Path(__file__).parent / "web"
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml"}
CSP = "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
MAX_BODY = 200_000


class BadRequest(Exception):
    pass


class App:
    def __init__(self, root: Path, provider: str = "", model: str = "") -> None:
        self.root = root
        self.provider = provider
        self.model = model
        self.lock = threading.Lock()

    def store(self, fresh: bool = False) -> Store:
        if fresh:
            with self.lock:  # two requests must not write the index at once
                refresh(self.root)
        return Store(self.root)

    def choose(self) -> llm.Provider | None:
        try:
            return llm.choose(self.provider, self.model)
        except llm.ProviderError:
            return None

    def get(self, path: str, query: dict[str, str]) -> Any:
        if path == "/api/project":
            provider = self.choose()
            with self.store(fresh=True) as store:
                return views.project(store) | {"ai": {"provider": provider.name, "model": provider.model} if provider else None, "git": (self.root / ".git").exists()}
        if path == "/api/search":
            tests = {"only": True, "none": False}.get(query.get("tests", ""))
            with self.store() as store:
                return [hit.as_dict() for hit in search(store, query.get("q", "")[:500], 12, tests=tests)]
        if path == "/api/symbol":
            with self.store() as store:
                found = [{"id": int(query["id"])}] if query.get("id", "").isdigit() else graph.find_symbols(store, query.get("name", ""), 1)
                return views.symbol(store, found[0]["id"]) if found else None
        if path == "/api/file":
            with self.store() as store:
                return views.file(store, query.get("path", ""))
        if path == "/api/impact":
            with self.store(fresh=True) as store:
                if query.get("id", "").isdigit():
                    return impact.of_symbols(store, graph.find_symbols(store, query["id"]))
                try:
                    return impact.of_changes(store, query.get("base") or "HEAD")
                except impact.GitError as error:
                    raise BadRequest(str(error)) from None
        return None


def handler(app: App, token: str) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "coderag"
        sys_version = ""

        def log_message(self, format: str, *args: Any) -> None:
            pass

        def allowed(self) -> bool:
            """Keeps other websites out: they can send requests to this address, but not with our name in Host and Origin."""
            host = self.headers.get("Host", "")
            if not token and not re.fullmatch(r"(localhost|127\.0\.0\.1|\[::1\])(:\d+)?", host):
                return False
            origin = self.headers.get("Origin")
            if origin and urlsplit(origin).netloc != host:
                return False
            if self.headers.get("Sec-Fetch-Site", "same-origin") not in ("same-origin", "none"):
                return False
            if token:
                given = SimpleCookie(self.headers.get("Cookie", "")).get("coderag")
                return bool(given) and secrets.compare_digest(given.value, token) if given else False
            return True

        def reply(self, status: int, body: bytes, kind: str, extra: dict[str, str] | None = None) -> None:
            self.send_response(status)
            for name, value in {
                "Content-Type": kind,
                "Content-Length": str(len(body)),
                "Content-Security-Policy": CSP,
                "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "no-referrer",
                "Cross-Origin-Resource-Policy": "same-origin",
                "Cache-Control": "no-store",
                **(extra or {}),
            }.items():
                self.send_header(name, value)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def json(self, data: Any, status: int = 200) -> None:
            self.reply(status, json.dumps(data, ensure_ascii=False).encode(), "application/json; charset=utf-8")

        def do_GET(self) -> None:
            url = urlsplit(self.path)
            query = {name: values[0] for name, values in parse_qs(url.query).items()}
            if token and secrets.compare_digest(query.get("token", ""), token):
                return self.reply(303, b"", "text/plain", {"Location": "/", "Set-Cookie": f"coderag={token}; HttpOnly; SameSite=Strict; Path=/"})
            if not self.allowed():
                return self.json({"error": "Open the address that coderag ui printed."}, 403)
            if url.path.startswith("/api/"):
                try:
                    data = app.get(url.path, query)
                except BadRequest as error:
                    return self.json({"error": str(error)}, 400)
                except Exception as error:
                    return self.json({"error": f"{type(error).__name__}: {error}"}, 500)
                return self.json(data) if data is not None else self.json({"error": "Not found"}, 404)
            name = "index.html" if url.path == "/" else url.path[1:]
            file = WEB / name
            if not re.fullmatch(r"[\w-]+\.(html|js|css|svg)", name) or not file.is_file():
                return self.reply(404, b"Not found", "text/plain")
            self.reply(200, file.read_bytes(), TYPES[file.suffix])

        def do_POST(self) -> None:
            length = self.headers.get("Content-Length", "")
            if not self.allowed() or self.headers.get("Content-Type", "").split(";")[0] != "application/json":
                self.close_connection = True
                return self.json({"error": "Not allowed"}, 403)
            if self.path != "/api/ask" or not length.isdigit() or int(length) > MAX_BODY:
                self.close_connection = True
                return self.json({"error": "Not found"}, 404)
            try:
                body = json.loads(self.rfile.read(int(length)))
                question = str(body["question"]).strip()[:4000]
                history = [{"role": str(item["role"]), "content": str(item["content"])[:20_000]} for item in body.get("history", []) if item["role"] in ("user", "assistant")]
            except (ValueError, KeyError, TypeError, AttributeError):
                return self.json({"error": "Ask a question"}, 400)
            provider = app.choose()
            if not question or not provider:
                return self.json({"error": "No AI provider is set" if question else "Ask a question"}, 400)
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Connection", "close")
            self.end_headers()
            self.close_connection = True
            try:
                with app.store() as store:
                    for event in answer.ask(store, question, provider, deep=bool(body.get("deep")), history=history):
                        self.wfile.write(json.dumps(event, ensure_ascii=False).encode() + b"\n")
                        self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                pass  # the person closed the page
            except Exception as error:
                message = str(error) if isinstance(error, llm.ProviderError) else f"{type(error).__name__}: {error}"
                self.wfile.write(json.dumps({"type": "error", "error": message}).encode() + b"\n")

    return Handler


def make_server(root: Path, *, host: str = "127.0.0.1", port: int = 7007, provider: str = "", model: str = "") -> tuple[ThreadingHTTPServer, str]:
    """On another address than this computer, the page needs the secret in the link."""
    local = host in ("127.0.0.1", "localhost", "::1")
    token = "" if local else secrets.token_urlsafe(24)
    server = ThreadingHTTPServer((host, port), handler(App(root, provider, model), token))
    server.daemon_threads = True
    shown = "localhost" if local or host == "0.0.0.0" else host  # noqa: S104
    return server, f"http://{shown}:{server.server_address[1]}/{f'?token={token}' if token else ''}"


def run(root: Path, *, host: str = "127.0.0.1", port: int = 7007, open_browser: bool = True, provider: str = "", model: str = "") -> None:
    llm.choose(provider, model)  # complain about a missing key now, not later
    for candidate in (port, 0):  # any free port when this one is taken
        try:
            server, address = make_server(root, host=host, port=candidate, provider=provider, model=model)
            break
        except OSError:
            if not candidate:
                raise
    print(f"CodeRAG is open at {address}\nPress Ctrl C to stop.", flush=True)
    if open_browser:
        threading.Timer(0.3, webbrowser.open, [address]).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
