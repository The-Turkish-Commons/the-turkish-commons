"""Dated copies of license pages: the command, the record, and how runs use them."""

from __future__ import annotations

import hashlib
import json
import threading
import urllib.request
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, ClassVar

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from datatrove.data import Document

from synthetic import LICENSE_PAGE_SHA256, snapshot_inputs, write_license_snapshot
from the_turkish_commons import cli
from the_turkish_commons.config import ConfigError, parse_config
from the_turkish_commons.download import Downloader
from the_turkish_commons.dt.steps import LicenseSnapshotStamp
from the_turkish_commons.license_snapshot import (
    fetch_license_snapshot,
    load_license_snapshot,
    record_path,
    snapshot_files,
)
from the_turkish_commons.release import ReleaseError, build_release
from the_turkish_commons.runner import InputError, run_source
from the_turkish_commons.schema import ARROW_SCHEMA
from the_turkish_commons.sources.registry import LicensePage, available_sources, get_source

BODY = b"<html><body><p>The dumps are licensed under CC BY-SA 4.0.</p></body></html>\n"


class _Site(BaseHTTPRequestHandler):
    requests: ClassVar[list[str]] = []

    def log_message(self, format: str, *args: Any) -> None:
        pass

    def do_GET(self) -> None:
        _Site.requests.append(self.path)
        if self.path == "/old-legal":
            self.send_response(301)
            self.send_header("Location", "/legal.html")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if self.path != "/legal.html":
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(BODY)))
        self.end_headers()
        self.wfile.write(BODY)


@pytest.fixture
def site() -> Iterator[str]:
    _Site.requests = []
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Site)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{httpd.server_address[1]}"
    finally:
        httpd.shutdown()
        httpd.server_close()


def local_downloader() -> Downloader:
    return Downloader(
        user_agent="TTC/test (+https://example.org/ttc)",
        min_interval=0.0,
        opener=urllib.request.build_opener(urllib.request.ProxyHandler({})),
    )


def test_fetch_writes_the_page_as_served_and_its_record(site: str, tmp_path: Path) -> None:
    page = LicensePage(f"{site}/evidence", copy_from=f"{site}/old-legal")
    dest = tmp_path / "legal.html"
    record = fetch_license_snapshot(page, dest, downloader=local_downloader())
    assert dest.read_bytes() == BODY
    assert record == json.loads(record_path(dest).read_text(encoding="utf-8"))
    assert {key: value for key, value in record.items() if key != "retrieved_at"} == {
        "evidence": f"{site}/evidence",
        "url": f"{site}/old-legal",
        "final_url": f"{site}/legal.html",
        "status": 200,
        "content_type": "text/html; charset=utf-8",
        "size": len(BODY),
        "sha256": hashlib.sha256(BODY).hexdigest(),
    }
    assert record["retrieved_at"].endswith("Z")
    with pytest.raises(FileExistsError, match="never overwritten"):
        fetch_license_snapshot(page, dest, downloader=local_downloader())
    copy = load_license_snapshot(dest, page)
    assert (copy.file, copy.evidence, copy.sha256) == (
        "legal.html",
        f"{site}/evidence",
        hashlib.sha256(BODY).hexdigest(),
    )


def test_a_partial_copy_is_never_continued(site: str, tmp_path: Path) -> None:
    dest = tmp_path / "legal.html"
    dest.with_name("legal.html.part").write_bytes(b"<html>stale")
    fetch_license_snapshot(LicensePage(f"{site}/legal.html"), dest, downloader=local_downloader())
    assert dest.read_bytes() == BODY


def test_a_page_that_is_not_served_leaves_no_record(site: str, tmp_path: Path) -> None:
    dest = tmp_path / "missing.html"
    with pytest.raises(Exception, match="HTTP 404"):
        fetch_license_snapshot(LicensePage(f"{site}/missing"), dest, downloader=local_downloader())
    assert not dest.exists() and not record_path(dest).exists()


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"evidence": "https://example.org/other"}, "not of"),
        ({"url": "https://example.org/other"}, "not of"),
        ({"status": 404}, "HTTP 404"),
        ({"sha256": "0" * 64}, "does not match"),
        ({"retrieved_at": ""}, "no retrieval time"),
    ],
)
def test_load_checks_the_record(tmp_path: Path, change: dict[str, Any], message: str) -> None:
    page = LicensePage("https://example.org/legal.html")
    name = write_license_snapshot(tmp_path, page, **change)
    with pytest.raises(ValueError, match=message):
        load_license_snapshot(tmp_path / name, page)


def test_load_needs_the_record(tmp_path: Path) -> None:
    page = LicensePage("https://example.org/legal.html")
    name = write_license_snapshot(tmp_path, page)
    record_path(tmp_path / name).unlink()
    with pytest.raises(ValueError, match="cannot read the record"):
        load_license_snapshot(tmp_path / name, page)


def test_sources_name_their_license_pages() -> None:
    pages = {name: get_source(name).license_page for name in available_sources()}
    dumps = LicensePage("https://dumps.wikimedia.org/legal.html")
    assert {name: pages[name] for name in ("wikipedia", "wiktionary", "wikibooks")} == {
        "wikipedia": dumps,
        "wiktionary": dumps,
        "wikibooks": dumps,
    }
    assert pages["tatoeba"] == LicensePage("https://tatoeba.org/en/downloads")
    mevzuat = pages["mevzuat"]
    assert mevzuat is not None
    assert mevzuat.evidence.endswith("/mevzuat?MevzuatNo=5846&MevzuatTur=1&MevzuatTertip=3")
    assert mevzuat.url.endswith(
        "/anasayfa/MevzuatFihristDetayIframe?MevzuatTur=1&MevzuatNo=5846&MevzuatTertip=3"
    )
    # Their license rests on this repository's reviewed list, or on the input itself.
    assert pages["wikisource"] is None and pages["jsonl"] is None


def test_cli_refuses_a_source_without_a_license_page(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["license-snapshot", "wikisource", str(tmp_path / "x.html")]) == 1
    assert "does not rest on a web page" in capsys.readouterr().err
    assert not (tmp_path / "x.html").exists()


def wiktionary_config(tmp_path: Path, **changes: Any) -> dict[str, Any]:
    dump = tmp_path / "in" / "trwiktionary_content-20261213-00000.json.bz2"
    return {
        "source": "wiktionary",
        "snapshot": "20261213",
        "run_id": "test-run",
        "version": "v0.0",
        "data_dir": str(tmp_path / "data"),
        "inputs": [{"path": str(dump)}, *snapshot_inputs(tmp_path / "in")],
        "license_snapshot": "license.html",
        **changes,
    }


def test_config_needs_a_copy_for_a_source_with_a_license_page(tmp_path: Path) -> None:
    config = parse_config(wiktionary_config(tmp_path), tmp_path)
    assert config.license_snapshot == "license.html"
    data = wiktionary_config(tmp_path)
    del data["license_snapshot"]
    with pytest.raises(ConfigError, match="ttc license-snapshot wiktionary"):
        parse_config(data, tmp_path)
    data = wiktionary_config(tmp_path)
    data["inputs"] = data["inputs"][:2]  # the record is missing
    with pytest.raises(
        ConfigError, match=r"side inputs that are not inputs: \['license.html.json'\]"
    ):
        parse_config(data, tmp_path)
    with pytest.raises(ConfigError, match="license_snapshot: use letters"):
        parse_config(wiktionary_config(tmp_path, license_snapshot="../license.html"), tmp_path)
    assert snapshot_files("license.html") == {"license.html", "license.html.json"}


def test_config_refuses_a_copy_for_a_source_without_one(tmp_path: Path) -> None:
    data = {
        "source": "wikisource",
        "snapshot": "20261213",
        "run_id": "test-run",
        "version": "v0.0",
        "inputs": [{"path": "trwikisource_content-20261213-00000.json.bz2"}],
        "license_snapshot": "license.html",
    }
    with pytest.raises(ConfigError, match="does not rest on a web page"):
        parse_config(data, tmp_path)


def test_run_refuses_a_copy_of_another_page(tmp_path: Path) -> None:
    write_license_snapshot(tmp_path / "in", LicensePage("https://example.org/other.html"))
    # The copy is checked before the dump is read, so the dump can be empty.
    (tmp_path / "in" / "trwiktionary_content-20261213-00000.json.bz2").write_bytes(b"")
    config = parse_config(wiktionary_config(tmp_path), tmp_path)
    with pytest.raises(InputError, match=r"not of 'https://dumps\.wikimedia\.org/legal\.html'"):
        run_source(config)


def test_the_stamp_gives_every_document_the_copy() -> None:
    stamp = LicenseSnapshotStamp("https://example.org/legal.html", LICENSE_PAGE_SHA256)
    documents = [
        Document(
            text="Metin.", id="a", metadata={"license_evidence": "https://example.org/legal.html"}
        )
    ]
    stamped = list(stamp.run(iter(documents)))
    assert stamped[0].metadata["license_snapshot_sha256"] == LICENSE_PAGE_SHA256
    other = Document(text="Metin.", id="b", metadata={"license_evidence": "docs/x.md"})
    with pytest.raises(ValueError, match="is not the copied license page"):
        list(stamp.run(iter([other])))


def test_release_refuses_another_schema_version(tmp_path: Path) -> None:
    processed = tmp_path / "processed"
    path = processed / "cc_by_sa" / "wikipedia_tr" / "000_00000.parquet"
    path.parent.mkdir(parents=True)
    old_schema = ARROW_SCHEMA.with_metadata({"ttc_schema_version": "0.2.0"})
    pq.write_table(pa.Table.from_pylist([], schema=old_schema), path)
    with pytest.raises(ReleaseError, match=r"schema 0.2.0, but this code releases schema 0.4.0"):
        build_release(processed, tmp_path / "out", name="x")
    fewer = pa.schema([field for field in ARROW_SCHEMA if field.name != "content_sha256"])
    pq.write_table(
        pa.Table.from_pylist([], schema=fewer.with_metadata(ARROW_SCHEMA.metadata)), path
    )
    with pytest.raises(ReleaseError, match=r"columns are not those of schema 0\.4\.0"):
        build_release(processed, tmp_path / "out", name="x")


def test_cli_passes_the_timeout_to_the_downloader(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: dict[str, Any] = {}

    def fake_fetch(page: LicensePage, dest: Path, *, downloader: Downloader) -> dict[str, Any]:
        seen["timeout"] = downloader.timeout
        return {"evidence": page.evidence}

    monkeypatch.setattr(cli, "fetch_license_snapshot", fake_fetch)
    output = str(tmp_path / "x.html")
    assert cli.main(["license-snapshot", "wikipedia", output, "--timeout", "240"]) == 0
    assert seen["timeout"] == 240.0
    assert cli.main(["license-snapshot", "wikipedia", output]) == 0
    assert seen["timeout"] == 60.0
