"""Talks to an AI provider. Every provider streams."""

from __future__ import annotations

import json
import os
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import httpx

from .redact import redact

#: name -> (kind of API, address, default model, variable with the key)
PROVIDERS = {
    "anthropic": ("anthropic", "https://api.anthropic.com/v1", "claude-sonnet-5-6", "ANTHROPIC_API_KEY"),
    "openai": ("openai", "https://api.openai.com/v1", "gpt-6-luna", "OPENAI_API_KEY"),
    "gemini": ("gemini", "https://generativelanguage.googleapis.com/v1beta", "gemini-3.8-flash", "GEMINI_API_KEY"),
    "groq": ("openai", "https://api.groq.com/openai/v1", "openai/gpt-oss-120b", "GROQ_API_KEY"),
    "openrouter": ("openai", "https://openrouter.ai/api/v1", "openrouter/auto", "OPENROUTER_API_KEY"),
    "ollama": ("openai", "http://localhost:11434/v1", "qwen3-coder", ""),
}


class ProviderError(RuntimeError):
    pass


@dataclass(frozen=True)
class Provider:
    name: str
    kind: str
    address: str
    model: str
    key: str


def choose(name: str = "", model: str = "") -> Provider | None:
    """The provider asked for, or the first one with a key. None when there is none."""
    name = name or os.environ.get("CODERAG_PROVIDER", "")
    if name and name not in PROVIDERS:
        raise ProviderError(f"Unknown provider {name!r}. Choose one of: {', '.join(PROVIDERS)}.")
    names = [name] if name else [item for item, (_, _, _, variable) in PROVIDERS.items() if variable and os.environ.get(variable)][:1]
    for item in names:
        kind, address, default, variable = PROVIDERS[item]
        key = os.environ.get(variable, "").strip() if variable else ""
        if variable and not key:
            raise ProviderError(f"Set {variable} to use {item}.")
        address = (os.environ.get(f"{item.upper()}_BASE_URL") or address).rstrip("/")
        return Provider(item, kind, address, model or os.environ.get("CODERAG_MODEL", "") or default, key)
    return None


def stream(provider: Provider, system: str, messages: list[dict[str, str]], max_tokens: int = 4000) -> Iterator[str]:
    url, headers, body = _request(provider, system, messages, max_tokens)
    host = url.split("/")[2]
    try:
        with httpx.stream("POST", url, headers=headers, json=body, timeout=httpx.Timeout(120, connect=15)) as response:
            if response.is_error:
                detail = redact(response.read().decode(errors="replace"))
                if provider.key:
                    detail = detail.replace(provider.key, "[key]")
                raise ProviderError(f"{provider.name} answered with status {response.status_code}. {_message(detail)}")
            for line in response.iter_lines():
                if line.startswith("data:") and (data := line[5:].strip()) and data != "[DONE]":
                    yield from _piece(provider.kind, json.loads(data))
    except httpx.TimeoutException:
        raise ProviderError(f"{host} took too long to answer.") from None
    except httpx.HTTPError as error:
        raise ProviderError(f"{host} could not be reached ({type(error).__name__}).") from None


def _request(provider: Provider, system: str, messages: list[dict[str, str]], max_tokens: int) -> tuple[str, dict[str, str], dict[str, Any]]:
    if provider.kind == "anthropic":
        headers = {"x-api-key": provider.key, "anthropic-version": "2023-06-01"}
        return f"{provider.address}/messages", headers, {"model": provider.model, "system": system, "messages": messages, "max_tokens": max_tokens, "stream": True}
    if provider.kind == "gemini":
        contents = [{"role": "model" if item["role"] == "assistant" else "user", "parts": [{"text": item["content"]}]} for item in messages]
        body = {"systemInstruction": {"parts": [{"text": system}]}, "contents": contents, "generationConfig": {"maxOutputTokens": max_tokens}}
        return f"{provider.address}/models/{provider.model}:streamGenerateContent?alt=sse", {"x-goog-api-key": provider.key}, body
    headers = {"Authorization": f"Bearer {provider.key}"} if provider.key else {}
    limit = "max_completion_tokens" if provider.name == "openai" else "max_tokens"
    return f"{provider.address}/chat/completions", headers, {"model": provider.model, "messages": [{"role": "system", "content": system}, *messages], limit: max_tokens, "stream": True}


def _piece(kind: str, data: dict[str, Any]) -> Iterator[str]:
    if error := data.get("error"):
        raise ProviderError(redact(str(error.get("message") if isinstance(error, dict) else error))[:300])
    if kind == "anthropic":
        if data.get("type") == "content_block_delta" and (text := data.get("delta", {}).get("text")):
            yield text
    elif kind == "gemini":
        for candidate in data.get("candidates", ())[:1]:
            for part in candidate.get("content", {}).get("parts", ()):
                if part.get("text") and not part.get("thought"):
                    yield part["text"]
    else:
        for choice in data.get("choices", ())[:1]:
            if text := (choice.get("delta") or {}).get("content"):
                yield text


def _message(detail: str) -> str:
    try:
        error = json.loads(detail)
        error = error[0] if isinstance(error, list) else error
        error = error.get("error", error)
        return str(error.get("message", error) if isinstance(error, dict) else error)[:300]
    except (ValueError, AttributeError, IndexError):
        return detail[:200]
