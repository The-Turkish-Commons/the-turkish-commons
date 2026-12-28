"""Journals: OAI records, article page gates, capture and the PDF reader (all synthetic)."""

from __future__ import annotations

import base64
import dataclasses
import gzip
import hashlib
import json
from pathlib import Path
from typing import Any

import orjson
import pytest

from pdf_fixtures import make_pdf
from the_turkish_commons.core.journal import (
    Scope,
    article_page,
    oai_rejection,
    page_rejection,
    parse_oai_page,
    turkish_galley,
)
from the_turkish_commons.dt.steps import REJECTION_KEY
from the_turkish_commons.sources import journal
from the_turkish_commons.sources.journal import (
    PROFILES,
    JournalBlocked,
    JournalReader,
    capture_journal,
)
from the_turkish_commons.sources.registry import get_source

ROBOTS = b"User-agent: *\nDisallow: /cache/\n"  # the reviewed standard OJS file
HOST = "turkeridergisi.com"
ROOT = f"https://{HOST}/index.php/pub"
BY = "https://creativecommons.org/licenses/by/4.0"


def oai_page(records: list[dict[str, Any]], token: str | None = None) -> bytes:
    items = []
    for record in records:
        if record.get("deleted"):
            items.append(
                f'<record><header status="deleted"><identifier>{record["id"]}</identifier>'
                "</header></record>"
            )
            continue
        fields = "".join(
            f"<dc:{tag}>{value}</dc:{tag}>"
            for tag, values in record["dc"].items()
            for value in values
        )
        items.append(
            f"<record><header><identifier>{record['id']}</identifier></header><metadata>"
            '<oai_dc:dc xmlns:oai_dc="http://www.openarchives.org/OAI/2.0/oai_dc/" '
            f'xmlns:dc="http://purl.org/dc/elements/1.1/">{fields}</oai_dc:dc></metadata></record>'
        )
    resumption = f"<resumptionToken>{token}</resumptionToken>" if token else ""
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<OAI-PMH xmlns="http://www.openarchives.org/OAI/2.0/"><ListRecords>'
        + "".join(items)
        + resumption
        + "</ListRecords></OAI-PMH>"
    ).encode()


def dc(number: int, **extra: list[str]) -> dict[str, list[str]]:
    fields = {
        "title": [f"Makale {number}"],
        "rights": ["Telif Hakkı (c) 2026 Yazar", BY],
        "type": ["info:eu-repo/semantics/article", "Araştırma Makalesi"],
        "language": ["tur"],
        "date": ["2026-06-30"],
        "identifier": [f"{ROOT}/article/view/{number}"],
        "relation": [f"{ROOT}/article/view/{number}/{number + 100}"],
        "source": ["Türkeri; Sayı 3 (2026)"],
    }
    fields.update(extra)
    return fields


def landing(
    *, rights: str = BY, section: str = "Makaleler", footer_only: bool = False, lang: str = "tr"
) -> bytes:
    rights_meta = "" if footer_only else f'<meta name="DC.Rights" content="{rights}"/>'
    return f"""<html><head><title>Makale</title>
<meta name="citation_title" content="Örnek Makale"/>
<meta name="citation_author" content="Ayşe Yılmaz"/>
<meta name="citation_language" content="{lang}"/>
<meta name="citation_doi" content="10.0000/turkeri.1"/>
<meta name="DC.Type.articleType" content="{section}"/>
{rights_meta}</head><body><main><h1>Örnek Makale</h1></main>
<footer><a rel="license" href="{BY}/">CC BY 4.0</a></footer></body></html>""".encode()


PROSE = "of the article body text runs on across the page like ordinary prose here."
WORDS = ("alpha", "bravo", "charlie", "delta", "echo", "foxtrot", "golf", "hotel", "india")


def article_pdf(extra: str = "") -> bytes:
    pages = []
    for page in range(3):
        lines = [
            (72, 760 - 14 * i, 11, f"{WORDS[page]} line {WORDS[i % 9]}{i} {PROSE}")
            for i in range(25)
        ]
        if extra and page == 0:
            lines.append((72, 380, 11, extra))
        pages.append(lines)
    return make_pdf(pages)


# -- core.journal -----------------------------------------------------------------------------


def test_parse_oai_page_reads_records_and_token() -> None:
    records, token = parse_oai_page(
        oai_page(
            [{"id": "oai:x:article/1", "dc": dc(1)}, {"id": "oai:x:article/2", "deleted": True}],
            "T1",
        )
    )
    assert token == "T1"
    assert records[0].identifier == "oai:x:article/1"
    assert records[0].landing_urls == (f"{ROOT}/article/view/1",)
    assert records[0].galley_urls == (f"{ROOT}/article/view/1/101",)
    assert records[0].types == ("Araştırma Makalesi",)
    assert records[0].issue == 3
    assert records[1].deleted


def test_parse_oai_page_refuses_entities_and_reports_errors() -> None:
    with pytest.raises(ValueError, match="DTD"):
        parse_oai_page(b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "b">]><x/>')
    no_match = (
        b'<OAI-PMH xmlns="http://www.openarchives.org/OAI/2.0/">'
        b'<error code="noRecordsMatch">none</error></OAI-PMH>'
    )
    assert parse_oai_page(no_match) == ([], None)
    bad = no_match.replace(b"noRecordsMatch", b"badArgument")
    with pytest.raises(ValueError, match="badArgument"):
        parse_oai_page(bad)


@pytest.mark.parametrize(
    ("fields", "scope", "reason"),
    [
        ({}, Scope(), None),
        (
            {"rights": ["https://creativecommons.org/licenses/by-nc-nd/4.0/"]},
            Scope(),
            "oai_license",
        ),
        ({"type": ["Kitap Tanıtımı"]}, Scope(), "article_type"),
        ({"type": ["Peer-reviewed Review Article"]}, Scope(), "article_type"),
        ({"type": ["Değerlendirmeden Geçmiş Makale"]}, Scope(), None),
        ({"language": ["eng"]}, Scope(), "language"),
        ({"relation": []}, Scope(), "no_galley"),
        ({}, Scope(min_issue=98), "issue_out_of_scope"),
        ({"date": ["2019-05-01"]}, Scope(min_year=2021), "year_out_of_scope"),
    ],
)
def test_oai_rejection(fields: dict[str, list[str]], scope: Scope, reason: str | None) -> None:
    records, _ = parse_oai_page(oai_page([{"id": "oai:x:article/7", "dc": dc(7, **fields)}]))
    assert oai_rejection(records[0], scope) == reason


@pytest.mark.parametrize(
    ("page", "reason"),
    [
        (landing(), None),
        (landing(footer_only=True), "license_signal_missing"),
        (landing(rights="https://creativecommons.org/licenses/by-nc-nd/4.0/"), "license_mismatch"),
        (landing(section="Kitap Tanıtım ve Değerlendirme"), "article_type"),
        (landing(section="Görüşler"), "article_type"),
        (landing(section="Makaleler (Dosya)"), None),
        (landing(section="Critical Essay"), "article_type"),
        (landing(lang="en"), "language"),
    ],
)
def test_page_rejection(page: bytes, reason: str | None) -> None:
    result = page_rejection(article_page(page.decode()), Scope())
    assert (result[0] if result else None) == reason


def test_reviewed_research_sections_pass_only_for_their_journal() -> None:
    by_sa = "https://creativecommons.org/licenses/by-sa/4.0"
    field = landing(rights=by_sa, section="Science Education Research Articles")
    ated = PROFILES["ated"].scope
    assert page_rejection(article_page(field.decode(), []), ated) is None
    assert page_rejection(article_page(field.decode(), []), Scope(license="CC-BY-SA-4.0")) == (
        "article_type",
        "Science Education Research Articles",
    )
    editorial = landing(rights=by_sa, section="Editorial")
    assert page_rejection(article_page(editorial.decode(), []), ated) == (
        "article_type",
        "Editorial",
    )


def test_a_second_license_on_the_page_conflicts() -> None:
    page = landing().replace(
        b"<main>", b'<main><a href="https://creativecommons.org/licenses/by-nc/4.0/">CC BY-NC</a>'
    )
    result = page_rejection(article_page(page.decode()), Scope())
    assert result is not None and result[0] == "license_conflict"


def test_page_without_authors_is_rejected() -> None:
    page = landing().replace('<meta name="citation_author" content="Ayşe Yılmaz"/>'.encode(), b"")
    assert page_rejection(article_page(page.decode()), Scope()) == (
        "author_attribution_missing",
        None,
    )


# -- capture ----------------------------------------------------------------------------------


class Response:
    def __init__(self, url: str, status: int, body: bytes, content_type: str) -> None:
        self.url = url
        self.status = status
        self.body = body
        self.headers = {"Content-Type": content_type}

    def __enter__(self) -> Response:
        return self

    def __exit__(self, *_args: object) -> None:
        return None

    def geturl(self) -> str:
        return self.url

    def read(self, _size: int) -> bytes:
        return self.body


def serve(routes: dict[str, tuple[int, bytes, str]], requested: list[str]) -> Any:
    def fetch(request: Any, *, timeout: float) -> Response:
        del timeout
        url = request.full_url
        requested.append(url)
        status, body, kind = routes[url]
        return Response(url, status, body, kind)

    return fetch


def routes_for(
    pdf_status: int = 200, pdf_body: bytes | None = None
) -> dict[str, tuple[int, bytes, str]]:
    return {
        f"{ROOT}/oai?verb=ListRecords&metadataPrefix=oai_dc": (
            200,
            oai_page(
                [
                    {"id": "oai:t:article/1", "dc": dc(1)},
                    {"id": "oai:t:article/2", "dc": dc(2, language=["eng"])},
                ],
                "tok/1",
            ),
            "text/xml",
        ),
        f"{ROOT}/oai?verb=ListRecords&resumptionToken=tok%2F1": (
            200,
            oai_page([{"id": "oai:t:article/3", "dc": dc(3)}]),
            "text/xml",
        ),
        f"{ROOT}/article/view/1": (200, landing(), "text/html; charset=utf-8"),
        f"{ROOT}/article/view/3": (200, landing(section="Book Review"), "text/html"),
        f"{ROOT}/article/download/1/101": (
            pdf_status,
            pdf_body or article_pdf(),
            "application/pdf",
        ),
    }


@pytest.fixture
def robots(tmp_path: Path) -> Path:
    path = tmp_path / "robots.txt"
    path.write_bytes(ROBOTS)
    return path


def test_capture_harvests_gates_and_resumes(
    tmp_path: Path, robots: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    requested: list[str] = []
    monkeypatch.setattr(journal, "urlopen", serve(routes_for(), requested))
    monkeypatch.setattr("the_turkish_commons.sources.journal.time.sleep", lambda _s: None)
    output = tmp_path / "capture"
    result = capture_journal("turkeri", robots, output, fetch_date="2026-12-23")
    assert result["scope"] == {"in_scope": 2, "language": 1}
    assert result["articles"] == 2
    # the book review's page is fetched, but not its PDF
    assert f"{ROOT}/article/download/3/103" not in requested
    with gzip.open(output / "articles.jsonl.gz", "rb") as handle:
        rows = [orjson.loads(line) for line in handle]
    assert [row["source_doc_id"] for row in rows] == ["1", "3"]
    assert rows[1]["pdf_base64"] is None
    assert base64.b64decode(rows[0]["pdf_base64"]).startswith(b"%PDF-")
    requested.clear()
    again = capture_journal("turkeri", robots, output, fetch_date="2026-12-23", resume=True)
    assert again["articles"] == 2
    assert requested == []  # the harvest is complete and every article is done
    with pytest.raises(FileExistsError):
        capture_journal("turkeri", robots, output, fetch_date="2026-12-23")


def test_capture_stops_on_a_block(
    tmp_path: Path, robots: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    challenge = b"<html><title>Just a moment...</title></html>"
    routes = routes_for()
    routes[f"{ROOT}/article/download/1/101"] = (200, challenge, "text/html")
    monkeypatch.setattr(journal, "urlopen", serve(routes, []))
    monkeypatch.setattr("the_turkish_commons.sources.journal.time.sleep", lambda _s: None)
    with pytest.raises(JournalBlocked):
        capture_journal("turkeri", robots, tmp_path / "c", fetch_date="2026-12-23")
    assert json.loads((tmp_path / "c" / "blocked.json").read_text())["journal"] == "turkeri"


def galley_links(*labels: str, article: int = 1) -> str:
    return "".join(
        f'<a class="obj_galley_link pdf" href="{ROOT}/article/view/{article}/{100 + n}">{label}</a>'
        for n, label in enumerate(labels, start=1)
    )


def test_article_title_is_the_citation_title_before_dc_title() -> None:
    english = '<meta name="DC.Title" content="Reflections from the Learning Environment"/>'
    page = landing().decode().replace("<head>", "<head>" + english)
    assert article_page(page).title == "Örnek Makale"
    without = page.replace('<meta name="citation_title" content="Örnek Makale"/>', "")
    assert article_page(without).title == "Reflections from the Learning Environment"


def test_turkish_galley_is_the_one_the_page_labels_turkish() -> None:
    galleys = (f"{ROOT}/article/view/1/101", f"{ROOT}/article/view/1/102")
    assert turkish_galley(galley_links("pdf", "pdf (Türkçe)"), galleys) == galleys[1]
    labels = ("Download Full-Text (PDF)", "Tam Metin İndir (PDF) (Türkçe)")
    assert turkish_galley(galley_links(*labels), galleys) == galleys[1]
    # no galley labelled Turkish, two of them, or a label on another article's galley: no choice
    assert turkish_galley(galley_links("pdf", "pdf (English)"), galleys) is None
    assert turkish_galley(galley_links("PDF (Türkçe)", "pdf (Türkçe)"), galleys) is None
    assert turkish_galley(galley_links("pdf", "pdf (Türkçe)", article=2), galleys) is None


def test_capture_reads_the_galley_labelled_turkish(
    tmp_path: Path, robots: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    galleys = [f"{ROOT}/article/view/1/101", f"{ROOT}/article/view/1/102"]
    routes = routes_for()
    routes[f"{ROOT}/oai?verb=ListRecords&metadataPrefix=oai_dc"] = (
        200,
        oai_page([{"id": "oai:t:article/1", "dc": dc(1, relation=galleys)}]),
        "text/xml",
    )
    links = galley_links("pdf", "pdf (Türkçe)").encode()
    page = landing().replace(b"</main>", links + b"</main>")
    routes[f"{ROOT}/article/view/1"] = (200, page, "text/html; charset=utf-8")
    routes[f"{ROOT}/article/download/1/102"] = (200, article_pdf(), "application/pdf")
    requested: list[str] = []
    monkeypatch.setattr(journal, "urlopen", serve(routes, requested))
    monkeypatch.setattr("the_turkish_commons.sources.journal.time.sleep", lambda _s: None)
    capture_journal("turkeri", robots, tmp_path / "c", fetch_date="2026-12-23")
    assert f"{ROOT}/article/download/1/102" in requested
    assert f"{ROOT}/article/download/1/101" not in requested


def test_capture_needs_the_reviewed_robots_file(tmp_path: Path) -> None:
    other = tmp_path / "robots.txt"
    other.write_bytes(b"User-agent: *\nDisallow: /\n")
    with pytest.raises(ValueError, match=r"reviewed robots\.txt"):
        capture_journal("turkeri", other, tmp_path / "c", fetch_date="2026-12-23")


# -- reader -----------------------------------------------------------------------------------


def row(number: int, page: bytes, pdf: bytes | None) -> dict[str, Any]:
    return {
        "source_doc_id": str(number),
        "oai_identifier": f"oai:t:article/{number}",
        "url": f"{ROOT}/article/view/{number}",
        "fetch_date": "2026-12-23",
        "http_status": 200,
        "headers": [["Content-Type", "text/html; charset=utf-8"]],
        "html_base64": base64.b64encode(page).decode(),
        "pdf_url": f"{ROOT}/article/download/{number}/{number + 100}" if pdf else None,
        "pdf_status": 200 if pdf else None,
        "pdf_headers": [["Content-Type", "application/pdf"]] if pdf else None,
        "pdf_base64": base64.b64encode(pdf).decode() if pdf else None,
    }


def test_reader_keeps_good_articles_and_records_every_rejection(tmp_path: Path) -> None:
    raw = tmp_path / "raw"
    raw.mkdir()
    (raw / "robots.txt").write_bytes(ROBOTS)
    rows = [
        row(1, landing(), article_pdf()),
        row(
            2,
            landing(),
            article_pdf(
                "This work is licensed under Creative Commons "
                "Attribution-NonCommercial 4.0 License."
            ),
        ),
        row(3, landing(section="Book Review"), None),
        row(4, landing(), article_pdf("This article was translated using DeepL by the authors.")),
        row(5, landing(), b"<html>not a pdf</html>"),
    ]
    (raw / "a.jsonl").write_text("".join(json.dumps(item) + "\n" for item in rows))
    paths = tmp_path / "paths.txt"
    paths.write_text("a.jsonl\n")
    reader = JournalReader(raw, paths, PROFILES["turkeri"], "robots.txt", "2026-12-23")
    documents = list(reader.read_file("a.jsonl"))
    outcome = {
        doc.metadata["source_doc_id"]: (doc.metadata.get(REJECTION_KEY) or {}).get("reason")
        for doc in documents
    }
    assert outcome == {
        "1": None,
        "2": "pdf_license_conflict",
        "3": "article_type",
        "4": "ai_generated",
        "5": "not_pdf",
    }
    kept = documents[0]
    assert kept.metadata["source_id"] == "journal_turkeri"
    assert kept.metadata["attribution"] == (
        "Ayşe Yılmaz; Türkeri Dil ve Edebiyat Dergisi, https://doi.org/10.0000/turkeri.1"
    )
    assert kept.metadata["license"] == "CC-BY-4.0"
    assert kept.metadata["doc_type"] == "research_article"
    assert "alpha line" in kept.text and "%PDF" not in kept.text


def test_a_cc_by_sa_journal_keeps_its_own_license(tmp_path: Path) -> None:
    """ATED licenses its articles under CC BY-SA 4.0: only that mark passes, in page and PDF."""
    by_sa = "https://creativecommons.org/licenses/by-sa/4.0"
    profile = dataclasses.replace(PROFILES["ated"], host=HOST)
    raw = tmp_path / "raw"
    raw.mkdir()
    (raw / "robots.txt").write_bytes(ROBOTS)
    rows = [
        row(1, landing(rights=by_sa), article_pdf()),
        row(2, landing(rights=BY), article_pdf()),
        row(
            3,
            landing(rights=by_sa),
            article_pdf(
                "This work is licensed under Creative Commons "
                "Attribution-NonCommercial 4.0 License."
            ),
        ),
        row(
            4,
            landing(rights=by_sa),
            article_pdf(
                "This work is licensed under a Creative Commons Attribution 4.0 "
                "International License (CC BY 4.0)."
            ),
        ),
        row(
            5,
            landing(rights=by_sa),
            article_pdf(
                "This work is licensed under a Creative Commons Attribution-ShareAlike 4.0 "
                "International License."
            ),
        ),
    ]
    (raw / "a.jsonl").write_text("".join(json.dumps(item) + "\n" for item in rows))
    paths = tmp_path / "paths.txt"
    paths.write_text("a.jsonl\n")
    documents = list(
        JournalReader(raw, paths, profile, "robots.txt", "2026-12-26").read_file("a.jsonl")
    )
    outcome = {
        doc.metadata["source_doc_id"]: (doc.metadata.get(REJECTION_KEY) or {}).get("reason")
        for doc in documents
    }
    assert outcome == {
        "1": None,
        "2": "license_mismatch",
        "3": "pdf_license_conflict",
        "4": "pdf_license_conflict",  # CC BY 4.0 in the PDF: the article's license differs
        "5": None,
    }
    kept = documents[0]
    assert kept.metadata["source_id"] == "journal_ated"
    assert kept.metadata["license"] == "CC-BY-SA-4.0"
    assert kept.metadata["license_evidence"] == "https://www.ated.info.tr/index.php/ated/policies"
    assert kept.metadata["attribution"].endswith(
        "Araştırma Temelli Etkinlik Dergisi (ATED), https://doi.org/10.0000/turkeri.1"
    )


def test_ated_scope_starts_in_2021_under_cc_by_sa() -> None:
    by_sa = "https://creativecommons.org/licenses/by-sa/4.0"
    scope = PROFILES["ated"].scope
    record = parse_oai_page(oai_page([{"id": "oai:t:article/7", "dc": dc(7, rights=[by_sa])}]))[0][
        0
    ]
    assert oai_rejection(record, scope) is None
    older = dc(8, rights=[by_sa], date=["2020-12-30"])
    record = parse_oai_page(oai_page([{"id": "oai:t:article/8", "dc": older}]))[0][0]
    assert oai_rejection(record, scope) == "year_out_of_scope"
    record = parse_oai_page(oai_page([{"id": "oai:t:article/9", "dc": dc(9)}]))[0][0]
    assert oai_rejection(record, scope) == "oai_license"  # CC BY 4.0 only: not this source


def test_conflicting_accepted_signals_take_the_stricter_license(tmp_path: Path) -> None:
    """FSM: CC BY 4.0 on records and pages, CC BY-SA 4.0 in the site's license text. Either
    accepted mark passes the gates; documents carry CC BY-SA 4.0; NC still fails."""
    by_sa = "https://creativecommons.org/licenses/by-sa/4.0"
    profile = dataclasses.replace(PROFILES["fsm"], host=HOST)
    scope = profile.scope
    assert scope.document_license == "CC-BY-SA-4.0"
    assert scope.licenses == {"CC-BY-4.0", "CC-BY-SA-4.0"}
    for number, rights in ((1, [BY]), (2, [by_sa])):
        record = parse_oai_page(
            oai_page([{"id": f"oai:t:article/{number}", "dc": dc(number, rights=rights)}])
        )[0][0]
        assert oai_rejection(record, scope) is None
    nc = "https://creativecommons.org/licenses/by-nc/4.0"
    record = parse_oai_page(oai_page([{"id": "oai:t:article/3", "dc": dc(3, rights=[nc])}]))[0][0]
    assert oai_rejection(record, scope) == "oai_license"
    research = "Araştırmalar ve İncelemeler"
    raw = tmp_path / "raw"
    raw.mkdir()
    (raw / "robots.txt").write_bytes(ROBOTS)
    rows = [
        row(1, landing(rights=BY, section=research), article_pdf()),
        row(2, landing(rights=by_sa, section=research), article_pdf()),
        row(
            3,
            landing(rights=BY, section=research),
            article_pdf(
                "This work is licensed under a Creative Commons Attribution-ShareAlike 4.0 "
                "International License."
            ),
        ),
        row(
            4,
            landing(rights=BY, section=research),
            article_pdf(
                "This work is licensed under Creative Commons "
                "Attribution-NonCommercial 4.0 License."
            ),
        ),
        row(5, landing(rights=nc, section=research), article_pdf()),
    ]
    (raw / "a.jsonl").write_text("".join(json.dumps(item) + "\n" for item in rows))
    paths = tmp_path / "paths.txt"
    paths.write_text("a.jsonl\n")
    robots_ok = dataclasses.replace(profile, robots_sha256=hashlib.sha256(ROBOTS).hexdigest())
    documents = list(
        JournalReader(raw, paths, robots_ok, "robots.txt", "2026-12-28").read_file("a.jsonl")
    )
    outcome = {
        doc.metadata["source_doc_id"]: (doc.metadata.get(REJECTION_KEY) or {}).get("reason")
        for doc in documents
    }
    assert outcome == {
        "1": None,
        "2": None,
        "3": None,  # CC BY-SA in the PDF: the stricter of the journal's own two licenses
        "4": "pdf_license_conflict",
        "5": "license_mismatch",
    }
    assert {doc.metadata["license"] for doc in documents[:3]} == {"CC-BY-SA-4.0"}


def test_a_journal_without_the_rule_still_rejects_a_second_license() -> None:
    by_sa = "https://creativecommons.org/licenses/by-sa/4.0"
    page = (
        landing().decode().replace("</head>", f'<meta name="DC.Rights" content="{by_sa}"/></head>')
    )
    gate = page_rejection(article_page(page), Scope())
    assert gate is not None and gate[0] == "license_conflict"
    stricter = Scope(stricter_license="CC-BY-SA-4.0")
    assert page_rejection(article_page(page), stricter) is None


def test_every_journal_is_a_registered_source() -> None:
    for key, profile in PROFILES.items():
        spec = get_source(profile.source)
        assert spec.name == f"journal_{key}"
        assert spec.license_page is not None
        assert spec.license_page.evidence == profile.evidence
    assert "bilgi_dunyasi" not in PROFILES  # left out: bot check on its PDFs


def test_every_journal_has_a_card_entry_with_its_name() -> None:
    from the_turkish_commons.card import SOURCES as CARD

    for profile in PROFILES.values():
        if profile.source_id == "zemin":
            continue  # the existing source; its full text waits for the next full release
        assert CARD[profile.source_id].name == profile.name
        assert CARD[profile.source_id].home == f"https://{profile.host}"
        assert CARD[profile.source_id].license_id == profile.scope.document_license


def test_tead_capture_reads_volume_pages_and_the_turkish_pdf(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    profile = PROFILES["tead"]
    html_robots = b"<!DOCTYPE html><html><body>Not found</body></html>"
    robots = tmp_path / "robots.txt"
    robots.write_bytes(html_robots)
    monkeypatch.setitem(
        journal.PROFILES,
        "tead",
        journal.JournalProfile(
            **{
                **{name: getattr(profile, name) for name in profile.__dataclass_fields__},
                "robots_sha256": hashlib.sha256(html_robots).hexdigest(),
            }
        ),
    )
    root = "https://tea-der.com"
    page = (
        landing()
        .replace(
            b"</main>",
            b'<a href="/download_alt/9/sample-article(tr).pdf">PDF</a>'
            b'<a href="/download_alt/9/sample-article(en).pdf">PDF</a></main>',
        )
        .replace(b'content="tr"', b'content="english"')
    )
    routes = {
        f"{root}/archive": (200, b'<a href="/volume-1/issue-1">1</a>', "text/html"),
        f"{root}/volume-1/issue-1": (
            200,
            b'<a href="/article/sample-article-77">A</a>',
            "text/html",
        ),
        f"{root}/article/sample-article-77": (200, page, "text/html"),
        f"{root}/download_alt/9/sample-article(tr).pdf": (200, article_pdf(), "application/pdf"),
    }
    requested: list[str] = []
    monkeypatch.setattr(journal, "urlopen", serve(routes, requested))
    monkeypatch.setattr("the_turkish_commons.sources.journal.time.sleep", lambda _s: None)
    result = capture_journal("tead", robots, tmp_path / "tead", fetch_date="2026-12-23")
    assert result["articles"] == 1
    assert requested[-1] == f"{root}/download_alt/9/sample-article(tr).pdf"
    with gzip.open(tmp_path / "tead" / "articles.jsonl.gz", "rb") as handle:
        captured = orjson.loads(handle.readline())
    assert captured["source_doc_id"] == "77"
    raw = tmp_path / "raw"
    raw.mkdir()
    (raw / "robots.txt").write_bytes(html_robots)
    (raw / "a.jsonl").write_text(json.dumps(captured) + "\n")
    (tmp_path / "paths.txt").write_text("a.jsonl\n")
    reader = JournalReader(
        raw, tmp_path / "paths.txt", journal.PROFILES["tead"], "robots.txt", "2026-12-23"
    )
    (document,) = reader.read_file("a.jsonl")
    # the page's "english" tag is the site's interface language, not the article's
    assert REJECTION_KEY not in document.metadata
    assert document.metadata["source_id"] == "journal_tead"
