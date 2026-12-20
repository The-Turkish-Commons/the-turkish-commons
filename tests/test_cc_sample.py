"""Drawing the pilot's sample from a scan and measuring it, against the fake server."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pyarrow.parquet as pq
import pytest

from ccfake import CRAWL, FakeServer, Row, make_client
from ccfake import index_server as make_index_server
from test_warc import http_block, member, record_bytes
from the_turkish_commons import cli
from the_turkish_commons.commoncrawl import measure as cc_measure
from the_turkish_commons.commoncrawl.index import ScanError, scan_turkish
from the_turkish_commons.commoncrawl.measure import (
    MEASURE_SCHEMA,
    measure_sample,
    read_measurements,
    retry_errors,
)
from the_turkish_commons.commoncrawl.sample import (
    SAMPLE_SCHEMA,
    draw_sample,
    sample_key,
    sample_seed,
)

WARC = "crawl-data/CC-MAIN-2099-01/segments/1/warc/CC-MAIN-1-00000.warc.gz"

LICENSED = (
    '<html lang="tr"><head><title>A</title></head><body><main><p>Metin.</p></main>'
    '<footer>Bu sitedeki içerik <a rel="license" href="https://creativecommons.org/licenses/'
    'by-sa/4.0/">CC BY-SA 4.0</a> ile lisanslıdır.</footer></body></html>'
)
PLAIN = "<html><body><p>Yalnızca metin. Bütün hakları saklıdır.</p></body></html>"
NEWS = (
    '<html><head><meta name="robots" content="noai"></head><body><article>'
    "<p>ANKARA (AA) - Haber metni.</p></article></body></html>"
)

PAGES = [
    (Row("site.example.org", "blog/a", "tur"), LICENSED),
    (Row("site.example.org", "blog/b", "tur"), PLAIN),
    (Row("haber.example.com.tr", "haber/1", "tur,eng"), NEWS),
    (Row("other.example.net", "x", "tur"), PLAIN),
    (Row("other.example.net", "y", "eng"), PLAIN),  # not in the universe
]


def warc_file(tampered: int | None = None) -> tuple[bytes, list[tuple[int, int]]]:
    data = b""
    places = []
    for number, (_, html) in enumerate(PAGES):
        raw = record_bytes(http_block(html.encode()))
        if number == tampered:
            raw = raw.replace(b"Metin", b"Mutin")
        record = member(raw)
        places.append((len(data), len(record)))
        data += record
    return data, places


def fixture(tmp_path: Path, tampered: int | None = None) -> tuple[FakeServer, Path]:
    data, places = warc_file(tampered)
    server = make_index_server([[row for row, _ in PAGES]], warc=WARC, locations=[places])
    server.files[WARC] = data
    scan = tmp_path / "scan"
    result = scan_turkish(make_client(server), CRAWL, scan)
    assert result.record is not None and result.record["counts"]["turkish_primary"] == 4
    return server, scan


class TestSample:
    def test_draw(self, tmp_path: Path) -> None:
        _, scan = fixture(tmp_path)
        record = draw_sample(scan, tmp_path / "sample", 3)
        assert record["seed"] == hashlib.sha256(CRAWL.encode()).hexdigest() == sample_seed(CRAWL)
        assert (record["size"], record["universe"]) == (3, 4)
        table = pq.read_table(tmp_path / "sample" / "sample.parquet")
        assert table.schema.equals(SAMPLE_SCHEMA)
        rows = table.to_pylist()
        assert [row["sample_rank"] for row in rows] == [1, 2, 3]
        keys = [row["sample_key"] for row in rows]
        assert keys == sorted(keys)
        assert all(
            row["sample_key"]
            == sample_key(record["seed"], row["warc_filename"], row["warc_record_offset"])
            for row in rows
        )
        everything = {sample_key(record["seed"], WARC, offset) for offset, _ in warc_file()[1][:4]}
        assert set(keys) == set(sorted(everything)[:3])

    def test_same_sample_every_time(self, tmp_path: Path) -> None:
        _, scan = fixture(tmp_path)
        draw_sample(scan, tmp_path / "one", 2)
        draw_sample(scan, tmp_path / "two", 2)
        one = pq.read_table(tmp_path / "one" / "sample.parquet")
        assert one.equals(pq.read_table(tmp_path / "two" / "sample.parquet"))
        with pytest.raises(FileExistsError):
            draw_sample(scan, tmp_path / "one", 2)

    def test_whole_universe(self, tmp_path: Path) -> None:
        _, scan = fixture(tmp_path)
        assert draw_sample(scan, tmp_path / "s", 100)["size"] == 4

    def test_needs_a_finished_scan(self, tmp_path: Path) -> None:
        with pytest.raises(ScanError, match="not a finished scan"):
            draw_sample(tmp_path, tmp_path / "s", 2)


class TestMeasure:
    def test_measure(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(cc_measure, "CHUNK_SIZE", 2)
        server, scan = fixture(tmp_path)
        draw_sample(scan, tmp_path / "sample", 4)
        out = tmp_path / "measure"
        first = measure_sample(make_client(server), tmp_path / "sample", out, limit=1)
        assert (first["chunks_done"], first["chunks"]) == (1, 2)
        second = measure_sample(make_client(server), tmp_path / "sample", out)
        assert second["chunks_done"] == 2
        assert pq.read_schema(out / "measure-00000.parquet").equals(MEASURE_SCHEMA)
        rows = {row["url"]: row for row in read_measurements(out)}
        assert len(rows) == 4
        licensed = rows["https://site.example.org/blog/a"]
        assert licensed["error"] is None and licensed["digest_problems"] == []
        assert licensed["record_id"].startswith("<urn:uuid:")
        assert licensed["http_status"] == 200
        assert licensed["licenses"] == ["CC-BY-SA-4.0"]
        assert licensed["link_licenses"] == ["CC-BY-SA-4.0"]
        assert licensed["positions"] == ["footer"]
        assert {(m["kind"], m["position"]) for m in licensed["marks"]} == {
            ("rel_license", "footer"),
            ("sentence", "footer"),
        }
        assert licensed["html_lang"] == "tr" and licensed["has_title"]
        assert licensed["broad_terms"] == ["lisans", "cc_by"]
        news = rows["https://haber.example.com.tr/haber/1"]
        assert news["opt_outs"] == ["meta_noai"]
        assert news["news_signals"] == ["url_section", "agency_credit"]
        assert news["agency_credit"] == "(AA)"
        plain = rows["https://site.example.org/blog/b"]
        assert plain["licenses"] == [] and plain["marks"] == []
        # No page text is kept.
        stored = json.dumps(list(rows.values()), ensure_ascii=False, default=str)
        assert "Yalnızca metin" not in stored and "Haber metni" not in stored

    def test_digest_mismatch_and_refusal(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        server, scan = fixture(tmp_path, tampered=0)
        draw_sample(scan, tmp_path / "sample", 4)
        out = tmp_path / "measure"
        measure_sample(make_client(server), tmp_path / "sample", out)
        rows = {row["url"]: row for row in read_measurements(out)}
        assert rows["https://site.example.org/blog/a"]["digest_problems"] == [
            "block_digest",
            "payload_digest",
        ]
        monkeypatch.setattr(cc_measure, "CHUNK_SIZE", 2)
        with pytest.raises(ValueError, match="changed: chunk_size"):
            measure_sample(make_client(server), tmp_path / "sample", out)

    def test_fetch_errors_are_recorded_and_retried(self, tmp_path: Path) -> None:
        server, scan = fixture(tmp_path)
        draw_sample(scan, tmp_path / "sample", 4)
        data = server.files.pop(WARC)
        out = tmp_path / "measure"
        measure_sample(make_client(server), tmp_path / "sample", out)
        rows = list(read_measurements(out))
        assert len(rows) == 4 and all("404" in row["error"] for row in rows)
        server.files[WARC] = data
        result = retry_errors(make_client(server), tmp_path / "sample", out)
        assert (result["retried"], result["fixed"]) == (4, 4)
        again = list(read_measurements(out))
        assert [row["sample_rank"] for row in again] == [1, 2, 3, 4]
        assert not any(row["error"] for row in again)
        record = json.loads((out / "measure-00000.json").read_text())
        assert (record["errors"], record["retried"]) == (0, 4)
        assert (
            record["sha256"]
            == hashlib.sha256((out / "measure-00000.parquet").read_bytes()).hexdigest()
        )
        assert retry_errors(make_client(server), tmp_path / "sample", out)["retried"] == 0

    def test_cli(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        server, scan = fixture(tmp_path)
        monkeypatch.setattr(cli, "CommonCrawlClient", lambda: make_client(server))
        assert cli.main(["cc-sample", str(scan), str(tmp_path / "s"), "--size", "3"]) == 0
        assert json.loads(capsys.readouterr().out)["size"] == 3
        assert cli.main(["cc-measure", str(tmp_path / "s"), str(tmp_path / "m")]) == 0
        printed = json.loads(capsys.readouterr().out)
        assert printed["chunks_done"] == printed["chunks"] == 1
        assert cli.main(["cc-sample", str(scan), str(tmp_path / "s")]) == 1
