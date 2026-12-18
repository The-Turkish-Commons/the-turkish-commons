"""mevzuat.gov.tr: text extraction, signature blocks, list/fetch/pack and ``ttc run``."""

from __future__ import annotations

import hashlib
import http.cookiejar
import io
import json
import threading
import urllib.request
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, ClassVar
from urllib.parse import parse_qs, urlsplit

import pyarrow.parquet as pq
import pytest
from pypdf import PdfWriter

from synthetic import (
    LICENSE_PAGE_SHA256,
    read_jsonl_gz,
    snapshot_inputs,
    write_license_snapshot,
)
from the_turkish_commons.config import parse_config
from the_turkish_commons.core.mevzuat import (
    body_length,
    html_to_text,
    letter_share,
    pdf_body,
    pdf_to_text,
    remove_signature_block,
    split_title,
    strip_index_header,
)
from the_turkish_commons.download import Downloader
from the_turkish_commons.dt.steps import REJECTION_KEY
from the_turkish_commons.runner import run_source
from the_turkish_commons.sources import mevzuat_fetch
from the_turkish_commons.sources.mevzuat import SOURCE, MevzuatReader
from the_turkish_commons.sources.mevzuat_fetch import (
    document_key,
    fetch_list,
    fetch_pages,
    pack,
    read_list,
    record_path,
)
from the_turkish_commons.sources.registry import SourceInputs

# Invented laws and names.
LAW_HTML = """<html><head><style>p {margin: 0}</style><script>var x = 1;</script></head><body>
<table class=MsoNormalTable><tr><td><p>Kanun Numarası</p></td><td><p>: 9999</p></td></tr></table>
<p class=MsoNormal>ÖRNEK KANUNU</p>
<p class=MsoNormal>MADDE 1 \u2013 (1) Bu Kanunun<sup>1</sup> amacı,
örnek bir metin&nbsp;  vermektir.<br>İkinci cümle
5 m<sup>2</sup> alanı ve 10<sup>6</sup> adedi anlatır.</p>
<p class=MsoNormal>MADDE 2 \u2013 (1) Bu Kanun yayımı tarihinde yürürlüğe girer.</p>
<p class=MsoNormal>&nbsp;</p>
<table><tr><td>Sayı</td><td>Madde</td><td>Tarih</td></tr><tr><td>7000</td><td>2</td><td>1/1/2020</td></tr></table>
<p>[1] 1/1/2020 tarihli ve 7000 sayılı Kanunla değiştirilmiştir.</p>
</body></html>"""
REGULATION_HTML = (
    "<p>ÖRNEK</p><p>YÖNETMELİĞİ[1]</p>"
    "<p>MADDE 1 \u2013 (1) Bu Yönetmeliğin amacı örnek kurumun çalışma usullerini "
    "belirlemektir.</p>"
    "<p>MADDE 2 \u2013 (1) Bu Yönetmelik yayımı tarihinde yürürlüğe girer.</p>"
    "<p>Örnek Bakanı</p><p>Ayşe ÖRNEKOĞLU</p>"
)


def test_html_to_text() -> None:
    assert html_to_text(LAW_HTML) == (
        "Kanun Numarası: 9999\n\nÖRNEK KANUNU\n\n"
        "MADDE 1 \u2013 (1) Bu Kanunun[1] amacı, örnek bir metin vermektir. "
        "İkinci cümle 5 m\u00b2 alanı ve 10^6 adedi anlatır.\n\n"
        "MADDE 2 \u2013 (1) Bu Kanun yayımı tarihinde yürürlüğe girer.\n\n"
        "| Sayı | Madde | Tarih |\n|---|---|---|\n| 7000 | 2 | 1/1/2020 |\n\n"
        "[1] 1/1/2020 tarihli ve 7000 sayılı Kanunla değiştirilmiştir."
    )


def test_header_rows_and_tables() -> None:
    html = (
        "<table><tr><td>Bakanlık Adı</td><td>:</td><td>Örnek Bakanlığı</td></tr>"
        "<tr><td>Tebliğ No</td><td>: 2004/1</td></tr></table>"
        "<table><tr><td>A</td><td></td><td>B|C</td><td>D</td></tr>"
        "<tr><td>1</td><td></td><td>2</td></tr><tr><td>Not</td></tr></table>"
        "<p>20 <sup>o</sup>C ve (<sup>*</sup>) işareti, Madde<sup>(3)</sup></p>"
    )
    assert html_to_text(html).split("\n\n") == [
        "Bakanlık Adı: Örnek Bakanlığı",
        "Tebliğ No: 2004/1",
        "| A | B\\|C | D |\n|---|---|---|\n| 1 | 2 |  |",
        "Not",
        "20 \u00b0C ve ([*]) işareti, Madde[3]",
    ]


def test_titles_and_bodies() -> None:
    title = "ÖRNEK KURUM YÖNETMELİĞİ"
    text = "ÖRNEK KURUM\n\nYÖNETMELİĞİ[1]\n\nMADDE 1 \u2013 Amaç."
    assert split_title(title, text) == (title, "MADDE 1 \u2013 Amaç.")
    longer = "ÖRNEK KURUM UYGULAMA VE ARAŞTIRMA MERKEZİ\n\nYÖNETMELİĞİ[1]\n\nMADDE 1 \u2013 Amaç."
    assert split_title("Örnek Kurum Uygulama ve Araştırma Merkezi", longer) == (
        "ÖRNEK KURUM UYGULAMA VE ARAŞTIRMA MERKEZİ YÖNETMELİĞİ",
        "MADDE 1 \u2013 Amaç.",
    )
    assert split_title("Başka Bir Başlık", text) == ("Başka Bir Başlık", text)
    indexed = "Bakanlık Adı: X\n\nTebliğin Adı: Y\n\nR. Gazete Sayısı: 1\n\nMetin."
    assert strip_index_header(indexed) == "Metin."
    assert strip_index_header("Kurum: X\n\nMetin.") == "Kurum: X\n\nMetin."
    stub = (
        "Kanun Numarası: 1\n\nKabul Tarihi: 1/1/2000\n\n"
        "Metni görmek için tıklayınız\n\n[1] Bir dipnot.\n\n—— • ——"
    )
    assert body_length(None, stub) == 0
    circular = (
        "GENELGE Cumhurbaşkanlığından: Konu: Örnek Gün GENELGE 2025/9 9 Mayıs 2025 CUMA "
        "Resmî Gazete Sayı : 33000\n\n8 Mayıs 2025 Recep Tayyip ERDOĞAN CUMHURBAŞKANI"
    )
    assert body_length(None, circular) == 0
    assert body_length(None, "MADDE 1 \u2013 Amaç.") == len("MADDE 1 \u2013 Amaç.")
    assert letter_share("abc %&") == 0.6
    assert letter_share("") == 0.0


def test_layout_tables() -> None:
    # Some pages put their whole text in one table cell, with data tables inside it.
    html = (
        "<table><tr><td><p>ÖRNEK YÖNETMELİĞİ</p><p>BİRİNCİ BÖLÜM</p>"
        "<p>MADDE 1 \u2013 (1) Amaç.</p>"
        "<table><tr><td>Sayı</td><td>Madde</td><td>Tarih</td></tr>"
        "<tr><td><p>7000</p></td><td>2</td><td>1/1/2020</td></tr></table>"
        "<p>MADDE 2 \u2013 Yürürlük.</p></td></tr></table>"
        "<p>Son paragraf.</p><td>Tablosuz hücre</td><p>Bitti.</p>"
    )
    assert html_to_text(html).split("\n\n") == [
        "ÖRNEK YÖNETMELİĞİ",
        "BİRİNCİ BÖLÜM",
        "MADDE 1 \u2013 (1) Amaç.",
        "| Sayı | Madde | Tarih |\n|---|---|---|\n| 7000 | 2 | 1/1/2020 |",
        "MADDE 2 \u2013 Yürürlük.",
        "Son paragraf.",
        "Tablosuz hücre",
        "Bitti.",
    ]


def test_pdf_text() -> None:
    text = "Birinci satır devam-\nediyor ve\nbiter.\n\n  İkinci paragraf  \n\n\n"
    assert pdf_to_text(text) == "Birinci satır devamediyor ve biter.\n\nİkinci paragraf"
    header = (
        "Cumhurbaşkanlığından: GENELGE 2018/1 Sayfa : 298 "
        "RESMÎ GAZETE 15 Temmuz 2018 \u2013 Sayı : 30479"
    )
    assert pdf_body(header) == ""
    assert pdf_body(f"{header}\n\nGenelgenin metni.") == "Genelgenin metni."


@pytest.mark.parametrize(
    ("text", "removed"),
    [
        (
            "MADDE 5 \u2013 Yürürlük.\n\nRecep Tayyip ERDOĞAN\n\nCUMHURBAŞKANI",
            ("Recep Tayyip ERDOĞAN", "CUMHURBAŞKANI"),
        ),
        (
            "Madde 3 \u2013 Yürütme.\n\nAdalet Bakanı\n\nAhmet YILMAZ",
            ("Adalet Bakanı", "Ahmet YILMAZ"),
        ),
        ("MADDE 12 \u2013 (1) Bu Tebliğ hükümlerini Bakan yürütür.", ()),
        ("KHK/336 | \u2013 | 5/8/1988\n\nANAYASA MAHKEMESİ İPTAL KARARLARININ", ()),
        ("Metin.\n\nHAYVAN SAĞLIĞI KANUNU", ()),
    ],
)
def test_signature_blocks(text: str, removed: tuple[str, ...]) -> None:
    result = remove_signature_block(text)
    assert result.removed == removed
    assert result.text == text.split("\n\n" + removed[0])[0] if removed else result.text == text


def blank_pdf() -> bytes:
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def item(number: str, tur: int, title: str, **extra: Any) -> dict[str, Any]:
    return {
        "mevzuatNo": number,
        "mevzuatTur": tur,
        "mevzuatTertip": "5",
        "mevAdi": title,
        "resmiGazeteTarihi": "01.01.2020",
        "resmiGazeteSayisi": "30000",
        "isPlainTextBlank": False,
        "url": f"mevzuat?MevzuatNo={number}",
        **extra,
    }


class _Site(BaseHTTPRequestHandler):
    base: ClassVar[str] = ""
    lists: ClassVar[dict[str, list[dict[str, Any]]]] = {}
    posts: ClassVar[list[dict[str, Any]]] = []

    def log_message(self, format: str, *args: Any) -> None:
        pass

    def reply(self, status: int, body: bytes, headers: dict[str, str] | None = None) -> None:
        self.send_response(status)
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        path = urlsplit(self.path)
        if path.path == "/robots.txt":
            self.reply(200, b"User-agent: Googlebot\nNoindex: /\n")
        elif path.path == "/":
            page = b'<form><input name="antiforgerytoken" type="hidden" value="T0KEN" /></form>'
            self.reply(200, page, {"Set-Cookie": "session=s1; Path=/"})
        elif path.path == "/anasayfa/MevzuatFihristDetayIframe":
            number = parse_qs(path.query)["MevzuatNo"][0]
            self.reply(200, (LAW_HTML if number == "9999" else REGULATION_HTML).encode())
        elif path.path.endswith(".pdf"):
            self.reply(200, blank_pdf())
        else:
            self.reply(404, b"")

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        type(self).posts.append(body)
        parameters = body["parameters"]
        if parameters["antiforgerytoken"] != "T0KEN" or "session=s1" not in (
            self.headers["Cookie"] or ""
        ):
            self.reply(600, b"")
            return
        rows = self.lists[parameters["MevzuatTur"]]
        page = rows[body["start"] : body["start"] + body["length"]]
        self.reply(200, json.dumps({"recordsTotal": len(rows), "data": page}).encode())


@dataclass
class Site:
    base: str
    stop: Callable[[], None]


def serve(handler: type[BaseHTTPRequestHandler]) -> Site:
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()

    def stop() -> None:
        if thread.is_alive():
            httpd.shutdown()
            httpd.server_close()
            thread.join()

    return Site(f"http://127.0.0.1:{httpd.server_address[1]}", stop)


@pytest.fixture
def site() -> Iterator[Site]:
    running = serve(_Site)
    base = running.base
    genelge = {"isPlainTextBlank": True, "resmiGazeteTarihiYil": "2018", "resmiGazeteTarihiAy": "7"}
    _Site.lists = {
        "Kanun": [item("9999", 1, "ÖRNEK KANUNU"), item("2709", 1, "ANAYASA")],
        "Tuzuk": [item("5", 17, "ÖRNEK İÇTÜZÜĞÜ")],
        "TumYonetmelik": [item("10001", 7, "ÖRNEK YÖNETMELİĞİ")],
        "Teblig": [],
        "CumhurbaskanligiGenelgeleri": [
            item(
                "1",
                22,
                "Örnek genelge",
                resmiGazeteTarihiGun="15",
                **genelge,
                url=f"{base}/MevzuatMetin/CumhurbaskanligiGenelgeleri/20180715-1.pdf",
            ),
            item(
                "1",
                22,
                "Aynı numaralı başka genelge",
                resmiGazeteTarihiGun="16",
                **genelge,
                url=f"{base}/MevzuatMetin/CumhurbaskanligiGenelgeleri/20180716-1.pdf",
            ),
        ],
    }
    _Site.posts = []
    try:
        yield running
    finally:
        running.stop()


def local_opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(
        urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()),
        urllib.request.ProxyHandler({}),
    )


def local_downloader() -> Downloader:
    return Downloader(
        user_agent="TTC/test (+https://example.org/ttc)",
        opener=urllib.request.build_opener(urllib.request.ProxyHandler({})),
        sleep=lambda seconds: None,
        min_interval=0.0,
    )


def test_list_fetch_pack_and_run(
    tmp_path: Path, site: Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(mevzuat_fetch, "PAGE_SIZE", 1)
    listed = tmp_path / "mevzuat" / "list.jsonl"
    record = fetch_list(listed, base=site.base, opener=local_opener(), sleep=lambda seconds: None)
    assert record["totals"] == {
        "kanunlar": 2,
        "tuzukler": 1,
        "yonetmelikler": 1,
        "tebligler": 0,
        "cumhurbaskanligi_genelgeleri": 2,
    }
    keys = [document_key(row) for row in read_list(listed)]
    assert keys == ["1.5.9999", "17.5.5", "22.5.20180715-1", "22.5.20180716-1", "7.5.10001"]
    assert all(post["parameters"]["antiforgerytoken"] == "T0KEN" for post in _Site.posts)
    starts = [post["start"] for post in _Site.posts if post["parameters"]["MevzuatTur"] == "Kanun"]
    assert starts == [0, 1]
    with pytest.raises(FileExistsError):
        fetch_list(listed, base=site.base, opener=local_opener(), sleep=lambda seconds: None)

    pages = tmp_path / "mevzuat" / "pages"
    counts = fetch_pages(listed, pages, downloader=local_downloader(), base=site.base, limit=2)
    assert (counts["fetched"], counts["out_of_scope"]) == (2, 1)
    counts = fetch_pages(listed, pages, downloader=local_downloader(), base=site.base)
    assert (counts["fetched"], counts["present"]) == (2, 2)
    assert sorted(path.name for path in pages.iterdir()) == [
        "1.5.9999.html",
        "22.5.20180715-1.pdf",
        "22.5.20180716-1.pdf",
        "7.5.10001.html",
    ]

    packed = tmp_path / "in" / "mevzuat-2026-12-15.jsonl.gz"
    packed.parent.mkdir()
    assert pack(listed, pages, packed)["out_of_scope"] == 1
    assert json.loads(record_path(packed).read_text(encoding="utf-8"))["documents"] == 5

    write_license_snapshot(packed.parent, SOURCE.license_page)
    data = {
        "source": "mevzuat",
        "snapshot": "2026-12-15",
        "run_id": "test-run",
        "version": "v0.0",
        "data_dir": str(tmp_path / "data"),
        "inputs": [
            {"path": str(packed)},
            {"path": str(record_path(packed))},
            *snapshot_inputs(packed.parent),
        ],
        "license_snapshot": "license.html",
        "source_options": {"pack": packed.name},
    }
    site.stop()  # no server thread while the run forks its workers
    result = run_source(parse_config(data, tmp_path))
    rows = {
        row["source_doc_id"]: row
        for path in result.processed_dir.rglob("*.parquet")
        for row in pq.read_table(path).to_pylist()
    }
    assert set(rows) == {"1.5.9999", "7.5.10001"}
    law, regulation = rows["1.5.9999"], rows["7.5.10001"]
    assert (law["doc_type"], law["license"], law["rights_basis"]) == (
        "kanun",
        "LicenseRef-TR-FSEK-31",
        "official_text",
    )
    assert law["url"].endswith("/mevzuat?MevzuatNo=9999&MevzuatTur=1&MevzuatTertip=5")
    page = pages / "1.5.9999.html"
    assert law["content_sha256"] == hashlib.sha256(page.read_bytes()).hexdigest()
    assert (law["license_url"], law["license_snapshot_sha256"]) == (None, LICENSE_PAGE_SHA256)
    assert (law["snapshot"], law["attribution"]) == (
        "2026-12-15",
        "T.C. Cumhurbaşkanlığı Mevzuat Bilgi Sistemi (mevzuat.gov.tr)",
    )
    assert law["fetch_date"] is not None
    shards = read_jsonl_gz(sorted((result.interim_dir / "shards").glob("*.jsonl.gz")))
    gazette = {row["metadata"]["source_doc_id"]: row["metadata"] for row in shards}["1.5.9999"]
    assert (gazette["rg_date"], gazette["rg_number"]) == ("01.01.2020", "30000")
    assert regulation["doc_type"] == "yönetmelik"
    assert regulation["title"] == "ÖRNEK YÖNETMELİĞİ"
    assert regulation["text"].startswith("MADDE 1")  # the title lines are removed
    assert regulation["text"].endswith("yürürlüğe girer.")  # signature block removed
    assert "ÖRNEKOĞLU" not in regulation["text"]
    rejections = read_jsonl_gz(sorted((result.interim_dir / "rejections").rglob("*.jsonl.gz")))
    assert sorted((r["reason"], r["detail"]) for r in rejections) == [
        ("no_text_layer", None),
        ("no_text_layer", None),
        ("out_of_scope", "type 17"),
    ]


def test_expired_token_is_renewed(tmp_path: Path, site: Site) -> None:
    """A rejected listing request opens the home page again for a new token and retries."""

    class Expiring(_Site):
        failures = 1

        def do_POST(self) -> None:
            if Expiring.failures:
                Expiring.failures -= 1
                self.rfile.read(int(self.headers["Content-Length"]))
                self.reply(600, b"")
                return
            super().do_POST()

    expiring = serve(Expiring)
    try:
        record = fetch_list(
            tmp_path / "list.jsonl", base=expiring.base, opener=local_opener(), sleep=lambda s: None
        )
    finally:
        expiring.stop()
    assert (record["documents"], Expiring.failures) == (5, 0)


PAGE_SHA256 = hashlib.sha256(b"synthetic page").hexdigest()


@pytest.mark.parametrize(
    ("record", "reason"),
    [
        ({"pdf_text": "'( '&#!)%\"))  $)$%&(( " * 12}, "garbled_text_layer"),
        (
            {"pdf_text": "Genelgenin metni sürüyor. " * 10 + "\n\n—— • ——\n\nBaşka belge."},
            "mixed_gazette_page",
        ),
        ({"html": "<p>ÖRNEK TEBLİĞ</p><p>Metni görmek için tıklayınız</p>"}, "no_body"),
        ({"html": "<p>ÖRNEK TEBLİĞ</p><p>" + "Bu Tebliğ bir örnektir. " * 6 + "</p>"}, None),
    ],
)
def test_reader_rejections(tmp_path: Path, record: dict[str, Any], reason: str | None) -> None:
    paths = tmp_path / "paths.txt"
    paths.write_text("x\n")
    reader = MevzuatReader(tmp_path, paths, "2026-12-15")
    base = {
        "key": "9.5.1",
        "mevzuat_tur": "9",
        "mevzuat_no": "1",
        "mevzuat_tertip": "5",
        "page_sha256": PAGE_SHA256,
    }
    document = reader._document({**base, "title": "ÖRNEK TEBLİĞ", **record})
    rejection = document.metadata.get(REJECTION_KEY) or {}
    assert rejection.get("reason") == reason
    if reason is None:
        assert document.text.startswith("Bu Tebliğ")


def test_the_pack_is_checked_against_its_record(tmp_path: Path) -> None:
    packed = tmp_path / "mevzuat-2026-12-15.jsonl.gz"
    packed.write_bytes(b"pack")
    record_path(packed).write_text(
        json.dumps({"sha256": hashlib.sha256(b"pack").hexdigest()}), encoding="utf-8"
    )
    inputs = SourceInputs(tmp_path, (packed.name,), tmp_path / "inputs.txt", "2026-12-15")
    options = {"pack": packed.name}
    assert SOURCE.side_inputs(options) == {f"{packed.name}.json"}
    SOURCE.build_reader(inputs, options)
    packed.write_bytes(b"another pack")
    with pytest.raises(ValueError, match="does not match the SHA-256 in its record"):
        SOURCE.build_reader(inputs, options)
    record_path(packed).unlink()
    with pytest.raises(ValueError, match="cannot read the record"):
        SOURCE.build_reader(inputs, options)
    with pytest.raises(ValueError, match=r"from the pack 'mevzuat-2026-12-16\.jsonl\.gz' alone"):
        SOURCE.build_reader(inputs, {"pack": "mevzuat-2026-12-16.jsonl.gz"})
    with pytest.raises(ValueError, match="pack must be the file name"):
        SOURCE.side_inputs({"pack": "list.jsonl"})
    with pytest.raises(ValueError, match="missing"):
        SOURCE.check_options({})


def test_reader_needs_the_page_digest(tmp_path: Path) -> None:
    paths = tmp_path / "paths.txt"
    paths.write_text("x\n")
    reader = MevzuatReader(tmp_path, paths, "2026-12-15")
    record = {"key": "9.5.1", "mevzuat_tur": "9", "mevzuat_no": "1", "mevzuat_tertip": "5"}
    with pytest.raises(ValueError, match="pack the list and the pages again"):
        reader._document({**record, "title": "ÖRNEK TEBLİĞ", "html": "<p>Metin.</p>"})
    # Out-of-scope rows have no page, so they need no digest.
    out_of_scope = reader._document({**record, "mevzuat_tur": "17", "key": "17.5.1"})
    assert out_of_scope.metadata[REJECTION_KEY]["reason"] == "out_of_scope"


def test_reader_title_on_one_line(tmp_path: Path) -> None:
    paths = tmp_path / "paths.txt"
    paths.write_text("x\n")
    reader = MevzuatReader(tmp_path, paths, "2026-12-15")
    base = {
        "key": "9.5.1",
        "mevzuat_tur": "9",
        "mevzuat_no": "1",
        "mevzuat_tertip": "5",
        "page_sha256": PAGE_SHA256,
    }
    body = "<p>ÖRNEK</p><p>TEBLİĞ</p><p>" + "Bu Tebliğ bir örnektir. " * 6 + "</p>"
    document = reader._document({**base, "title": "ÖRNEK\r\nTEBLİĞ", "html": body})
    assert document.metadata["title"] == "ÖRNEK TEBLİĞ"
    assert document.text.startswith("Bu Tebliğ")
