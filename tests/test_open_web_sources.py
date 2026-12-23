"""Source gates for directly sourced open web pages and the OpenStreetMap Wiki dump."""

from __future__ import annotations

import base64
import dataclasses
import gzip
import hashlib
import json
from http.client import HTTPMessage
from pathlib import Path
from typing import Any, ClassVar
from urllib.error import HTTPError, URLError

import pytest

from the_turkish_commons.core.licenses import license_rule
from the_turkish_commons.dt.steps import REJECTION_KEY
from the_turkish_commons.sources.open_web import PROFILES, LicensedWebReader, capture_pages
from the_turkish_commons.sources.openstreetmap_wiki import OpenStreetMapWikiReader
from the_turkish_commons.sources.registry import available_sources, get_source

PROSE = (
    "Bu Türkçe kılavuz, açık veri kataloğunun kullanımını ve kaynakların güvenli biçimde "
    "yeniden kullanılmasını açıklayan özgün bir metindir."
)
LICENSE_LINK = '<a rel="license" href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a>'


def page(*, head: str = "", license_link: str = LICENSE_LINK) -> bytes:
    return (
        "<html><head><title>Türkçe kılavuz</title>"
        '<meta name="citation_author" content="Aylin Yılmaz">'
        + head
        + "</head><body><main><article><h1>Türkçe kılavuz</h1><p>"
        + PROSE
        + "</p></article></main><footer>"
        + license_link
        + "</footer></body></html>"
    ).encode("utf-8")


def reader_for(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    robots: str = "User-agent: *\nAllow: /\n",
) -> LicensedWebReader:
    profile = dataclasses.replace(
        PROFILES["zemin"],
        host="example.test",
        path_prefixes=("/index.php/pub/article/view/",),
        robots_sha256=hashlib.sha256(robots.encode()).hexdigest(),
        minimum_interval=0.0,
    )
    robots_path = tmp_path / "robots.txt"
    robots_path.write_text(robots, encoding="utf-8")
    from the_turkish_commons.sources import open_web

    monkeypatch.setattr(open_web, "PROFILES", {"test": profile})
    paths = tmp_path / "inputs.txt"
    paths.write_text("pages.jsonl\n", encoding="utf-8")
    return LicensedWebReader(tmp_path, paths, profile, robots_path.name, "2026-12-22")


def raw_page(
    html: bytes | None = None,
    *,
    url: str = "https://example.test/index.php/pub/article/view/12",
    kind: str = "research_article",
    status: int = 200,
    head: str = "",
    license_link: str = LICENSE_LINK,
) -> dict[str, Any]:
    payload = html if html is not None else page(head=head, license_link=license_link)
    return {
        "url": url,
        "source_doc_id": "12",
        "content_kind": kind,
        "fetch_date": "2026-12-22",
        "http_status": status,
        "headers": [["Content-Type", "text/html; charset=utf-8"]],
        "html_base64": base64.b64encode(payload).decode("ascii"),
    }


def rejection(document: Any) -> str | None:
    info = document.metadata.get(REJECTION_KEY)
    return None if info is None else str(info["reason"])


def test_every_approved_source_has_a_pinned_license_spec() -> None:
    expected = {
        "open_web_zemin",
        "open_web_kilavuzlar",
        "open_web_kadikoy",
        "open_web_konya",
        "open_web_tuzla",
        "openstreetmap_wiki",
    }
    assert expected <= set(available_sources())
    for name in expected:
        spec = get_source(name)
        assert spec.license_page is not None
        assert spec.required_options == {"robots_file"}
    assert license_rule("CC-BY-SA-2.0") is not None


def test_licensed_page_is_extracted_with_provenance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    reader = reader_for(tmp_path, monkeypatch)
    document = reader._document(raw_page(), "pages.jsonl", 1)
    assert document.text
    assert document.metadata["source_id"] == "zemin"
    assert document.metadata["license"] == "CC-BY-4.0"
    assert document.metadata["license_evidence"] == PROFILES["zemin"].evidence
    assert document.metadata["content_sha256"] == hashlib.sha256(page()).hexdigest()
    assert document.metadata["snapshot"] == "2026-12-22"
    assert document.metadata["attribution"].startswith("Aylin Yılmaz; Zemin:")
    assert rejection(document) is None


def test_page_level_ai_optout_is_rejected(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    reader = reader_for(tmp_path, monkeypatch)
    document = reader._document(raw_page(head='<meta name="robots" content="noai">'), "p", 1)
    assert rejection(document) == "ai_opt_out"


def test_zemin_article_without_author_credit_is_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    reader = reader_for(tmp_path, monkeypatch)
    html = page().replace(b'<meta name="citation_author" content="Aylin Y\xc4\xb1lmaz">', b"")
    document = reader._document(raw_page(html), "p", 1)
    assert rejection(document) == "author_attribution_missing"


def test_ai_crawler_robots_rule_is_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    robots = "User-agent: GPTBot\nDisallow: /index.php/pub/article/view/\nUser-agent: *\nAllow: /\n"
    reader = reader_for(tmp_path, monkeypatch, robots)
    document = reader._document(raw_page(), "p", 1)
    assert rejection(document) == "ai_opt_out"


def test_wrong_license_and_out_of_scope_paths_are_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    reader = reader_for(tmp_path, monkeypatch)
    wrong = reader._document(
        raw_page(
            license_link=(
                '<a rel="license" href="https://creativecommons.org/licenses/by-nc/4.0/">'
                "CC BY-NC 4.0</a>"
            )
        ),
        "p",
        1,
    )
    excluded = reader._document(
        raw_page(url="https://example.test/index.php/pub/announcement/view/3"), "p", 2
    )
    assert rejection(wrong) == "license_mismatch"
    assert rejection(excluded) == "source_path_excluded"


def test_kilavuz_archive_path_is_excluded() -> None:
    assert not PROFILES["kilavuzlar"].allows_path("/kilavuzlar/arsiv/linux/old.html")
    assert PROFILES["kilavuzlar"].allows_path("/kilavuzlar/linux/current.html")


def test_konya_localized_catalog_paths_are_allowed_but_api_is_not() -> None:
    assert PROFILES["konya"].allows_path("/tr/dataset/hastane-yatak-sayilari")
    assert not PROFILES["konya"].allows_path("/tr/showcase/dashboards")
    assert not PROFILES["konya"].allows_path("/showcase/dashboards")
    assert not PROFILES["konya"].allows_path("/api/3/action/package_list")


def test_kadikoy_static_guides_are_allowed_but_api_is_not() -> None:
    assert PROFILES["kadikoy"].allows_path("/tr/user-guide")
    assert PROFILES["kadikoy"].allows_path("/tr/faq")
    assert not PROFILES["kadikoy"].allows_path("/api/3/action/package_list")


def test_konya_dataset_preview_rows_are_removed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    robots = "User-agent: *\nAllow: /\n"
    profile = dataclasses.replace(
        PROFILES["konya"],
        host="example.test",
        robots_sha256=hashlib.sha256(robots.encode()).hexdigest(),
        minimum_interval=0.0,
    )
    from the_turkish_commons.sources import open_web

    monkeypatch.setattr(open_web, "PROFILES", {"test": profile})
    robots_path = tmp_path / "robots.txt"
    robots_path.write_text(robots, encoding="utf-8")
    paths = tmp_path / "inputs.txt"
    paths.write_text("pages.jsonl\n", encoding="utf-8")
    reader = LicensedWebReader(tmp_path, paths, profile, robots_path.name, "2026-12-22")
    html = (
        "<html><body><main><nav>Ana Sayfa</nav><h1>Konya veri kümesi</h1>"
        '<div class="kv-detail-head__d other"><p>Bu açıklama korpusta kalmalıdır.</p></div>'
        "<p>dosya.csv</p>"
        '<div id="onizleme"><h2>Önizleme</h2><table>'
        "<tr><th>Ad</th><th>Adres</th></tr>"
        "<tr><td>Örnek Kişi</td><td>Örnek Mahallesi</td></tr>"
        "</table></div></main><footer>"
        '<a rel="license" href="https://creativecommons.org/licenses/by/4.0/">'
        "CC BY 4.0</a></footer></body></html>"
    ).encode()
    row = raw_page(
        html,
        url="https://example.test/tr/dataset/test",
        kind="dataset_description",
    )
    document = reader._document(row, "pages.jsonl", 1)
    assert document.text == "Bu açıklama korpusta kalmalıdır."
    assert "Örnek Kişi" not in document.text
    assert "Örnek Mahallesi" not in document.text
    assert rejection(document) is None


@pytest.mark.parametrize(
    "body",
    [
        "<p>Unrelated description</p>",
        '<div class="kv-detail-head__d">One</div><div class="kv-detail-head__d">Two</div>',
        '<div id="onizleme"><div class="kv-detail-head__d">Preview</div></div>',
        '<div class="kv-detail-head__d"><table><tr><td>Preview</td></tr></table></div>',
        "",
    ],
)
def test_konya_description_fails_closed(body: str) -> None:
    from the_turkish_commons.sources.open_web import _konya_dataset_description

    assert _konya_dataset_description(f"<html><body>{body}</body></html>") == ""


def test_konya_description_preserves_prose_only() -> None:
    from the_turkish_commons.sources.open_web import _konya_dataset_description

    html = (
        '<div class="kv-detail-head__d">'
        "<p>İlk <strong>açıklama</strong>.</p>"
        "<table><tr><td>Özel veri</td></tr></table>"
        "<p>İkinci açıklama.</p><script>unwanted()</script></div>"
    )
    assert _konya_dataset_description(html) == "İlk açıklama.\n\nİkinci açıklama."


def test_kilavuz_code_is_removed_from_cc_by_sa_prose(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    robots = "User-agent: *\nAllow: /\n"
    profile = dataclasses.replace(
        PROFILES["kilavuzlar"],
        host="example.test",
        robots_sha256=hashlib.sha256(robots.encode()).hexdigest(),
        minimum_interval=0.0,
    )
    from the_turkish_commons.sources import open_web

    monkeypatch.setattr(open_web, "PROFILES", {"test": profile})
    robots_path = tmp_path / "robots.txt"
    robots_path.write_text(robots, encoding="utf-8")
    paths = tmp_path / "inputs.txt"
    paths.write_text("pages.jsonl\n", encoding="utf-8")
    reader = LicensedWebReader(tmp_path, paths, profile, robots_path.name, "2026-12-22")
    html = (
        "<html><head><title>Özgün kılavuz</title></head><body><main><article>"
        "<p>Bu metinde komut örnekleri çıkarılmalıdır.</p>"
        "<p>Örnek <code>INLINE_SECRET_COMMAND</code> metni.</p>"
        "<pre>BLOCK_SECRET_COMMAND</pre>"
        '</article></main><footer><a rel="license" '
        'href="https://creativecommons.org/licenses/by-sa/4.0/">'
        "CC BY-SA 4.0</a></footer></body></html>"
    ).encode()
    row = raw_page(
        html,
        url="https://example.test/kilavuzlar/docker/current/",
        kind="guide",
    )
    row["source_doc_id"] = "docker-current"
    document = reader._document(row, "pages.jsonl", 1)
    assert "Bu metinde komut örnekleri çıkarılmalıdır." in document.text
    assert "Örnek" not in document.text
    assert "INLINE_SECRET_COMMAND" not in document.text
    assert "BLOCK_SECRET_COMMAND" not in document.text
    assert rejection(document) is None


def test_open_web_capture_resumes_from_completed_gzip_members(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from the_turkish_commons.sources import open_web

    robots_text = "User-agent: *\nAllow: /\n"
    profile = dataclasses.replace(
        PROFILES["zemin"],
        host="example.test",
        robots_sha256=hashlib.sha256(robots_text.encode()).hexdigest(),
        minimum_interval=0.0,
    )
    monkeypatch.setattr(open_web, "PROFILES", {"test": profile})
    robots = tmp_path / "robots.txt"
    robots.write_text(robots_text, encoding="utf-8")
    urls = tmp_path / "urls.jsonl"
    entries = [
        {
            "url": f"https://example.test/index.php/pub/article/view/{page_id}",
            "source_doc_id": page_id,
            "content_kind": "research_article",
        }
        for page_id in ("1", "2")
    ]
    urls.write_text("".join(json.dumps(entry) + "\n" for entry in entries), encoding="utf-8")
    output = tmp_path / "capture.jsonl.gz"
    request_urls: list[str] = []

    class Response:
        status = 200
        headers: ClassVar[dict[str, str]] = {"Content-Type": "text/html; charset=utf-8"}

        def __init__(self, url: str) -> None:
            self.url = url

        def __enter__(self) -> Response:
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def geturl(self) -> str:
            return self.url

        def read(self, _size: int) -> bytes:
            return page()

    def fetch(request: Any, *, timeout: float) -> Response:
        del timeout
        request_urls.append(request.full_url)
        if len(request_urls) == 2:
            raise HTTPError(request.full_url, 404, "Not Found", HTTPMessage(), None)
        return Response(request.full_url)

    monkeypatch.setattr(open_web, "urlopen", fetch)
    with pytest.raises(ValueError, match="request failed"):
        capture_pages("test", urls, robots, output, fetch_date="2026-12-22")
    partial = output.with_name(output.name + ".partial")
    assert not output.exists()
    assert partial.exists()
    result = capture_pages("test", urls, robots, output, fetch_date="2026-12-22", resume=True)
    assert result["pages"] == 2
    assert request_urls == [entries[0]["url"], entries[1]["url"], entries[1]["url"]]
    assert output.exists()
    assert not partial.with_name(partial.name + ".state.json").exists()


def test_open_web_capture_retries_temporary_server_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from the_turkish_commons.sources import open_web

    robots_text = "User-agent: *\nAllow: /\n"
    profile = dataclasses.replace(
        PROFILES["zemin"],
        host="example.test",
        robots_sha256=hashlib.sha256(robots_text.encode()).hexdigest(),
        minimum_interval=0.0,
    )
    monkeypatch.setattr(open_web, "PROFILES", {"test": profile})
    robots = tmp_path / "robots.txt"
    robots.write_text(robots_text, encoding="utf-8")
    urls = tmp_path / "urls.jsonl"
    url = "https://example.test/index.php/pub/article/view/1"
    urls.write_text(
        json.dumps(
            {
                "url": url,
                "source_doc_id": "1",
                "content_kind": "research_article",
            }
        )
        + "\n",
        encoding="utf-8",
    )
    attempts = 0
    delays: list[float] = []

    class Response:
        status = 200
        headers: ClassVar[dict[str, str]] = {"Content-Type": "text/html; charset=utf-8"}

        def __enter__(self) -> Response:
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def geturl(self) -> str:
            return url

        def read(self, _size: int) -> bytes:
            return page()

    def fetch(_request: Any, *, timeout: float) -> Response:
        nonlocal attempts
        del timeout
        attempts += 1
        if attempts == 1:
            raise HTTPError(url, 502, "Bad Gateway", HTTPMessage(), None)
        if attempts == 2:
            raise URLError("temporary connection failure")
        if attempts == 3:
            raise TimeoutError("temporary read timeout")
        return Response()

    monkeypatch.setattr(open_web, "urlopen", fetch)
    monkeypatch.setattr("the_turkish_commons.sources.open_web.time.sleep", delays.append)
    result = capture_pages(
        "test", urls, robots, tmp_path / "capture.jsonl.gz", fetch_date="2026-12-22"
    )
    assert result["pages"] == 1
    assert attempts == 4
    assert delays == [1.0, 2.0, 4.0]


def test_osm_reader_streams_only_turkish_content_namespace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from the_turkish_commons.sources import openstreetmap_wiki

    robots_text = "User-agent: *\nAllow: /dump/\nDisallow: /w/\nDisallow: /api/\n"
    robots = tmp_path / "robots.txt"
    robots.write_text(robots_text, encoding="utf-8")
    monkeypatch.setattr(
        openstreetmap_wiki, "ROBOTS_SHA256", hashlib.sha256(robots_text.encode()).hexdigest()
    )
    xml = """<?xml version="1.0" encoding="UTF-8"?>
    <mediawiki xmlns="http://www.mediawiki.org/xml/export-0.11/">
      <page><title>Tr:Deneme</title><ns>0</ns><id>123</id><revision><id>456</id>
        <text>Bu, Türkçe açık wiki sayfasında yer alan, insan tarafından yazılmış uzun bir
        açıklamadır. Bu sayfa İngilizce sayfanın birebir kopyasıdır.
        [[File:Map.png|harita]] [[Category:Test]]</text>
      </revision></page>
      <page><title>English page</title><ns>0</ns><id>789</id><revision><id>999</id>
        <text>English content.</text></revision></page>
      <page><title>Tr:User:Alerque</title><ns>0</ns><id>790</id><revision><id>1000</id>
        <text>Personal website and location: İzmir.</text></revision></page>
      <page><title>Tr:User talk:Alerque</title><ns>0</ns><id>791</id><revision><id>1001</id>
        <text>Personal discussion.</text></revision></page>
    </mediawiki>""".encode()
    dump = tmp_path / "dump.xml.gz"
    with gzip.open(dump, "wb") as handle:
        handle.write(xml)
    paths = tmp_path / "inputs.txt"
    paths.write_text("dump.xml.gz\n", encoding="utf-8")
    reader = OpenStreetMapWikiReader(tmp_path, paths, "2026-12-01", robots.name)
    documents = list(reader.read_file(dump.name))
    assert len(documents) == 1
    assert documents[0].metadata["source_id"] == "openstreetmap_wiki_tr"
    assert documents[0].metadata["license"] == "CC-BY-SA-2.0"
    assert documents[0].metadata["is_translation"] is True
    assert documents[0].metadata["fetch_date"] == "2026-12-01"
    assert documents[0].metadata["source_doc_id"] == "123:456"
    assert "oldid=456" in documents[0].metadata["url"]
    assert "action=history" in documents[0].metadata["attribution"]
    assert "File:Map.png" not in documents[0].text
    assert "Category:Test" not in documents[0].text


def test_osm_reader_rejects_a_page_with_an_explicit_incompatible_license() -> None:
    from the_turkish_commons.sources.openstreetmap_wiki import _clean_wikitext

    with pytest.raises(ValueError, match="explicit_nonfree_template"):
        _clean_wikitext("Türkçe metin. {{CC-BY-SA-4.0}}")


@pytest.mark.parametrize(
    "description",
    [
        "Hava Kalitesi İstasyonları konum bilgileridir.",
        "Toplu Ulaşım otobüs hat bilgileridir.",
        "Akıllı durak ekranları bulunan durakların konumları ve enerji tipi bilgisidir.",
    ],
)
def test_konya_short_unique_descriptions_are_not_repetition(description: str) -> None:
    from the_turkish_commons.sources.open_web_konya import SOURCE

    rules = dict(SOURCE.filters({}))
    assert rules["gopher_repetition"](description).keep


@pytest.mark.parametrize(
    "description",
    [
        "hava kalitesi hava kalitesi hava kalitesi",
        "Akıllı durak.\nAkıllı durak.\nAkıllı durak.",
        "bir iki üç dört beş altı yedi sekiz dokuz on " * 4,
        "",
    ],
)
def test_konya_still_rejects_actual_repetition_and_empty_text(description: str) -> None:
    from the_turkish_commons.sources.open_web_konya import SOURCE

    assert not dict(SOURCE.filters({}))["gopher_repetition"](description).keep


@pytest.mark.parametrize(
    ("source_id", "title", "expected"),
    [
        (
            "opendata_konya",
            "İtfaiye Noktaları - Veri Seti - Konya Büyükşehir Belediyesi Açık Veri Platformu",
            "İtfaiye Noktaları",
        ),
        (
            "opendata_kadikoy",
            "Engelsiz Sosyal Hizmet Merkezi - Veri seti - Kadiköy Açık Veri Portalı",
            "Engelsiz Sosyal Hizmet Merkezi",
        ),
        ("opendata_kadikoy", "Kullanım Kılavuzu - Kadıköy Açık Veri Portalı", "Kullanım Kılavuzu"),
        (
            "kilavuzlar",
            "Docker içinde GUI uygulaması çalıştırmak · Kılavuzlar",
            "Docker içinde GUI uygulaması çalıştırmak",
        ),
        (
            "kilavuzlar",
            "Kılavuzlar — C++, Docker, Linux ve sanallaştırma",
            "Kılavuzlar — C++, Docker, Linux ve sanallaştırma",
        ),
        (
            "zemin",
            "Türkçe Literatürde İham Teriminin Seyri | Zemin",
            "Türkçe Literatürde İham Teriminin Seyri",
        ),
        ("zemin", "Bir Başlık | Zemin üzerine", "Bir Başlık | Zemin üzerine"),
        ("openstreetmap_wiki_tr", "Bir Başlık | Zemin", "Bir Başlık | Zemin"),
        ("zemin", None, None),
    ],
)
def test_source_specific_title_suffixes(
    source_id: str, title: str | None, expected: str | None
) -> None:
    from the_turkish_commons.sources.open_web import _clean_page_title

    assert _clean_page_title(source_id, title) == expected


def test_reader_stores_clean_title(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    reader = reader_for(tmp_path, monkeypatch)
    original = page().replace(b"</title>", b" | Zemin</title>", 1)
    document = reader._document(raw_page(original), "pages.jsonl", 1)
    assert document.metadata["title"] == "Türkçe kılavuz"
    assert document.metadata["content_sha256"] == hashlib.sha256(original).hexdigest()
    assert rejection(document) is None


def test_kilavuz_removes_dependent_list_items_and_code_intros() -> None:
    from the_turkish_commons.sources.open_web import _without_code_markup

    raw = (
        "<article><p>Bağımsız açıklama.</p>"
        "<ul><li><code>x</code> ile işlem yapın.</li><li>Bağımsız madde.</li></ul>"
        "<p>Şu komutu yazın:</p><pre><code>secret</code></pre>"
        "<p>Son açıklama.</p></article>"
    )
    result = _without_code_markup(raw)
    assert "ile işlem yapın" not in result
    assert "Şu komutu yazın" not in result
    assert "secret" not in result
    assert "Bağımsız madde." in result
    assert "Son açıklama." in result


def test_kilavuz_layout_code_does_not_reject_all_prose() -> None:
    from the_turkish_commons.sources.open_web import _without_code_markup

    raw = (
        "<html><body><nav><div>Menu <code>command</code></div></nav>"
        "<main><article><p>Independent prose.</p>"
        "<div>Use <span><code>secret</code></span> to run it.</div>"
        "<p>Another explanation.</p></article></main>"
        "<footer>Build <code>revision</code></footer></body></html>"
    )
    result = _without_code_markup(raw)
    assert "Independent prose." in result
    assert "Another explanation." in result
    for removed in ("command", "secret", "revision", "to run it", "<code"):
        assert removed not in result


def test_kilavuz_unbounded_inline_code_still_fails_closed() -> None:
    from the_turkish_commons.sources.open_web import _without_code_markup

    assert _without_code_markup("<article>Use <code>command</code> here.</article>") == ""


def test_osm_removes_wiki_markup_without_partial_lines() -> None:
    from the_turkish_commons.sources.openstreetmap_wiki import _clean_wikitext

    raw = (
        "{{Tag|religion|confucian}} ile ilgili olan bir tapınak.\n"
        "Tam açıklama.<ref>Kaynak</ref>\n"
        "<nowiki>[[Category:Users in İstanbul]]</nowiki>\n"
        "{{Navigation}}\n"
        "Başka bir açıklama."
    )
    assert _clean_wikitext(raw) == "Tam açıklama.\nBaşka bir açıklama."


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Bu sayfa Türkçe bir özetidir.", True),
        ("{{Translated page|en|Example}} Bağımsız metin.", True),
        ("Çeviri araçları hakkında bir açıklama.", None),
    ],
)
def test_osm_translation_disclosures(raw: str, expected: bool | None) -> None:
    from the_turkish_commons.sources.openstreetmap_wiki import _translation_mark

    assert _translation_mark(raw) is expected


def test_osm_rejects_explicit_machine_translation() -> None:
    from the_turkish_commons.sources.openstreetmap_wiki import _translation_mark

    with pytest.raises(ValueError, match="machine_generated"):
        _translation_mark("Bu sayfa otomatik olarak çevrilmiştir.")
    with pytest.raises(ValueError, match="machine_generated"):
        _translation_mark("{{Machine_translation}} Metin.")


@pytest.mark.parametrize(
    "body",
    [
        "<h1>Veri Seti</h1><section>Ek Bilgi"
        "<table><tr><td>Son Güncelleme</td></tr></table></section>",
        '<div class="notes"></div>',
        '<div class="notes">Veri Seti</div>',
        '<div class="notes">Bir</div><div class="notes">İki</div>',
        '<section id="dataset-resources"><div class="notes">Dosya açıklaması</div></section>',
    ],
)
def test_kadikoy_rejects_missing_real_description(body: str) -> None:
    from the_turkish_commons.sources.open_web import _kadikoy_dataset_description

    assert _kadikoy_dataset_description(f"<main>{body}</main>", "Veri Seti") == ""


def test_kadikoy_keeps_only_catalog_notes() -> None:
    from the_turkish_commons.sources.open_web import _kadikoy_dataset_description
    from the_turkish_commons.sources.open_web_kadikoy import SOURCE

    raw = (
        '<main><h1>Veri Seti</h1><div class="notes embedded-content">'
        "<p>İlçedeki kütüphane konumlarıdır.</p></div>"
        '<section id="dataset-resources"><div class="notes">Dosya açıklaması</div></section>'
        "<table><tr><td>Yazan</td></tr></table></main>"
    )
    text = _kadikoy_dataset_description(raw, "Veri Seti")
    assert text == "İlçedeki kütüphane konumlarıdır."
    assert dict(SOURCE.filters({}))["gopher_repetition"](text).keep
