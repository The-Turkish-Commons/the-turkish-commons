"""The ``commoncrawl`` source: input lists, record fetching, the reader's gates and the text.

Everything runs against ``ccfake.FakeServer`` and synthetic pages; nothing touches the network.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import gzip
import hashlib
import json
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from trafilatura.meta import reset_caches

from ccfake import CRAWL, FakeServer, Row, index_server, make_client
from test_warc import member, record_bytes
from the_turkish_commons import cli
from the_turkish_commons.commoncrawl import inputs as cc_inputs
from the_turkish_commons.commoncrawl.extract import extract_text, plain_text
from the_turkish_commons.commoncrawl.inputs import (
    FETCHED_FILE,
    INPUTS_FILE,
    RECORDS_FILE,
    fetch_records,
    scope_prefixes,
    surt_host,
    write_inputs,
)
from the_turkish_commons.core.domains import parse_reviews
from the_turkish_commons.core.warc import sha1_base32
from the_turkish_commons.core.webpage import scan_page
from the_turkish_commons.dt.steps import REJECTION_KEY
from the_turkish_commons.sources.commoncrawl import SOURCE, CommonCrawlReader, page_gates
from the_turkish_commons.sources.registry import SourceInputs

SHA = "b" * 64
WARC = "crawl-data/CC-MAIN-2099-01/segments/1/warc/CC-MAIN-1-00001.warc.gz"
LICENSE_LINK = '<a rel="license" href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a>'
PROSE = (
    "Bu sayfa açık veri kataloğunda yer alan bir veri setini ayrıntılı olarak anlatıyor. "
    "Veri seti her ay güncellenir ve kentteki durakların konumlarını içerir. "
)


def review(**changes: Any) -> dict[str, Any]:
    record: dict[str, Any] = {
        "domain": "ornek.org",
        "decision": "accept",
        "recommendation": "accept",
        "hosts": ["veri.ornek.org"],
        "license": "CC-BY-4.0",
        "owner": "Örnek Belediyesi",
        "attribution": "Örnek Belediyesi Açık Veri, CC BY 4.0",
        "crawl": CRAWL,
        "reviewed": dt.date(2099, 1, 1),
        "approved": dt.date(2099, 1, 2),
        "license_evidence": [
            {
                "url": "https://veri.ornek.org/lisans",
                "warc_filename": WARC,
                "warc_record_offset": 0,
                "warc_record_length": 100,
                "payload_sha256": SHA,
                "position": "main",
            }
        ],
        "robots": [
            {
                "host": "veri.ornek.org",
                "status": 200,
                "warc_filename": WARC,
                "warc_record_offset": 200,
                "warc_record_length": 50,
                "payload_sha256": SHA,
                "ai_blocked": [],
                "content_signals": [],
            }
        ],
    }
    record.update(changes)
    return record


REVIEWS_TOML = f"""
[[domains]]
domain = "ornek.org"
decision = "accept"
recommendation = "accept"
hosts = ["veri.ornek.org"]
license = "CC-BY-4.0"
owner = "Örnek Belediyesi"
attribution = "Örnek Belediyesi Açık Veri, CC BY 4.0"
crawl = "{CRAWL}"
reviewed = 2099-01-01
approved = 2099-01-02

[[domains.license_evidence]]
url = "https://veri.ornek.org/lisans"
warc_filename = "{WARC}"
warc_record_offset = 0
warc_record_length = 100
payload_sha256 = "{SHA}"
position = "main"

[[domains.robots]]
host = "veri.ornek.org"
status = 200
warc_filename = "{WARC}"
warc_record_offset = 200
warc_record_length = 50
payload_sha256 = "{SHA}"
ai_blocked = []
content_signals = []
"""


def page(body: str, head: str = "", footer: str = LICENSE_LINK) -> str:
    return (
        f"<html><head><title>Veri seti</title>{head}</head><body><main>{body}</main>"
        f"<footer>{footer}</footer></body></html>"
    )


def response(html: str, headers: tuple[str, ...] = ()) -> bytes:
    payload = html.encode("utf-8")
    lines = ["HTTP/1.1 200 OK", "Content-Type: text/html; charset=utf-8", *headers]
    return "\r\n".join(lines).encode() + b"\r\n\r\n" + payload


def fetched_dir(tmp_path: Path, pages: list[tuple[str, bytes, dict[str, Any]]]) -> Path:
    """Write ``records.warc.gz`` and ``fetched.parquet`` for (url, member, row changes)."""
    directory = tmp_path / "raw"
    directory.mkdir()
    rows, data = [], b""
    for number, (url, gz, changes) in enumerate(pages):
        host_path = url.split("://", 1)[1]
        host, _, path = host_path.partition("/")
        row = {
            "url_surtkey": surt_host(host) + ")/" + path,
            "url": url,
            "domain": "ornek.org",
            "content_languages": "tur",
            "content_truncated": None,
            "fetch_time": None,
            "warc_filename": WARC,
            "warc_record_offset": 1000 * number,
            "warc_record_length": len(gz),
            "local_offset": len(data),
            "local_length": len(gz),
            "member_sha256": hashlib.sha256(gz).hexdigest(),
        }
        row.update(changes)
        rows.append(row)
        data += gz
    (directory / RECORDS_FILE).write_bytes(data)
    pq.write_table(
        pa.Table.from_pylist(rows, schema=cc_inputs.FETCHED_SCHEMA), directory / FETCHED_FILE
    )
    (directory / "reviews.toml").write_text(REVIEWS_TOML, encoding="utf-8")
    (directory / "inputs.txt").write_text(RECORDS_FILE + "\n", encoding="utf-8")
    return directory


def record_for(html: str, headers: tuple[str, ...] = ()) -> bytes:
    return member(record_bytes(response(html, headers)))


OPTIONS = {"crawl": CRAWL, "fetched_file": FETCHED_FILE, "reviews_file": "reviews.toml"}


def read(directory: Path, reviews: dict[str, Any] | None = None) -> list[Any]:
    parsed = parse_reviews({"domains": [reviews or review()]})
    reader = CommonCrawlReader(directory, directory / "inputs.txt", OPTIONS, parsed)
    return list(reader.read_file(RECORDS_FILE))


def reason(document: Any) -> str | None:
    rejection = document.metadata.get(REJECTION_KEY)
    return None if rejection is None else rejection["reason"]


class TestInputs:
    def test_surt_host(self) -> None:
        assert surt_host("acikveri.bizizmir.com") == "com,bizizmir,acikveri"
        assert surt_host("www.Ornek.org") == "org,ornek"
        with pytest.raises(ValueError):
            surt_host("localhost")

    def test_scope_prefixes(self) -> None:
        other = review(domain="baska.org", hosts=[])
        other["license_evidence"] = [dict(other["license_evidence"][0], url="https://baska.org/l")]
        other["robots"] = [dict(other["robots"][0], host="baska.org")]
        reviews = parse_reviews({"domains": [review(), other]})
        by_domain = {r.domain: scope_prefixes(r) for r in reviews.reviews}
        assert by_domain == {
            "ornek.org": ["org,ornek,veri)"],
            "baska.org": ["org,baska)", "org,baska,"],
        }

    def test_write_inputs(self, tmp_path: Path) -> None:
        rows_a = [
            Row("veri.ornek.org", "a", "tur"),
            Row("veri.ornek.org", "b", "eng,tur"),  # Turkish second: not in the universe
            Row("www.ornek.org", "c", "tur"),  # outside the reviewed hosts
            Row("baska.org", "d", "tur"),  # no accepted review
        ]
        rows_b = [Row("veri.ornek.org", "e", "tur"), Row("veri.ornek.org", "f", "tur", mime="x")]
        server = index_server([rows_a, rows_b])
        reviews_path = tmp_path / "reviews.toml"
        reviews_path.write_text(REVIEWS_TOML, encoding="utf-8")
        reviews = parse_reviews({"domains": [review()]})
        record = write_inputs(make_client(server), CRAWL, reviews, reviews_path, tmp_path / "in")
        table = pq.read_table(tmp_path / "in" / INPUTS_FILE).to_pylist()
        assert [row["url"] for row in table] == [
            "https://veri.ornek.org/a",
            "https://veri.ornek.org/e",
        ]
        assert record["rows"] == 2 and record["domains"] == {"ornek.org": 2}
        with pytest.raises(FileExistsError):
            write_inputs(make_client(server), CRAWL, reviews, reviews_path, tmp_path / "in")

    def test_inputs_with_more_than_two_prefixes(self, tmp_path: Path) -> None:
        # One host review (one prefix) and one whole-domain review (two prefixes).
        other = review(domain="baska.org", hosts=[])
        other["license_evidence"] = [dict(other["license_evidence"][0], url="https://baska.org/l")]
        other["robots"] = [dict(other["robots"][0], host="baska.org")]
        reviews = parse_reviews({"domains": [review(), other]})
        rows = [
            Row("baska.org", "d", "tur"),
            Row("yazi.baska.org", "g", "tur"),
            Row("veri.ornek.org", "a", "tur"),
            Row("www.ornek.org", "c", "tur"),  # outside the reviewed hosts
        ]
        table = cc_inputs.domain_inputs(make_client(index_server([rows])), CRAWL, reviews)
        listed = {row["url"]: row["domain"] for row in table.to_pylist()}
        assert listed == {
            "https://baska.org/d": "baska.org",
            "https://veri.ornek.org/a": "ornek.org",
            "https://yazi.baska.org/g": "baska.org",
        }

    def test_no_valid_review(self, tmp_path: Path) -> None:
        reviews = parse_reviews(
            {"domains": [review(reviewed=dt.date(2090, 1, 1), approved=dt.date(2090, 1, 2))]}
        )
        with pytest.raises(ValueError, match="no accepted domain review"):
            cc_inputs.domain_inputs(make_client(index_server([[]])), CRAWL, reviews)

    def test_fetch_resumes(self, tmp_path: Path) -> None:
        members = [record_for(page(f"<p>{PROSE}{n}</p>")) for n in range(5)]
        blob = b"".join(members)
        offsets = [sum(len(m) for m in members[:n]) for n in range(5)]
        server = FakeServer({WARC: blob})
        directory = tmp_path / "in"
        directory.mkdir()
        rows = [
            {
                "url_surtkey": f"org,ornek,veri)/{n}",
                "url": f"https://veri.ornek.org/{n}",
                "domain": "ornek.org",
                "content_languages": "tur",
                "content_truncated": None,
                "fetch_time": None,
                "warc_filename": WARC,
                "warc_record_offset": offsets[n],
                "warc_record_length": len(members[n]),
            }
            for n in range(5)
        ]
        pq.write_table(
            pa.Table.from_pylist(rows, schema=cc_inputs.INPUT_SCHEMA), directory / INPUTS_FILE
        )
        first = fetch_records(make_client(server), directory, workers=1, batch=2, time_budget=-1)
        assert first["done"] == 0
        partial = fetch_records(make_client(server), directory, workers=1, batch=2, limit=2)
        assert partial["done"] == 2 and partial["records_sha256"] is None
        records = directory / RECORDS_FILE
        records.write_bytes(records.read_bytes() + b"half a member")  # a write that was cut off
        done = fetch_records(make_client(server), directory, workers=2, batch=2)
        assert done["done"] == 5 and done["records_sha256"]
        assert (directory / RECORDS_FILE).read_bytes() == blob
        fetched = pq.read_table(directory / FETCHED_FILE).to_pylist()
        assert [row["local_offset"] for row in fetched] == offsets

    def test_cli(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        server = index_server([[Row("veri.ornek.org", "a", "tur")]])
        monkeypatch.setattr(cli, "CommonCrawlClient", lambda: make_client(server))
        reviews_path = tmp_path / "reviews.toml"
        reviews_path.write_text(REVIEWS_TOML, encoding="utf-8")
        code = cli.main(
            [
                "cc-inputs",
                CRAWL,
                str(tmp_path / "in"),
                "--domains",
                str(reviews_path),
                "--workers",
                "1",
            ]
        )
        assert code == 0
        assert json.loads(capsys.readouterr().out)["rows"] == 1


class TestReader:
    def test_kept_page(self, tmp_path: Path) -> None:
        html = page(f"<h2>Duraklar</h2><p>{PROSE}</p><ul><li>Bir</li><li>İki</li></ul>")
        directory = fetched_dir(tmp_path, [("https://veri.ornek.org/veri/1", record_for(html), {})])
        [document] = read(directory)
        assert reason(document) is None
        metadata = document.metadata
        assert metadata["source_id"] == "commoncrawl"
        assert metadata["source_doc_id"] == "org,ornek,veri)/veri/1"
        assert metadata["title"] == "Veri seti"
        assert metadata["license"] == "CC-BY-4.0"
        assert metadata["license_evidence"] == "https://veri.ornek.org/lisans"
        assert metadata["license_snapshot_sha256"] == SHA
        assert metadata["attribution"].endswith("; https://veri.ornek.org/veri/1")
        assert metadata["fetch_date"] == "2099-01-01"
        assert metadata["warc_record"]["filename"] == WARC
        assert metadata["warc_record"]["record_id"].startswith("<urn:uuid:")
        assert metadata["doc_type"] == "web_page"
        # Blocks are separated by a blank line; list items keep one line break.
        assert "Duraklar\n\n" in document.text and "Bir\n- İki" in document.text

    @pytest.mark.parametrize(
        ("html", "headers", "expected"),
        [
            (page(f"<p>{PROSE}</p>", footer=""), (), "license_signal_missing"),
            (
                page(
                    f"<p>{PROSE}</p>",
                    footer='<a rel="license" href="https://creativecommons.org/licenses/by-nc/4.0/">x</a>',
                ),
                (),
                "license_mismatch",
            ),
            (page(f"<p>{PROSE}</p>", head='<meta name="robots" content="noai">'), (), "ai_opt_out"),
            (page(f"<p>{PROSE}</p>"), ("X-Robots-Tag: noai",), "ai_opt_out"),
            (page("<p></p>"), (), "empty_text"),
        ],
    )
    def test_page_gates(
        self, tmp_path: Path, html: str, headers: tuple[str, ...], expected: str
    ) -> None:
        directory = fetched_dir(
            tmp_path, [("https://veri.ornek.org/veri/1", record_for(html, headers), {})]
        )
        [document] = read(directory)
        assert reason(document) == expected

    def test_news(self, tmp_path: Path) -> None:
        html = page(f"<p>{PROSE}</p>")
        directory = fetched_dir(
            tmp_path, [("https://veri.ornek.org/haberler/1", record_for(html), {})]
        )
        [document] = read(directory)
        assert reason(document) == "news"

    def test_versionless_mark_counts(self, tmp_path: Path) -> None:
        html = page(f"<p>{PROSE}</p>", footer="Bu sitedeki içerik CC BY lisansı altındadır.")
        directory = fetched_dir(tmp_path, [("https://veri.ornek.org/v", record_for(html), {})])
        [document] = read(directory)
        assert reason(document) is None  # "CC BY" with no version: the review gives 4.0

    def test_record_gates(self, tmp_path: Path) -> None:
        good = record_for(page(f"<p>{PROSE}</p>"))
        block = response(page(f"<p>{PROSE}</p>"))
        tampered = member(record_bytes(block, payload_digest=sha1_base32(b"other")))
        directory = fetched_dir(
            tmp_path,
            [
                ("https://veri.ornek.org/1", tampered, {}),
                ("https://veri.ornek.org/2", good, {"content_truncated": "length"}),
                ("https://www.ornek.org/3", good, {}),
            ],
        )
        assert [reason(d) for d in read(directory)] == [
            "digest_mismatch",
            "truncated",
            "not_approved",
        ]

    def test_domain_robots_opt_out(self) -> None:
        # Review records cannot accept a domain whose robots.txt opts out; the reader checks
        # again in case a record is edited by hand.
        accepted = parse_reviews({"domains": [review()]}).reviews[0]
        robots = dataclasses.replace(accepted.robots[0], ai_blocked=("GPTBot",))
        blocked = dataclasses.replace(accepted, robots=(robots,))
        scan = scan_page(page(f"<p>{PROSE}</p>"))
        decision = page_gates(blocked, "https://veri.ornek.org/1", scan, ())
        assert decision.reason == "ai_opt_out" and decision.detail == "robots.txt: GPTBot"
        assert page_gates(accepted, "https://veri.ornek.org/1", scan, ()).keep
        assert page_gates(None, "https://veri.ornek.org/1", scan, ()).reason == "not_approved"

    def test_changed_record_is_an_error(self, tmp_path: Path) -> None:
        directory = fetched_dir(
            tmp_path, [("https://veri.ornek.org/1", record_for(page("<p>x</p>")), {})]
        )
        data = bytearray((directory / RECORDS_FILE).read_bytes())
        data[-1] ^= 1
        (directory / RECORDS_FILE).write_bytes(bytes(data))
        with pytest.raises(ValueError, match="does not match"):
            read(directory)

    def test_spec(self, tmp_path: Path) -> None:
        directory = fetched_dir(
            tmp_path, [("https://veri.ornek.org/1", record_for(page("<p>x</p>")), {})]
        )
        assert SOURCE.side_inputs(OPTIONS) == {FETCHED_FILE, "reviews.toml"}
        assert SOURCE.flag_steps == {"fineweb_quality", "gopher_quality"}
        assert [step for step, _ in SOURCE.filters(OPTIONS)] == [
            "gopher_repetition",
            "fineweb_quality",
            "gopher_quality",
        ]
        reader = SOURCE.build_reader(
            SourceInputs(directory, (RECORDS_FILE,), directory / "inputs.txt", CRAWL), OPTIONS
        )
        assert isinstance(reader, CommonCrawlReader)
        with pytest.raises(ValueError, match="no accepted domain review"):
            SOURCE.build_reader(
                SourceInputs(directory, (RECORDS_FILE,), directory / "inputs.txt", CRAWL),
                dict(OPTIONS, crawl="CC-MAIN-2050-01"),
            )


class TestFilters:
    def test_repetition_drops_and_quality_flags(self) -> None:
        rules = dict(SOURCE.filters(OPTIONS))
        repeated = "\n".join(["Aynı satır tekrar tekrar yazılmış burada."] * 30)
        assert not rules["gopher_repetition"](repeated).keep
        varied = (
            "Kentin açık veri portalı ulaşım, çevre ve nüfus verilerini yayımlar. "
            "Her veri setinin açıklaması, güncellenme sıklığı ve lisansı ayrı sayfada yer alır. "
            "Kullanıcılar dosyaları indirip kendi çalışmalarında kullanabilir."
        )
        assert rules["gopher_repetition"](varied).keep
        assert not rules["gopher_quality"]("kısa").keep


class TestExtract:
    def test_same_words_as_plain_text(self) -> None:
        html = page(
            f"<h1>Başlık</h1><p>{PROSE}</p><ul><li>Bir madde</li><li>İki madde</li></ul>"
            "<table><tr><td>A</td><td>1</td></tr><tr><td>B</td><td>2</td></tr></table>"
            f"<p>{PROSE}Son paragraf.</p>"
        )
        # trafilatura's deduplicate=True remembers segments across calls; start both clean.
        reset_caches()
        text = extract_text(html)
        reset_caches()
        assert text.split() == plain_text(html).split()
        assert "\n\n" in text
        assert extract_text("<html><body></body></html>") == ""


def test_gzip_members_concatenate() -> None:
    first, second = record_for(page("<p>a</p>")), record_for(page("<p>b</p>"))
    assert gzip.decompress(first + second).count(b"WARC/1.0") == 2
