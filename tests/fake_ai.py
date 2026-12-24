"""A stand-in for the AI providers, so that no test needs a key or the internet."""

from __future__ import annotations

import json
import re
import threading
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any


class FakeAI:
    """Speaks the protocols of Anthropic, OpenAI, Gemini, Voyage and Ollama. `reply` gets the prompt and returns the text."""

    def __init__(self, reply: Callable[[str], str] | None = None, status: int = 200, port: int = 0) -> None:
        self.requests: list[tuple[str, dict[str, str], Any]] = []
        self.reply = reply or (lambda prompt: "Yes [1:1].")
        self.status = status
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_: object) -> None:
                pass

            def do_POST(self) -> None:
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                fake.requests.append((self.path, {name.lower(): value for name, value in self.headers.items()}, body))
                if fake.status != 200:
                    return self.send(json.dumps({"error": {"message": f"Bad key {self.headers.get('x-api-key', '')}"}}).encode(), "application/json", fake.status)
                if "mbed" in self.path:
                    return self.send(json.dumps(fake.embeddings(self.path, body)).encode(), "application/json")
                self.send(b"".join(b"data: " + json.dumps(event).encode() + b"\n\n" for event in fake.events(self.path, body)), "text/event-stream")

            def send(self, data: bytes, kind: str, status: int = 200) -> None:
                self.send_response(status)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        self.address = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def events(self, path: str, body: dict[str, Any]) -> list[dict[str, Any]]:
        if "Generate" in path:
            text = self.reply(body["contents"][-1]["parts"][0]["text"])
            return [{"candidates": [{"content": {"parts": [{"text": piece}]}}]} for piece in self.pieces(text)]
        text = self.reply(body["messages"][-1]["content"])
        if path.endswith("/messages"):
            return [{"type": "message_start"}, *({"type": "content_block_delta", "delta": {"type": "text_delta", "text": piece}} for piece in self.pieces(text)), {"type": "message_stop"}]
        return [{"choices": [{"delta": {"content": piece}}]} for piece in self.pieces(text)]

    @staticmethod
    def pieces(text: str) -> list[str]:
        return [text[at : at + 7] for at in range(0, len(text), 7)]

    def embeddings(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        def vector(text: str) -> list[float]:
            """Texts that share words are close together."""
            values = [0.01] * 64
            for word in re.findall(r"[a-z]{3,}", text.lower()):
                values[sum(map(ord, word)) % 64] += 1
            return values

        if "batchEmbed" in path:
            return {"embeddings": [{"values": vector(item["content"]["parts"][0]["text"])} for item in body["requests"]]}
        if path.endswith("/api/embed"):
            return {"embeddings": [vector(text) for text in body["input"]]}
        return {"data": [{"index": at, "embedding": vector(text)} for at, text in reversed(list(enumerate(body["input"])))]}

    def __enter__(self) -> FakeAI:
        return self

    def __exit__(self, *_: object) -> None:
        self.server.shutdown()
        self.server.server_close()
