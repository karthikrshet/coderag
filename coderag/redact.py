"""Takes secrets out of code before it is sent to an AI provider."""

from __future__ import annotations

import re

_PATTERNS = [
    re.compile(pattern)
    for pattern in (
        r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)",
        r"\b(?:sk|pk|rk)[-_](?:live|test|proj|ant|or)[-_][\w-]{12,}",
        r"\bsk-[A-Za-z0-9_-]{20,}",
        r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_\w{40,})",
        r"\bglpat-[\w-]{18,}",
        r"\bxox[abeprs]-[\w-]{10,}",
        r"\bA(?:KIA|SIA)[0-9A-Z]{16}\b",
        r"\bAIza[\w-]{30,}",
        r"\bgsk_\w{20,}",
        r"\brzp_(?:live|test)_\w{10,}",
        r"\bnpm_[A-Za-z0-9]{30,}",
        r"\bhf_[A-Za-z0-9]{30,}",
        r"\beyJ[\w-]{10,}\.eyJ[\w-]{10,}\.[\w-]{10,}",
    )
]
_URL_PASSWORD = re.compile(r"(\b[a-z][a-z0-9+.-]*://[^\s:/@'\"]+:)([^\s@'\"]{3,})(@)", re.I)
_ASSIGNED = re.compile(r"""((?:password|passwd|secret|token|api[-_]?key|access[-_]?key|private[-_]?key|client[-_]?secret)["']?\s*[:=]\s*["'])([^"'\s]{8,})(["'])""", re.I)
HIDDEN = "[secret removed]"


def redact(text: str) -> str:
    for pattern in _PATTERNS:
        # A key can fill several lines. Their number stays, so that later line numbers are still right.
        text = pattern.sub(lambda match: HIDDEN + "\n" * match[0].count("\n"), text)
    text = _URL_PASSWORD.sub(rf"\1{HIDDEN}\3", text)
    # `password="..."` in code is often a placeholder. Only values that look random are removed.
    return _ASSIGNED.sub(lambda match: f"{match[1]}{HIDDEN}{match[3]}" if _random(match[2]) else match[0], text)


def _random(value: str) -> bool:
    kinds = sum(bool(re.search(pattern, value)) for pattern in (r"[a-z]", r"[A-Z]", r"\d", r"[^\w]"))
    return len(value) >= 16 and kinds >= 2 and len(set(value)) >= 8 and not re.search(r"\$\{|<|example|your[-_]|change", value, re.I)
