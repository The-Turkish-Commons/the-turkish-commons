"""The Wikipedia source: CirrusSearch reader, Wikidata humans list and ``ttc run``."""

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
from the_turkish_commons.config import ConfigError, parse_config
from the_turkish_commons.core.wikipedia import WIKIDATA_HUMANS_HEADER, WIKIDATA_HUMANS_QUERY
from the_turkish_commons.download import Downloader, file_digest
from the_turkish_commons.dt.steps import REJECTION_KEY
from the_turkish_commons.runner import run_source
from the_turkish_commons.sources import wikipedia
from the_turkish_commons.sources.registry import SourceInputs
from the_turkish_commons.sources.wikipedia import (
    SOURCE,
    CirrusWikipediaReader,
    article_url,
    dump_snapshot,
    fetch_wikidata_humans,
    load_wikidata_humans,
    record_path,
)

DUMP = "trwiki_content-20261213-00000.json.bz2"
HUMANS = "humans.tsv"
MODIFIED = 1_797_242_400  # 2026-12-14T10:00:00Z
# Invented pages and people; QIDs are synthetic.
HUMANS_TSV = (
    f"{WIKIDATA_HUMANS_HEADER}\n"
    "<http://www.wikidata.org/entity/Q901>\t1980-01-01T00:00:00Z\n"
    "<http://www.wikidata.org/entity/Q902>\t1950-05-05T00:00:00Z\n"
    "<http://www.wikidata.org/entity/Q903>\t1850-01-01T00:00:00Z\n"
    "<http://www.wikidata.org/entity/Q904>\t1940-01-01T00:00:00Z\n"
)


def page(
    page_id: int,
    title: str,
    text: str,
    source_text: str,
    *,
    categories: tuple[str, ...] = (),
    item: str | None = None,
    page_type: str = "primary",
    namespace: int = 0,
) -> dict[str, Any]:
    return {
        "page_id": page_id,
        "title": title,
        "namespace": namespace,
        "content_model": "wikitext",
        "page_type": page_type,
        "version": 1000 + page_id,
        "category": list(categories),
        "wikibase_item": item,
        "text": text,
        "source_text": source_text,
    }


PAGES = [
    page(
        1,
        "Örnek Vadi",
        "Örnek Vadi bir vadidir. Vadide küçük bir dere akar. Kaynak kitap 1999.",
        "'''Örnek Vadi''' bir vadidir.\n\n== Coğrafya ==\nVadide küçük bir dere akar.\n\n"
        "== Kaynakça ==\n<references/>\n",
    ),
    page(2, "Eski Vadi", "", "#YÖNLENDİR [[Örnek Vadi]]", page_type="redirect"),
    page(3, "Kullanıcı:Deneme", "Deneme sayfası.", "Deneme sayfası.", namespace=2),
    page(
        4,
        "Ayşe Örnekoğlu",
        "Ayşe Örnekoğlu bir yazardır.",
        "'''Ayşe Örnekoğlu''' bir yazardır.",
        categories=("Yaşayan insanlar",),
        item="Q901",
    ),
    page(
        5,
        "Mehmet Örnekçi",
        "Mehmet Örnekçi bir ressamdır.",
        "Mehmet Örnekçi bir ressamdır.",
        item="Q902",
    ),
    page(
        6,
        "Eski Örnek Paşa",
        "Eski Örnek Paşa bir devlet adamıydı.",
        "'''Eski Örnek Paşa''' bir devlet adamıydı.",
        item="Q903",
    ),
    page(
        7,
        "Ali Örnekgil",
        "Ali Örnekgil bir müzisyendi.",
        "'''Ali Örnekgil''' bir müzisyendi.",
        categories=("1999'da ölenler",),
        item="Q904",
    ),
    page(
        8,
        "Örnek (anlam ayrımı)",
        "Örnek şunlara karşılık gelebilir.",
        "'''Örnek''' şunlara karşılık gelebilir.",
        categories=("Anlam ayrımı sayfaları",),
    ),
    page(9, "Şablon Sayfası", "Şablonun ürettiği metin.", "{{Bilgi kutusu}}\n"),
]
KEPT = {"Örnek Vadi", "Eski Örnek Paşa", "Ali Örnekgil"}
REJECTED = {
    "Ayşe Örnekoğlu": ("living_person", "category"),
    "Mehmet Örnekçi": ("living_person", "wikidata_born_1900_or_later"),
    "Örnek (anlam ayrımı)": ("disambiguation", "category"),
    "Şablon Sayfası": ("empty_text", None),
}


def write_dump(path: Path, pages: list[dict[str, Any]]) -> None:
    lines = []
    for record in pages:
        lines.append(json.dumps({"index": {"_id": record["page_id"]}}))
        lines.append(json.dumps(record, ensure_ascii=False))
    path.write_bytes(bz2.compress(("\n".join(lines) + "\n").encode("utf-8")))
    os.utime(path, (MODIFIED, MODIFIED))


def write_humans(path: Path, *, query: str = WIKIDATA_HUMANS_QUERY) -> None:
    path.write_text(HUMANS_TSV, encoding="utf-8")
    record = {
        "query": query,
        "queried_at": "2026-12-14T09:00:00Z",
        "sha256": file_digest(path, "sha256"),
    }
    record_path(path).write_text(json.dumps(record), encoding="utf-8")


@pytest.fixture
def raw_dir(tmp_path: Path) -> Path:
    raw = tmp_path / "raw"
    raw.mkdir()
    write_dump(raw / DUMP, PAGES)
    write_humans(raw / HUMANS)
    return raw


def build_reader(raw: Path) -> CirrusWikipediaReader:
    paths_file = raw.parent / "inputs.txt"
    paths_file.write_text(f"{DUMP}\n", encoding="utf-8")
    reader = SOURCE.build_reader(
        SourceInputs(raw, (DUMP,), paths_file), {"wikidata_humans": HUMANS}
    )
    assert isinstance(reader, CirrusWikipediaReader)
    return reader


def read_documents(raw: Path) -> dict[str, Document]:
    return {doc.metadata["title"]: doc for doc in build_reader(raw).run()}


def test_reader(raw_dir: Path) -> None:
    documents = read_documents(raw_dir)
    assert set(documents) == KEPT | set(REJECTED)
    article = documents["Örnek Vadi"]
    assert article.text == "Örnek Vadi bir vadidir.\n\n## Coğrafya\n\nVadide küçük bir dere akar."
    assert REJECTION_KEY not in article.metadata
    metadata = article.metadata
    assert metadata["url"] == "https://tr.wikipedia.org/wiki/%C3%96rnek_Vadi"
    assert metadata["attribution"] == f"Wikipedia contributors, {metadata['url']}"
    assert metadata["snapshot"] == "trwiki_content-20261213"
    assert metadata["fetch_date"] == "2026-12-14"
    assert (metadata["source_id"], metadata["source_doc_id"]) == ("wikipedia_tr", "1")
    assert (metadata["license"], metadata["rights_basis"]) == ("CC-BY-SA-4.0", "open_license")
    assert metadata["dropped_sections"] == ["Kaynakça"]
    assert metadata["extraction"]["cut_chars"] == len("Kaynak kitap 1999.")
    for title, (reason, detail) in REJECTED.items():
        assert documents[title].metadata[REJECTION_KEY] == {
            "step": "reader",
            "reason": reason,
            "detail": detail,
        }
    assert documents["Ayşe Örnekoğlu"].text == ""


def test_reader_stats(raw_dir: Path) -> None:
    reader = build_reader(raw_dir)
    list(reader.run())
    assert reader.stats["skipped_redirect"].total == 1
    assert reader.stats["skipped_not_article"].total == 1
    assert reader.stats["living_person_category"].total == 1
    assert reader.stats["dropped_section:kaynakça"].total == 1


def test_extraction_error_is_a_rejection(raw_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(text: str, source_text: str, options: Any = None) -> Any:
        raise RecursionError("too deep")

    monkeypatch.setattr(wikipedia, "extract_article", fail)
    documents = read_documents(raw_dir)
    assert documents["Örnek Vadi"].metadata[REJECTION_KEY]["reason"] == "extraction_error"
    assert documents["Örnek Vadi"].metadata[REJECTION_KEY]["detail"] == "RecursionError"


def test_humans_record_is_checked(tmp_path: Path) -> None:
    tsv = tmp_path / HUMANS
    write_humans(tsv)
    assert load_wikidata_humans(tsv)["Q903"] == (1850,)
    tsv.write_text(HUMANS_TSV + "<http://www.wikidata.org/entity/Q905>\t\n", encoding="utf-8")
    with pytest.raises(ValueError, match="SHA-256"):
        load_wikidata_humans(tsv)
    write_humans(tsv, query="SELECT ?item WHERE {}")
    with pytest.raises(ValueError, match="another query"):
        load_wikidata_humans(tsv)
    record_path(tsv).unlink()
    with pytest.raises(ValueError, match="record"):
        load_wikidata_humans(tsv)


def test_dump_names_and_urls() -> None:
    assert dump_snapshot("trwiki_content-20261213-00002.json.bz2") == "trwiki_content-20261213"
    for name in ("enwiki_content-20261213-00000.json.bz2", "dump.json.bz2", HUMANS):
        with pytest.raises(ValueError, match="dump file"):
            dump_snapshot(name)
    assert (
        article_url("C++ (dil) ve #1?") == "https://tr.wikipedia.org/wiki/C%2B%2B_(dil)_ve_%231%3F"
    )


def config_data(tmp_path: Path, **source_options: Any) -> dict[str, Any]:
    return {
        "source": "wikipedia",
        "snapshot": "20261213",
        "run_id": "test-run",
        "version": "v0.0",
        "data_dir": str(tmp_path / "data"),
        "inputs": [
            {"path": str(tmp_path / "in" / DUMP)},
            {"path": str(tmp_path / "in" / HUMANS)},
            {"path": str(tmp_path / "in" / f"{HUMANS}.json")},
            *snapshot_inputs(tmp_path / "in"),
        ],
        "source_options": source_options or {"wikidata_humans": HUMANS},
        "license_snapshot": "license.html",
    }


def test_run(tmp_path: Path) -> None:
    inputs = tmp_path / "in"
    inputs.mkdir()
    write_dump(inputs / DUMP, PAGES)
    write_humans(inputs / HUMANS)
    write_license_snapshot(inputs, wikipedia.SOURCE.license_page)
    config = parse_config(config_data(tmp_path), tmp_path)
    result = run_source(config)

    titles = {
        row["title"]: row
        for path in sorted(result.processed_dir.rglob("*.parquet"))
        for row in pq.read_table(path).to_pylist()
    }
    assert set(titles) == KEPT
    assert titles["Örnek Vadi"]["text"].startswith("Örnek Vadi bir vadidir.")
    vadi = titles["Örnek Vadi"]
    assert vadi["content_sha256"] == hashlib.sha256(PAGES[0]["source_text"].encode()).hexdigest()
    assert vadi["license_url"] == "https://creativecommons.org/licenses/by-sa/4.0/legalcode"
    assert {row["license_snapshot_sha256"] for row in titles.values()} == {LICENSE_PAGE_SHA256}
    rejections = read_jsonl_gz(sorted((result.interim_dir / "rejections").rglob("*.jsonl.gz")))
    assert sorted((r["reason"], r["detail"]) for r in rejections) == sorted(REJECTED.values())
    run = json.loads((result.interim_dir / "run.json").read_text(encoding="utf-8"))
    assert run["source"] == "wikipedia"
    paths = (result.interim_dir / "inputs.txt").read_text(encoding="utf-8")
    assert paths == f"{DUMP}\n"


def test_side_inputs_must_be_inputs(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="side inputs"):
        parse_config(config_data(tmp_path, wikidata_humans="other.tsv"), tmp_path)
    data = config_data(tmp_path)
    data["inputs"] = data["inputs"][1:]
    with pytest.raises(ConfigError, match="no document inputs"):
        parse_config(data, tmp_path)
    with pytest.raises(ConfigError, match="file name"):
        parse_config(config_data(tmp_path, wikidata_humans="dir/humans.tsv"), tmp_path)


class _QLever(BaseHTTPRequestHandler):
    body: ClassVar[bytes] = HUMANS_TSV.encode()
    queries: ClassVar[list[dict[str, list[str]]]] = []

    def log_message(self, format: str, *args: Any) -> None:
        pass

    def do_GET(self) -> None:
        if self.path == "/robots.txt":
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        type(self).queries.append(parse_qs(urlsplit(self.path).query))
        self.send_response(200)
        self.send_header("Content-Length", str(len(self.body)))
        self.end_headers()
        self.wfile.write(self.body)


@pytest.fixture
def qlever() -> Iterator[str]:
    _QLever.queries = []
    _QLever.body = HUMANS_TSV.encode()
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _QLever)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{httpd.server_address[1]}/api/wikidata"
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


def test_fetch_wikidata_humans(tmp_path: Path, qlever: str) -> None:
    dest = tmp_path / "wikidata" / HUMANS
    dest.parent.mkdir()
    dest.with_name(dest.name + ".part").write_text("stale partial result", encoding="utf-8")
    record = fetch_wikidata_humans(dest, downloader=local_downloader(), endpoint=qlever)
    assert dest.read_text(encoding="utf-8") == HUMANS_TSV
    assert record["sha256"] == file_digest(dest, "sha256")
    assert (record["humans"], record["endpoint"]) == (4, qlever)
    assert json.loads(record_path(dest).read_text(encoding="utf-8")) == record
    assert load_wikidata_humans(dest)["Q904"] == (1940,)
    assert _QLever.queries == [{"query": [WIKIDATA_HUMANS_QUERY], "action": ["tsv_export"]}]
    with pytest.raises(FileExistsError):
        fetch_wikidata_humans(dest, downloader=local_downloader(), endpoint=qlever)


def test_fetch_wikidata_humans_rejects_errors(tmp_path: Path, qlever: str) -> None:
    _QLever.body = b'{"status": "ERROR", "exception": "budget used up"}'
    dest = tmp_path / HUMANS
    with pytest.raises(ValueError, match="unexpected response"):
        fetch_wikidata_humans(dest, downloader=local_downloader(), endpoint=qlever)
    assert not dest.exists() and not record_path(dest).exists()
