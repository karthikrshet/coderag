from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import pytest

from coderag import remote


@pytest.fixture
def commands(monkeypatch: pytest.MonkeyPatch) -> list[tuple[list[str], dict[str, str]]]:
    seen: list[tuple[list[str], dict[str, str]]] = []

    def run(command: list[str], env: dict[str, str], **_: Any) -> subprocess.CompletedProcess[str]:
        seen.append((command, env))
        if "clone" in command:
            (Path(command[-1]) / ".git").mkdir(parents=True)
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(remote.subprocess, "run", run)
    return seen


def test_a_repository_is_cloned_once_and_then_updated(commands: list[tuple[list[str], dict[str, str]]]) -> None:
    first = remote.fetch("pallets/flask")
    assert remote.fetch("https://github.com/pallets/flask.git") == first
    assert first == remote.cache_folder() / "github.com/pallets/flask"
    clone, environment = commands[0]
    assert clone[-3:] == ["--", "https://github.com/pallets/flask", str(first)]
    assert "--no-recurse-submodules" in clone
    assert environment["GIT_ALLOW_PROTOCOL"] == "https"
    assert [command[3] for command, _ in commands[1:]] == ["fetch", "reset"]


@pytest.mark.parametrize(
    "address",
    ["http://github.com/a/b", "https://github.com/a/../../b", "ext::sh -c id", "https://user@host/a/b", "https://github.com/a b", "file:///etc", "https://github.com/", "../..", "--upload-pack=x/y"],
)
def test_other_addresses_are_refused(commands: list[tuple[list[str], dict[str, str]]], address: str) -> None:
    with pytest.raises(ValueError, match="is not an https address"):
        remote.fetch(address)
    assert commands == []


def test_a_folder_wins_over_a_repository(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    assert remote.is_address("pallets/flask")
    (tmp_path / "pallets/flask").mkdir(parents=True)
    assert not remote.is_address("pallets/flask")
    assert not remote.is_address("some/deep/folder")
    assert remote.is_address("https://gitlab.com/a/b")
