"""Fetches a project from GitHub, GitLab and others into the user's cache folder."""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path


def is_address(text: str) -> bool:
    return bool(re.match(r"https?://", text)) or bool(re.fullmatch(r"[\w.-]+/[\w.-]+", text) and not Path(text).exists())


def cache_folder() -> Path:
    return Path(os.environ.get("CODERAG_CACHE") or Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "coderag")


def fetch(address: str) -> Path:
    """Clones `owner/name` or an https address, or updates the copy from last time."""
    url = address if "://" in address else f"https://github.com/{address}"
    match = re.fullmatch(r"https://([\w.-]+(?::\d+)?)/([\w./~-]+?)(?:\.git)?/?", url)
    if not match or ".." in match[2]:
        raise ValueError(f"{address!r} is not an https address of a repository")
    target = cache_folder() / match[1].replace(":", "_") / match[2]
    # Only https, and never a question on the terminal.
    environment = os.environ | {"GIT_ALLOW_PROTOCOL": "https", "GIT_TERMINAL_PROMPT": "0"}
    if (target / ".git").exists():
        commands = [["git", "-C", str(target), "fetch", "-q", "--depth", "1", "origin", "HEAD"], ["git", "-C", str(target), "reset", "-q", "--hard", "FETCH_HEAD"]]
    else:
        target.parent.mkdir(parents=True, exist_ok=True)
        commands = [["git", "clone", "-q", "--depth", "1", "--no-recurse-submodules", "--", url, str(target)]]
    for command in commands:
        result = subprocess.run(command, env=environment, capture_output=True, text=True)
        if result.returncode:
            raise ValueError(f"{url} could not be fetched: {(result.stderr.strip().splitlines() or ['git failed'])[-1]}")
    return target
