"""The Tatoeba source: export reader, license exceptions and ``ttc run``."""

from __future__ import annotations

import bz2
import hashlib
import json
import os
import threading
import urllib.request
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, ClassVar
from urllib.parse import parse_qs, urlsplit

import pyarrow.parquet as pq
import pytest
from datatrove.data import Document

from synthetic import (
    LICENSE_PAGE_SHA256,
    read_jsonl_gz,
    snapshot_inputs,
    write_license_snapshot,
)
from the_turkish_commons.config import parse_config
from the_turkish_commons.download import Downloader, file_digest
from the_turkish_commons.dt.steps import REJECTION_KEY
from the_turkish_commons.runner import run_source
from the_turkish_commons.sources.registry import SourceInputs
from the_turkish_commons.sources.tatoeba import (
    EXCEPTIONS_HEADER,
    SOURCE,
    TatoebaReader,
    fetch_license_exceptions,
    load_license_exceptions,
    record_path,
)

EXPORT = "tur_sentences_detailed.tsv.bz2"
LICENSES = "licenses.tsv"
MODIFIED = 1_797_242_400  # 2026-12-14T10:00:00Z
# Invented sentences and user names.
LINES = [
    "101\ttur\tBu bir örnek cümledir.\tkullanici1\t2020-01-01 10:00:00\t2020-01-02 10:00:00",
    "102\ttur\tBu cümle kamu malıdır.\tkullanici2\t\\N\t2021-05-05 12:00:00",
    "103\ttur\tLisansı sorunlu bir cümle.\tkullanici3\t2019-03-03 09:00:00\t2019-03-03 09:00:00",
    "104\ttur\tSahibi olmayan bir cümle.\t\\N\t2018-02-02 08:00:00\t2018-02-02 08:00:00",
    "105\ttur\t   \tkullanici1\t2022-01-01 00:00:00\t2022-01-01 00:00:00",
    "106\teng\tThis line is in another language.\tuser\t2022-01-01 00:00:00\t2022-01-01 00:00:00",
]


def write_export(path: Path, lines: list[str]) -> None:
    path.write_bytes(bz2.compress(("\n".join(lines) + "\n").encode("utf-8")))
    os.utime(path, (MODIFIED, MODIFIED))


def write_licenses(
    path: Path, rows: tuple[tuple[int, str], ...] = ((102, "CC0 1.0"), (103, "PROBLEM"))
) -> None:
    lines = [EXCEPTIONS_HEADER] + [f"{sentence_id}\t{name}" for sentence_id, name in rows]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    record = {
        "lang": "tur",
        "queried_at": "2026-12-14T09:00:00Z",
        "sha256": file_digest(path, "sha256"),
    }
    record_path(path).write_text(json.dumps(record), encoding="utf-8")


def read_documents(raw: Path) -> dict[str, Document]:
    paths_file = raw.parent / "inputs.txt"
    paths_file.write_text(f"{EXPORT}\n", encoding="utf-8")
    reader = SOURCE.build_reader(
        SourceInputs(raw, (EXPORT,), paths_file, "2026-12-12"), {"licenses": LICENSES}
    )
    assert isinstance(reader, TatoebaReader)
    return {doc.metadata["source_doc_id"]: doc for doc in reader.run()}


@pytest.fixture
def raw_dir(tmp_path: Path) -> Path:
    raw = tmp_path / "raw"
    raw.mkdir()
    write_export(raw / EXPORT, LINES)
    write_licenses(raw / LICENSES)
    return raw


def test_reader(raw_dir: Path) -> None:
    documents = read_documents(raw_dir)
    assert set(documents) == {"101", "102", "103", "104", "105"}
    first = documents["101"]
    assert first.text == "Bu bir örnek cümledir."
    assert REJECTION_KEY not in first.metadata
    assert {key: first.metadata[key] for key in ("url", "license", "attribution", "snapshot")} == {
        "url": "https://tatoeba.org/sentences/show/101",
        "license": "LicenseRef-CC-BY-2.0-FR",
        "attribution": "Tatoeba user kullanici1",
        "snapshot": "2026-12-12",
    }
    assert (first.metadata["fetch_date"], first.metadata["date_added"]) == (
        "2026-12-14",
        "2020-01-01 10:00:00",
    )
    assert documents["102"].metadata["license"] == "CC0-1.0"
    assert documents["102"].metadata["date_added"] is None
    assert documents["104"].metadata["attribution"] == "Tatoeba contributors"
    assert documents["103"].metadata[REJECTION_KEY]["reason"] == "license_issue"
    assert documents["103"].text == ""
    assert documents["105"].metadata[REJECTION_KEY]["reason"] == "empty_text"


def test_reader_rejects_malformed_lines(raw_dir: Path) -> None:
    write_export(raw_dir / EXPORT, ["101\ttur\tEksik alanlar"])
    with pytest.raises(ValueError, match=":1: not a sentences_detailed line"):
        read_documents(raw_dir)


def test_license_file_is_checked(raw_dir: Path) -> None:
    assert load_license_exceptions(raw_dir / LICENSES) == {"102": "CC0 1.0", "103": "PROBLEM"}
    (raw_dir / LICENSES).write_text(f"{EXCEPTIONS_HEADER}\n102\tCC0 1.0\n", encoding="utf-8")
    with pytest.raises(ValueError, match="does not match its record"):
        load_license_exceptions(raw_dir / LICENSES)
    write_licenses(raw_dir / LICENSES, ((7, "CC BY 2.0 FR"),))
    with pytest.raises(ValueError, match="unreadable line"):
        load_license_exceptions(raw_dir / LICENSES)


def test_build_reader_checks_the_export_name(raw_dir: Path) -> None:
    with pytest.raises(ValueError, match="export"):
        SOURCE.build_reader(
            SourceInputs(raw_dir, ("sentences.csv",), raw_dir / "inputs.txt"),
            {"licenses": LICENSES},
        )


def test_run(tmp_path: Path) -> None:
    inputs = tmp_path / "in"
    inputs.mkdir()
    write_export(inputs / EXPORT, LINES)
    write_licenses(inputs / LICENSES)
    write_license_snapshot(inputs, SOURCE.license_page)
    data = {
        "source": "tatoeba",
        "snapshot": "2026-12-12",
        "run_id": "test-run",
        "version": "v0.0",
        "data_dir": str(tmp_path / "data"),
        "inputs": [
            *({"path": str(inputs / name)} for name in (EXPORT, LICENSES, f"{LICENSES}.json")),
            *snapshot_inputs(inputs),
        ],
        "source_options": {"licenses": LICENSES},
        "license_snapshot": "license.html",
    }
    result = run_source(parse_config(data, tmp_path))
    # One source with two licenses is written under both subsets (decision F2-14).
    folders = {
        path.relative_to(result.processed_dir).parent.as_posix(): {
            row["source_doc_id"] for row in pq.read_table(path).to_pylist()
        }
        for path in result.processed_dir.rglob("*.parquet")
    }
    assert folders == {"cc_by/tatoeba": {"101", "104"}, "cc0/tatoeba": {"102"}}
    rows = [
        row
        for path in result.processed_dir.rglob("*.parquet")
        for row in pq.read_table(path).to_pylist()
    ]
    assert {row["license_snapshot_sha256"] for row in rows} == {LICENSE_PAGE_SHA256}
    assert {row["license"]: row["license_url"] for row in rows} == {
        "LicenseRef-CC-BY-2.0-FR": "https://creativecommons.org/licenses/by/2.0/fr/legalcode",
        "CC0-1.0": "https://creativecommons.org/publicdomain/zero/1.0/legalcode",
    }
    texts = {line.split("\t")[0]: line.split("\t")[2] for line in LINES}
    for row in rows:
        text = texts[row["source_doc_id"]]
        assert row["content_sha256"] == hashlib.sha256(text.encode()).hexdigest()
    rejections = read_jsonl_gz(sorted((result.interim_dir / "rejections").rglob("*.jsonl.gz")))
    assert sorted(r["reason"] for r in rejections) == ["empty_text", "license_issue"]


class _Api(BaseHTTPRequestHandler):
    pages: ClassVar[dict[tuple[str, str], dict[str, Any]]] = {}

    def log_message(self, format: str, *args: Any) -> None:
        pass

    def do_GET(self) -> None:
        if self.path == "/robots.txt":
            body, status = b"", 404
        else:
            query = parse_qs(urlsplit(self.path).query)
            key = (query["license"][0], query.get("after", [""])[0])
            body, status = json.dumps(self.pages[key]).encode(), 200
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture
def api() -> Iterator[str]:
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Api)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}/v1/sentences"

    def sentence(sentence_id: int, license_name: str) -> dict[str, Any]:
        return {"id": sentence_id, "lang": "tur", "license": license_name}

    _Api.pages = {
        ("PROBLEM", ""): {
            "data": [sentence(9, "PROBLEM")],
            "paging": {"total": 2, "has_next": True, "next": f"{base}?license=PROBLEM&after=9"},
        },
        ("PROBLEM", "9"): {
            "data": [sentence(3, "PROBLEM")],
            "paging": {"total": 2, "has_next": False},
        },
        ("CC0 1.0", ""): {
            "data": [sentence(5, "CC0 1.0")],
            "paging": {"total": 1, "has_next": False},
        },
    }
    try:
        yield base
    finally:
        httpd.shutdown()
        httpd.server_close()


def local_downloader() -> Downloader:
    return Downloader(
        user_agent="TTC/test (+https://example.org/ttc)",
        opener=urllib.request.build_opener(urllib.request.ProxyHandler({})),
        sleep=lambda seconds: None,
        min_interval=0.0,
    )


def test_fetch_license_exceptions(tmp_path: Path, api: str) -> None:
    dest = tmp_path / LICENSES
    record = fetch_license_exceptions(dest, downloader=local_downloader(), api=api)
    assert (
        dest.read_text(encoding="utf-8")
        == f"{EXCEPTIONS_HEADER}\n3\tPROBLEM\n5\tCC0 1.0\n9\tPROBLEM\n"
    )
    assert record["totals"] == {"PROBLEM": 2, "CC0 1.0": 1}
    assert load_license_exceptions(dest) == {"3": "PROBLEM", "5": "CC0 1.0", "9": "PROBLEM"}
    assert sorted(path.name for path in tmp_path.iterdir()) == [LICENSES, f"{LICENSES}.json"]
    with pytest.raises(FileExistsError):
        fetch_license_exceptions(dest, downloader=local_downloader(), api=api)


def test_fetch_license_exceptions_checks_totals(tmp_path: Path, api: str) -> None:
    _Api.pages[("CC0 1.0", "")]["paging"]["total"] = 4
    with pytest.raises(ValueError, match="reported 4"):
        fetch_license_exceptions(tmp_path / LICENSES, downloader=local_downloader(), api=api)
