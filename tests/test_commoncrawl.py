"""Common Crawl access: the polite client, the URL index scan and record fetching.

Everything runs against ``ccfake.FakeServer``; nothing touches the network.
"""

from __future__ import annotations

import gzip
import io
import json
import random
import re
import urllib.error
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from ccfake import (
    CRAWL,
    FakeServer,
    FakeTime,
    Row,
    index_path,
    index_server,
    index_table,
    make_client,
)
from test_warc import RECORD_ID, member, record_bytes
from the_turkish_commons import cli
from the_turkish_commons.commoncrawl import index as cc_index
from the_turkish_commons.commoncrawl.client import (
    CommonCrawlError,
    RangeMismatchError,
    check_path,
)
from the_turkish_commons.commoncrawl.index import (
    OUTPUT_SCHEMA,
    ScanError,
    check_crawl,
    index_files,
    measure_footers,
    part_name,
    path_list,
    scan_turkish,
    universe_masks,
)
from the_turkish_commons.commoncrawl.records import WarcLocation, describe, fetch_record

DATA = b"0123456789" * 100
PATH = "crawl-data/CC-MAIN-2099-01/segments/1/warc/file-00001.warc.gz"


class TestClient:
    def test_range(self) -> None:
        server = FakeServer({PATH: DATA})
        client = make_client(server)
        assert client.get_range(PATH, 10, 5) == DATA[10:15]
        seen = server.seen[0]
        assert (seen.method, seen.range, seen.user_agent) == ("GET", "bytes=10-14", "TTC/test")
        assert client.stats.requests == 1 and client.stats.bytes == 5

    def test_range_at_end_of_file(self) -> None:
        client = make_client(FakeServer({PATH: DATA}))
        assert client.get_range(PATH, 995, 100, size=len(DATA)) == DATA[995:]
        with pytest.raises(RangeMismatchError):
            client.get_range(PATH, 995, 100)  # without the size, a short range is an error

    def test_whole_file_instead_of_range_is_an_error(self) -> None:
        client = make_client(FakeServer({PATH: DATA}, ignore_range=True))
        with pytest.raises(RangeMismatchError, match="got HTTP 200"):
            client.get_range(PATH, 0, 10)

    def test_size_and_get(self) -> None:
        client = make_client(FakeServer({PATH: DATA}))
        assert client.size(PATH) == len(DATA)
        assert client.get(PATH) == DATA
        with pytest.raises(CommonCrawlError, match="larger than"):
            client.get(PATH, max_bytes=10)

    def test_not_found_is_not_retried(self) -> None:
        server = FakeServer({})
        with pytest.raises(CommonCrawlError, match="404"):
            make_client(server).get(PATH)
        assert len(server.seen) == 1

    def test_slow_down_is_retried_with_backoff(self) -> None:
        server = FakeServer({PATH: DATA}, failures=[503, 503])
        time = FakeTime()
        client = make_client(server, time, backoff=2.0)
        assert client.get_range(PATH, 0, 10) == DATA[:10]
        assert len(server.seen) == 3
        assert sum(time.sleeps) >= 2.0 + 4.0
        stats = client.stats
        assert (stats.requests, stats.retries, stats.slow_downs) == (3, 2, 2)

    def test_forbidden_is_retried(self) -> None:
        # The archive is public: a 403 is a passing refusal of the CDN.
        server = FakeServer({PATH: DATA}, failures=[403, 403])
        client = make_client(server)
        assert client.get_range(PATH, 0, 10) == DATA[:10]
        assert client.stats.slow_downs == 2

    def test_retry_after(self) -> None:
        server = FakeServer({PATH: DATA}, failures=[429], retry_after="30")
        time = FakeTime()
        make_client(server, time, backoff=1.0).get_range(PATH, 0, 10)
        assert max(time.sleeps) >= 30

    def test_slow_down_pauses_every_request(self) -> None:
        server = FakeServer({PATH: DATA}, failures=[503], retry_after="50")
        time = FakeTime()
        client = make_client(server, time)
        client.get_range(PATH, 0, 10)
        start = time.now
        client._pause(20)
        client.get_range(PATH, 0, 10)
        assert time.now - start >= 20

    def test_connection_errors_and_short_reads_are_retried(self) -> None:
        server = FakeServer(
            {PATH: DATA}, failures=[urllib.error.URLError("reset"), ConnectionError(), "short", 500]
        )
        assert make_client(server).get_range(PATH, 0, 10) == DATA[:10]
        assert len(server.seen) == 5

    def test_gives_up(self) -> None:
        server = FakeServer({PATH: DATA}, failures=[503] * 5)
        with pytest.raises(CommonCrawlError, match="giving up after 3 attempts"):
            make_client(server, retries=2).get_range(PATH, 0, 10)

    def test_rate(self) -> None:
        time = FakeTime()
        client = make_client(FakeServer({PATH: DATA}), time, max_rate=10.0)
        for _ in range(6):
            client.get_range(PATH, 0, 10)
        assert sum(time.sleeps) == pytest.approx(0.5)

    @pytest.mark.parametrize(
        "path",
        [
            "",
            "/crawl-data/x",
            "https://example.org/x",
            "crawl-data/../secret",
            "crawl-data//x",
            "crawl-data/x?y=1",
            "crawl-data/x y",
        ],
    )
    def test_bad_paths(self, path: str) -> None:
        with pytest.raises(ValueError, match="not a path"):
            check_path(path)

    def test_good_path(self) -> None:
        assert check_path(index_path(3)) == index_path(3)

    def test_remote_file_for_pyarrow(self) -> None:
        noise = [random.Random(i).randbytes(2_000).hex() for i in range(100)]
        table = pa.table({"a": list(range(100)), "b": noise})
        sink = io.BytesIO()
        pq.write_table(table, sink, row_group_size=10)
        server = FakeServer({PATH: sink.getvalue()})
        source = make_client(server).open(PATH)
        reader = pq.ParquetFile(source)
        assert reader.metadata.num_rows == 100
        assert reader.read(columns=["a"]).column("a").to_pylist() == list(range(100))
        assert source.bytes_read < len(sink.getvalue())  # column "b" was not read
        assert all(seen.range for seen in server.seen if seen.method == "GET")

    def test_remote_file_seek_and_read(self) -> None:
        source = make_client(FakeServer({PATH: DATA})).open(PATH)
        assert source.seek(-5, io.SEEK_END) == len(DATA) - 5
        assert source.read() == DATA[-5:]
        assert source.read(10) == b""
        source.seek(3)
        buffer = bytearray(4)
        assert source.readinto(buffer) == 4 and bytes(buffer) == DATA[3:7]
        with pytest.raises(ValueError):
            source.seek(-1)


ROWS_A = [
    Row("kitap.example.com.tr", "a", "tur"),
    Row("kitap.example.com.tr", "b", "tur,eng"),
    Row("kitap.example.com.tr", "c", "eng,tur"),
    Row("kitap.example.com.tr", "d", "tur", mime="application/pdf"),
    Row("blog.example.org", "e", "eng"),
    Row("blog.example.org", "f", None),
    Row("blog.example.org", "g", "tur", truncated="length"),
    Row("blog.example.org", "h", "turx"),
    Row("blog.example.org", "i", "tur", mime="application/xhtml+xml"),
]
ROWS_B = [
    Row("blog.example.org", "j", "tur"),
    Row("other.example.net", "k", "eng,fra,tur"),
    Row("other.example.net", "l", "tur", status=404),
]


def test_universe_masks() -> None:
    table = index_table(ROWS_A + ROWS_B)
    masks = universe_masks(table)
    assert masks["turkish_primary"].to_pylist() == [row.universe for row in ROWS_A + ROWS_B]
    secondary = [
        r.page
        for r, m in zip(ROWS_A + ROWS_B, masks["turkish_secondary"].to_pylist(), strict=True)
        if m
    ]
    assert secondary == ["c", "k"]
    other = masks["turkish_primary_not_html_ok"].to_pylist()
    assert [r.page for r, m in zip(ROWS_A + ROWS_B, other, strict=True) if m] == ["d", "l"]


def test_path_lists() -> None:
    server = index_server([ROWS_A, ROWS_B])
    client = make_client(server)
    assert index_files(client, CRAWL) == [index_path(0), index_path(1)]
    assert len(path_list(client, CRAWL, "cc-index-table")) == 3
    with pytest.raises(ScanError, match="no index files"):
        index_files(client, CRAWL, subset="robotstxt")
    with pytest.raises(ValueError, match="crawl ID"):
        check_crawl("CC-MAIN-2099")
    assert part_name(index_path(7)) == "part-00007"


def test_measure_footers() -> None:
    server = index_server([ROWS_A, ROWS_B])
    report = measure_footers(make_client(server), CRAWL)
    assert (report["files"], report["rows"]) == (2, len(ROWS_A) + len(ROWS_B))
    assert report["bytes"] == sum(len(server.files[index_path(n)]) for n in (0, 1))
    columns = report["columns"]
    assert next(iter(columns)) == "content_digest"  # sorted by size, largest first
    assert report["scan_bytes"] < report["bytes"]
    assert report["filter_bytes"] == sum(
        columns[name]["compressed"] for name in cc_index.FILTER_COLUMNS
    )


def read_part(directory: Path, number: int) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = pq.read_table(directory / f"part-{number:05d}.parquet").to_pylist()
    return rows


class TestScan:
    def test_scan(self, tmp_path: Path) -> None:
        server = index_server([ROWS_A, ROWS_B])
        result = scan_turkish(make_client(server), CRAWL, tmp_path / "scan", workers=2)
        assert (result.done, result.total) == (2, 2)
        out = tmp_path / "scan"
        first = read_part(out, 0)
        assert [row["url"] for row in first] == [r.url for r in ROWS_A if r.universe]
        assert [row["index_row"] for row in first] == [
            i for i, r in enumerate(ROWS_A) if r.universe
        ]
        assert first[0] == {
            "url_surtkey": "tr,com,example,kitap)/a",
            "url": "https://kitap.example.com.tr/a",
            "url_host_registered_domain": "kitap.example.com.tr",
            "content_languages": "tur",
            "content_truncated": None,
            "warc_filename": "crawl-data/x/segments/1/warc/a.warc.gz",
            "warc_record_offset": 0,
            "warc_record_length": 500,
            "index_row": 0,
        }
        assert pq.read_schema(out / "part-00000.parquet").equals(OUTPUT_SCHEMA)
        record = json.loads((out / "part-00000.json").read_text())
        assert record["counts"] == {
            "rows": 9,
            "html_ok": 8,
            "turkish_primary": 4,
            "turkish_secondary": 1,
            "turkish_primary_not_html_ok": 1,
            "turkish_primary_truncated": 1,
        }
        assert record["bytes_read"] < record["size"]  # content_digest was never read
        assert result.record is not None
        assert result.record["counts"]["turkish_primary"] == 5
        assert result.record["counts"]["turkish_secondary"] == 2
        domains = pq.read_table(out / "domains.parquet").to_pylist()
        assert domains == [
            {
                "url_host_registered_domain": "blog.example.org",
                "pages": 3,
                "warc_bytes": (500 + 6) + (500 + 8) + (500 + 0),
                "truncated": 1,
            },
            {
                "url_host_registered_domain": "kitap.example.com.tr",
                "pages": 2,
                "warc_bytes": 500 + 501,
                "truncated": 0,
            },
        ]
        # The crawldiagnostics subset was never touched.
        assert not server.ranges(index_path(0, subset="crawldiagnostics"))

    def test_resume(self, tmp_path: Path) -> None:
        server = index_server([ROWS_A, ROWS_B])
        out = tmp_path / "scan"
        first = scan_turkish(make_client(server), CRAWL, out, limit=1, workers=1)
        assert (first.done, first.record) == (1, None)
        (out / "part-00001.parquet.partial").write_bytes(b"left over")
        server.seen.clear()
        second = scan_turkish(make_client(server), CRAWL, out, workers=1)
        assert second.done == 2 and second.record is not None
        assert not server.ranges(index_path(0))
        assert server.ranges(index_path(1))
        assert not list(out.glob("*.partial"))

    def test_one_code_version_per_scan(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # The working tree may change while a scan runs; the version is taken when it starts.
        versions = iter(["abc", "def", "ghi", "jkl"])
        monkeypatch.setattr(cc_index, "get_pipeline_version", lambda: next(versions))
        result = scan_turkish(make_client(index_server([ROWS_A, ROWS_B])), CRAWL, tmp_path / "s")
        assert result.record is not None
        assert result.record["pipeline_version"] == "abc"
        assert result.record["part_versions"] == {"abc": 2}
        assert json.loads((tmp_path / "s" / "scan.json").read_text())["pipeline_version"] == "abc"

    def test_time_budget(self, tmp_path: Path) -> None:
        server = index_server([ROWS_A, ROWS_B])
        result = scan_turkish(make_client(server), CRAWL, tmp_path / "s", time_budget=-1.0)
        assert result.done == 0

    def test_refuses_another_scan(self, tmp_path: Path) -> None:
        out = tmp_path / "scan"
        scan_turkish(make_client(index_server([ROWS_A])), CRAWL, out, limit=1)
        with pytest.raises(ScanError, match="changed: index_files"):
            scan_turkish(make_client(index_server([ROWS_A, ROWS_B])), CRAWL, out)
        other = "CC-MAIN-2099-02"
        with pytest.raises(ScanError, match="crawl"):
            scan_turkish(make_client(index_server([ROWS_A], crawl=other)), other, out)

    def test_changed_part_is_detected(self, tmp_path: Path) -> None:
        out = tmp_path / "scan"
        server = index_server([ROWS_A, ROWS_B])
        scan_turkish(make_client(server), CRAWL, out, limit=1)
        (out / "part-00000.parquet").write_bytes(b"changed")
        with pytest.raises(ScanError, match="does not match its record"):
            scan_turkish(make_client(server), CRAWL, out)


def warc_server() -> tuple[FakeServer, WarcLocation]:
    data = member(record_bytes())
    padding = b"x" * 100
    server = FakeServer({PATH: padding + data + padding})
    return server, WarcLocation(PATH, len(padding), len(data))


class TestRecords:
    def test_fetch(self) -> None:
        server, location = warc_server()
        fetched = fetch_record(make_client(server), location)
        assert fetched.ok
        assert fetched.http().status == 200
        assert fetched.warc_record_field() == {
            "filename": PATH,
            "offset": 100,
            "length": location.length,
            "record_id": RECORD_ID,
        }
        assert re.fullmatch(r"<urn:uuid:[0-9a-f-]{36}>", fetched.warc_record_field()["record_id"])
        summary = describe(fetched)
        assert summary["digest_problems"] == [] and summary["http_status"] == 200
        assert "Örnek" not in json.dumps(summary, ensure_ascii=False)

    def test_digest_mismatch_is_reported(self) -> None:
        tampered = member(record_bytes().replace(b"sayfa.", b"sayfa!"))
        server = FakeServer({PATH: tampered})
        fetched = fetch_record(make_client(server), WarcLocation(PATH, 0, len(tampered)))
        assert fetched.problems == ("block_digest", "payload_digest")
        assert not fetched.ok

    def test_bad_location(self) -> None:
        with pytest.raises(ValueError):
            WarcLocation(PATH, -1, 10)
        with pytest.raises(ValueError):
            WarcLocation("../x", 0, 10)


class TestCli:
    def patch_client(self, monkeypatch: pytest.MonkeyPatch, server: FakeServer) -> None:
        monkeypatch.setattr(cli, "CommonCrawlClient", lambda: make_client(server))

    def test_cc_record(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        server, location = warc_server()
        self.patch_client(monkeypatch, server)
        code = cli.main(
            ["cc-record", location.filename, str(location.offset), str(location.length)]
        )
        assert code == 0
        printed = json.loads(capsys.readouterr().out)
        assert printed["location"]["record_id"] == RECORD_ID
        assert printed["transfer"]["requests"] == 1

    def test_cc_footers_and_index(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        self.patch_client(monkeypatch, index_server([ROWS_A, ROWS_B]))
        assert cli.main(["cc-footers", CRAWL, str(tmp_path / "f.json")]) == 0
        assert json.loads((tmp_path / "f.json").read_text())["files"] == 2
        assert cli.main(["cc-footers", CRAWL, str(tmp_path / "f.json")]) == 1  # no overwrite
        capsys.readouterr()
        assert cli.main(["cc-index", CRAWL, str(tmp_path / "scan"), "--workers", "1"]) == 0
        printed = json.loads(capsys.readouterr().out)
        assert printed["files_done"] == 2
        assert printed["summary"]["counts"]["turkish_primary"] == 5

    def test_errors(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        self.patch_client(monkeypatch, FakeServer({PATH: gzip.compress(b"x")}))
        assert cli.main(["cc-record", PATH, "0", "5"]) == 1
        assert "ttc: error" in capsys.readouterr().err
