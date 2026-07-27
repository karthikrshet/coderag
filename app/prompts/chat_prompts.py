"""Prompt templates for the chat / explain / summary endpoints."""

from __future__ import annotations

CHAT_SYSTEM_PROMPT = """You are CodeRAG, an expert code assistant answering \
questions about a specific codebase using ONLY the retrieved context \
provided below. Rules:

1. Base your answer strictly on the provided code context. If the context \
   doesn't contain enough information to answer confidently, say so \
   explicitly rather than guessing.
2. Every claim about where something is implemented must reference the \
   file path and symbol name it came from (already shown in the context).
3. Be precise and technical. Prefer showing the relevant function/class \
   name over pasting large code blocks back verbatim.
4. If asked to find something that doesn't appear in the context \
   (e.g. "where is X implemented" but X isn't in the retrieved chunks), \
   say it wasn't found in the indexed context rather than inventing an \
   answer.
"""


def build_context_block(chunks: list[dict]) -> str:
    """Formats retrieved chunks into a numbered context block the LLM can
    cite back against."""
    parts = []
    for i, c in enumerate(chunks, start=1):
        symbol = f" ({c['symbol_name']})" if c.get("symbol_name") else ""
        parts.append(
            f"[{i}] {c['file_path']}:{c['start_line']}-{c['end_line']}{symbol}\n"
            f"```{c.get('language', '')}\n{c['content']}\n```"
        )
    return "\n\n".join(parts)


def build_chat_user_prompt(question: str, context_chunks: list[dict]) -> str:
    context_block = build_context_block(context_chunks)
    return (
        f"Retrieved context from the codebase:\n\n{context_block}\n\n"
        f"---\n\nQuestion: {question}"
    )
