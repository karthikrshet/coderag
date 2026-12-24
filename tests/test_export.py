from __future__ import annotations

import base64
import gzip
import hashlib
import json
import re
from pathlib import Path
from typing import Any

import pytest
from conftest import Make

from coderag.export import export
from coderag.redact import HIDDEN
from coderag.store import Store


def data_in(html: str) -> dict[str, Any]:
    match = re.search(r'<script type="text/plain" id="data">([^<]+)</script>', html)
    assert match
    return json.loads(gzip.decompress(base64.b64decode(match[1])))  # type: ignore[no-any-return]


def test_one_file_holds_everything(shop: Store, tmp_path: Path) -> None:
    target = tmp_path / "out" / "shop.html"
    written, size = export(shop, target, link="https://example.com/blob/main/")
    html = target.read_bytes().decode()
    assert (written, size) == (target, len(html.encode()))
    assert not re.search(r'(?:src|href)="(?!data:)[^"]*\.(?:js|css|svg)"', html)
    assert "import " not in re.sub(r"//.*|/\*.*?\*/", "", "\n".join(line for line in html.splitlines() if line.startswith("import ")))
    data = data_in(html)
    assert {file["path"] for file in data["files"]} == {row["path"] for row in shop.all("SELECT path FROM files")}
    assert data["link"] == "https://example.com/blob/main"
    assert export(shop, tmp_path / "site")[0] == tmp_path / "site" / "index.html"


def test_the_page_only_runs_its_own_code(shop: Store, tmp_path: Path) -> None:
    export(shop, tmp_path / "a.html")
    html = (tmp_path / "a.html").read_bytes().decode()
    script = html.split('<script type="module">')[1].split("</script>")[0]
    style = html.split("<style>")[1].split("</style>")[0]
    for text in (script, style):
        assert base64.b64encode(hashlib.sha256(text.encode()).digest()).decode() in html.split("Content-Security-Policy")[1][:600]


def test_code_cannot_get_out_of_the_data(make: Make, tmp_path: Path) -> None:
    store = make({"a.py": 'def run():\n    """</script><script>alert(1)</script>"""\n    return "</script><img src=x onerror=alert(1)>"\n'})
    export(store, tmp_path / "a.html")
    assert "alert(1)" not in (tmp_path / "a.html").read_text(encoding="utf-8")


def test_secrets_are_not_published(make: Make, tmp_path: Path) -> None:
    key = "ghp_" + "aB3dE6gH9" * 4
    export(make({"a.py": f'def run():\n    return "{key}"\n'}), tmp_path / "a.html")
    data = str(data_in((tmp_path / "a.html").read_text(encoding="utf-8")))
    assert key not in data and HIDDEN in data


def test_a_link_has_to_be_a_web_address(shop: Store, tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="--link"):
        export(shop, tmp_path / "a.html", link="javascript:alert(1)//")
