"""The script of the GitHub Action, with a repository on this computer and a stand-in for the gh command."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import git, write

SCRIPT = Path(__file__).parent.parent / "scripts/action.sh"
pytestmark = pytest.mark.skipif(sys.platform == "win32" or not shutil.which("bash"), reason="needs bash")


@pytest.fixture
def pull_request(shop_in_git: Path, tmp_path: Path) -> Path:
    """What actions/checkout leaves: the pull request merged into main, without any history."""
    git(shop_in_git, "checkout", "-q", "-b", "work")
    mail = shop_in_git / "shop/mail.py"
    mail.write_text(mail.read_text().replace("def send_receipt", "def send_letter"))
    git(shop_in_git, "commit", "-qam", "rename")
    git(shop_in_git, "checkout", "-q", "main")
    write(shop_in_git, {"shop/later.py": "def somebody_else():\n    return 1\n"})
    git(shop_in_git, "add", ".")
    git(shop_in_git, "commit", "-qm", "main moved on")
    git(shop_in_git, "checkout", "-q", "-b", "merge")
    git(shop_in_git, "merge", "-q", "--no-ff", "-m", "merge", "work")
    checkout = tmp_path / "checkout"
    subprocess.run(["git", "clone", "-q", "--depth", "1", "--branch", "merge", shop_in_git.as_uri(), str(checkout)], check=True)
    return checkout


def run(checkout: Path, tmp_path: Path, gh: str, **settings: str) -> tuple[int, str, str, str]:
    tools = tmp_path / "tools"
    tools.mkdir(exist_ok=True)
    (tools / "gh").write_text(f'#!/usr/bin/env bash\necho "$@" >> "{tmp_path}/gh.log"\n{gh}\n')
    (tools / "gh").chmod(0o755)
    (tools / "coderag").write_text(f'#!/usr/bin/env bash\nexec "{sys.executable}" -m coderag "$@"\n')
    (tools / "coderag").chmod(0o755)
    (tmp_path / "temp").mkdir(exist_ok=True)
    environment = {
        **os.environ,
        "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}",
        "PYTHONPATH": str(SCRIPT.parent.parent),
        "CODERAG": str(tools / "coderag"),
        "RUNNER_TEMP": str(tmp_path / "temp"),
        "GITHUB_OUTPUT": str(tmp_path / "output"),
        "GITHUB_STEP_SUMMARY": str(tmp_path / "summary.md"),
        "GITHUB_SERVER_URL": "https://github.com",
        "GITHUB_REPOSITORY": "me/shop",
        "HEAD_SHA": "abc123",
        "PULL_REQUEST": "7",
        "BASE": "",
        "BASE_SHA": "",
        "COMMENT": "true",
        "FAIL": "false",
        **settings,
    }
    result = subprocess.run(["bash", str(SCRIPT)], cwd=checkout, env=environment, capture_output=True, text=True)
    log = tmp_path / "gh.log"
    return result.returncode, result.stdout + result.stderr, (tmp_path / "summary.md").read_text(encoding="utf-8"), log.read_text() if log.exists() else ""


def test_the_first_run_writes_a_comment(pull_request: Path, tmp_path: Path) -> None:
    code, output, summary, calls = run(pull_request, tmp_path, "exit 0")
    assert code == 0, output
    assert summary.startswith("<!-- coderag -->\n### What this change can affect")
    assert "`send_receipt` is used in `shop/orders.py:" in summary
    assert "somebody_else" not in summary  # that came from main
    assert "https://github.com/me/shop/blob/abc123/" in summary or "Most used" not in summary
    assert "--method POST repos/me/shop/issues/7/comments -F body=@" in calls


def test_a_later_run_updates_it(pull_request: Path, tmp_path: Path) -> None:
    code, output, _, calls = run(pull_request, tmp_path, 'case "$*" in *--paginate*) echo 42;; esac')
    assert code == 0, output
    assert "--method PATCH repos/me/shop/issues/comments/42 -F body=@" in calls


def test_without_permission_the_summary_is_enough(pull_request: Path, tmp_path: Path) -> None:
    code, output, summary, _ = run(pull_request, tmp_path, "exit 1")
    assert code == 0, output
    assert "::notice::No permission to comment" in output
    assert "send_receipt" in summary


def test_it_can_fail_and_still_comments(pull_request: Path, tmp_path: Path) -> None:
    code, _, _, calls = run(pull_request, tmp_path, "exit 0", FAIL="true")
    assert code == 1
    assert "--method POST" in calls


def test_no_comment_when_it_is_not_wanted(pull_request: Path, tmp_path: Path) -> None:
    assert run(pull_request, tmp_path, "exit 0", COMMENT="false")[3] == ""


def test_a_wrong_base_is_an_error(pull_request: Path, tmp_path: Path) -> None:
    write(tmp_path, {"summary.md": ""})
    code, output, _, _ = run(pull_request, tmp_path, "exit 0", BASE="missing")
    assert code == 2
    assert "coderag:" in output
