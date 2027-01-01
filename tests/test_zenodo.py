"""Zenodo: record gates, the record list, capture and the PDF reader (all synthetic)."""

from __future__ import annotations

import base64
import gzip
import hashlib
import json
from pathlib import Path
from typing import Any

import orjson
import pytest

from pdf_fixtures import make_pdf
from the_turkish_commons.core.zenodo import (
    attribution,
    export_url,
    file_url,
    parse_record,
    record_rejection,
    record_url,
)
from the_turkish_commons.dt.steps import REJECTION_KEY
from the_turkish_commons.sources import zenodo
from the_turkish_commons.sources.registry import get_source
from the_turkish_commons.sources.zenodo import (
    ROBOTS_SHA256,
    ZenodoBlocked,
    ZenodoReader,
    capture_zenodo,
    read_record_list,
)

ROBOTS = (
    b"User-agent: *\nDisallow: /search\nDisallow: /api\nDisallow: /administration\n"
    b"Disallow: /account\nDisallow: /uploads\nDisallow: /me\nDisallow: /login\n"
    b"Disallow: /logout\nDisallow: /records/*/preview\nAllow: /api/records/*/files\n"
    b"Disallow: /api/records/*/files-archive\nCrawl-delay: 10\n"
)
"""zenodo.org/robots.txt as reviewed (its SHA-256 is pinned in the source)."""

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


def record(
    record_id: str = "101",
    *,
    rights: tuple[str, ...] = ("cc-by-4.0",),
    resource: str = "publication-article",
    languages: tuple[str, ...] = ("tur",),
    files: tuple[str, ...] = ("makale.pdf",),
    public: bool = True,
    creators: tuple[str, ...] = ("Yılmaz, Ayşe",),
) -> bytes:
    data: dict[str, Any] = {
        "id": record_id,
        "access": {
            "record": "public",
            "files": "public" if public else "restricted",
            "embargo": {"active": False},
        },
        "files": {"entries": {name: {"key": name} for name in files}},
        "pids": {"doi": {"identifier": f"10.5281/zenodo.{record_id}"}},
        "metadata": {
            "title": "Örnek  Makale",
            "resource_type": {"id": resource},
            "rights": [{"id": value} for value in rights],
            "languages": [{"id": value} for value in languages],
            "creators": [{"person_or_org": {"name": name}} for name in creators],
        },
    }
    return json.dumps(data).encode()


# -- core.zenodo ------------------------------------------------------------------------------


def test_robots_fixture_is_the_reviewed_file() -> None:
    assert hashlib.sha256(ROBOTS).hexdigest() == ROBOTS_SHA256


def test_parse_record_reads_the_facts() -> None:
    facts = parse_record(record())
    assert facts.id == "101"
    assert facts.title == "Örnek Makale"
    assert facts.license == "CC-BY-4.0"
    assert facts.doc_type == "research_article"
    assert facts.pdf_keys == ("makale.pdf",)
    assert facts.public
    assert attribution(facts) == "Yılmaz, Ayşe; Örnek Makale, https://doi.org/10.5281/zenodo.101"
    with pytest.raises(ValueError):
        parse_record(b"<html>")


@pytest.mark.parametrize(
    ("kwargs", "file_key", "reason"),
    [
        ({}, None, None),
        ({"rights": ("cc-zero",)}, None, None),
        ({"resource": "publication-book"}, None, None),
        ({"resource": "publication-dissertation"}, None, None),
        ({"rights": ("cc-by-nc-4.0",)}, None, "license"),
        ({"rights": ("cc-by-4.0", "cc-by-sa-4.0")}, None, "license"),
        ({"rights": ("mit",)}, None, "license"),
        ({"resource": "dataset"}, None, "resource_type"),
        ({"resource": "publication-softwaredocumentation"}, None, "resource_type"),
        ({"languages": ("eng",)}, None, "language"),
        ({"languages": ()}, None, None),
        ({"public": False}, None, "not_open"),
        ({"creators": ()}, None, "author_attribution_missing"),
        ({"files": ()}, None, "pdf_missing"),
        ({"files": ("a.pdf", "b.pdf")}, None, "several_pdfs"),
        ({"files": ("a.pdf", "b.pdf")}, "b.pdf", None),
        ({"files": ("a.pdf",)}, "c.pdf", "pdf_missing"),
    ],
)
def test_record_rejection(kwargs: dict[str, Any], file_key: str | None, reason: str | None) -> None:
    gate = record_rejection(parse_record(record(**kwargs)), "101", file_key)
    assert (gate[0] if gate else None) == reason


def test_a_record_with_another_id_is_rejected() -> None:
    assert record_rejection(parse_record(record("102")), "101") == ("record_id_mismatch", "102")


def test_read_record_list(tmp_path: Path) -> None:
    path = tmp_path / "records.txt"
    path.write_text("# reviewed list\n101\n\n102\tb.pdf\n", encoding="utf-8")
    listed = read_record_list(path)
    assert [(item.id, item.file_key) for item in listed] == [("101", None), ("102", "b.pdf")]
    path.write_text("101\n101\n", encoding="utf-8")
    with pytest.raises(ValueError, match="twice"):
        read_record_list(path)
    path.write_text("zenodo.org/records/1\n", encoding="utf-8")
    with pytest.raises(ValueError, match="not a Zenodo record ID"):
        read_record_list(path)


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


@pytest.fixture
def robots(tmp_path: Path) -> Path:
    path = tmp_path / "robots.txt"
    path.write_bytes(ROBOTS)
    return path


@pytest.fixture
def records_file(tmp_path: Path) -> Path:
    path = tmp_path / "records.txt"
    path.write_text("101\n102\n", encoding="utf-8")
    return path


def routes() -> dict[str, tuple[int, bytes, str]]:
    return {
        export_url("101"): (200, record("101"), "application/json"),
        export_url("102"): (200, record("102", rights=("cc-by-nc-4.0",)), "application/json"),
        file_url("101", "makale.pdf"): (200, article_pdf(), "application/octet-stream"),
    }


def test_capture_gates_resumes_and_uses_no_api(
    tmp_path: Path, robots: Path, records_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    requested: list[str] = []
    monkeypatch.setattr(zenodo, "urlopen", serve(routes(), requested))
    monkeypatch.setattr("the_turkish_commons.sources.zenodo.time.sleep", lambda _s: None)
    output = tmp_path / "capture"
    result = capture_zenodo(records_file, robots, output, fetch_date="2026-12-28")
    assert result == {"records": 2, "this_run": {"in_scope": 1, "license": 1}, "captured": 2}
    assert not any("/api/" in url for url in requested)
    assert file_url("102", "makale.pdf") not in requested  # out of scope: no PDF request
    with gzip.open(output / "articles.jsonl.gz", "rb") as handle:
        rows = [orjson.loads(line) for line in handle]
    assert [row["source_doc_id"] for row in rows] == ["101", "102"]
    assert base64.b64decode(rows[0]["pdf_base64"]).startswith(b"%PDF-")
    assert rows[1]["pdf_base64"] is None
    requested.clear()
    again = capture_zenodo(records_file, robots, output, fetch_date="2026-12-28", resume=True)
    assert again["captured"] == 2 and requested == []
    with pytest.raises(FileExistsError):
        capture_zenodo(records_file, robots, output, fetch_date="2026-12-28")


def test_capture_stops_on_a_block(
    tmp_path: Path, robots: Path, records_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    blocked = routes()
    blocked[export_url("101")] = (200, b"<html>unusual traffic</html>", "text/html")
    monkeypatch.setattr(zenodo, "urlopen", serve(blocked, []))
    monkeypatch.setattr("the_turkish_commons.sources.zenodo.time.sleep", lambda _s: None)
    with pytest.raises(ZenodoBlocked):
        capture_zenodo(records_file, robots, tmp_path / "c", fetch_date="2026-12-28")
    assert (tmp_path / "c" / "blocked.json").exists()


def test_capture_needs_the_reviewed_robots_file(tmp_path: Path, records_file: Path) -> None:
    other = tmp_path / "other.txt"
    other.write_bytes(b"User-agent: *\nDisallow:\n")
    with pytest.raises(ValueError, match=r"reviewed robots\.txt"):
        capture_zenodo(records_file, other, tmp_path / "c", fetch_date="2026-12-28")


# -- reader -----------------------------------------------------------------------------------


def row(
    record_id: str, payload: bytes, pdf: bytes | None, key: str = "makale.pdf"
) -> dict[str, Any]:
    return {
        "source_doc_id": record_id,
        "url": record_url(record_id),
        "fetch_date": "2026-12-28",
        "record_status": 200,
        "record_base64": base64.b64encode(payload).decode(),
        "file_key": key if pdf else None,
        "pdf_url": file_url(record_id, key) if pdf else None,
        "pdf_status": 200 if pdf else None,
        "pdf_base64": base64.b64encode(pdf).decode() if pdf else None,
    }


def read(tmp_path: Path, rows: list[dict[str, Any]]) -> list[Any]:
    raw = tmp_path / "raw"
    raw.mkdir()
    (raw / "robots.txt").write_bytes(ROBOTS)
    (raw / "a.jsonl").write_text("".join(json.dumps(item) + "\n" for item in rows))
    paths = tmp_path / "paths.txt"
    paths.write_text("a.jsonl\n")
    return list(ZenodoReader(raw, paths, "robots.txt", "2026-12-28").read_file("a.jsonl"))


def test_reader_keeps_good_records_and_records_every_rejection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(zenodo, "REVIEWED_OUT", {"106": "review note"})
    nc = "This work is licensed under Creative Commons Attribution-NonCommercial 4.0 License."
    rows = [
        row("101", record("101"), article_pdf()),
        row("102", record("102"), article_pdf(nc)),
        row("103", record("103", rights=("cc-by-nc-4.0",)), None),
        row("104", record("104"), article_pdf("Copyright 2026. All rights reserved.")),
        row("105", record("105", rights=("cc-zero",), resource="publication-book"), article_pdf()),
        row("106", record("106"), article_pdf()),
        row("107", record("107"), b"<html>not a pdf</html>"),
    ]
    documents = read(tmp_path, rows)
    outcome = {
        doc.metadata["source_doc_id"]: (doc.metadata.get(REJECTION_KEY) or {}).get("reason")
        for doc in documents
    }
    assert outcome == {
        "101": None,
        "102": "pdf_license_conflict",
        "103": "license",
        "104": "pdf_license_conflict",
        "105": None,
        "106": "reviewed_out",
        "107": "not_pdf",
    }
    kept = documents[0]
    payload = record("101")
    assert kept.metadata["source_id"] == "zenodo_tr"
    assert kept.metadata["license"] == "CC-BY-4.0"
    assert kept.metadata["license_evidence"] == "https://zenodo.org/records/101"
    assert kept.metadata["license_snapshot_sha256"] == hashlib.sha256(payload).hexdigest()
    assert kept.metadata["attribution"] == (
        "Yılmaz, Ayşe; Örnek Makale, https://doi.org/10.5281/zenodo.101"
    )
    assert kept.metadata["doc_type"] == "research_article"
    assert "alpha line" in kept.text and "%PDF" not in kept.text
    book = documents[4]
    assert book.metadata["license"] == "CC0-1.0" and book.metadata["doc_type"] == "book"


def test_reader_refuses_a_pdf_from_another_address(tmp_path: Path) -> None:
    forged = row("101", record("101"), article_pdf())
    forged["pdf_url"] = "https://example.org/makale.pdf"
    document = read(tmp_path, [forged])[0]
    assert document.metadata[REJECTION_KEY]["reason"] == "pdf_missing"


def test_zenodo_is_a_registered_source_with_a_card_entry() -> None:
    from the_turkish_commons.card import SOURCES as CARD

    spec = get_source("zenodo")
    assert spec.source_id({"robots_file": "robots.txt"}) == "zenodo_tr"
    assert spec.license_page is None  # each record is its own license evidence
    assert CARD["zenodo_tr"].home == "https://zenodo.org"


# -- second list (v0.2.5) -------------------------------------------------------------------


def read_as(tmp_path: Path, rows: list[dict[str, Any]], source_id: str) -> list[Any]:
    raw = tmp_path / "raw"
    raw.mkdir()
    (raw / "robots.txt").write_bytes(ROBOTS)
    (raw / "a.jsonl").write_text("".join(json.dumps(item) + "\n" for item in rows))
    paths = tmp_path / "paths.txt"
    paths.write_text("a.jsonl\n")
    reader = ZenodoReader(raw, paths, "robots.txt", "2026-12-29", source_id=source_id)
    return list(reader.read_file("a.jsonl"))


def test_each_record_list_is_a_source_of_its_own() -> None:
    from the_turkish_commons.card import SOURCES as CARD

    spec = get_source("zenodo")
    options = {"robots_file": "robots.txt", "source_id": "zenodo_tr_2"}
    spec.check_options(options)
    assert spec.source_id(options) == "zenodo_tr_2"
    assert spec.source_id({"robots_file": "robots.txt"}) == "zenodo_tr"
    with pytest.raises(ValueError, match="source_id"):
        spec.source_id({"robots_file": "robots.txt", "source_id": "zenodo_other"})
    assert set(zenodo.SOURCE_IDS) <= set(CARD)
    assert "CC-BY-SA-4.0" in CARD["zenodo_tr_2"].other_license_ids
    third = {"robots_file": "robots.txt", "source_id": "zenodo_tr_3"}
    spec.check_options(third)
    assert spec.source_id(third) == "zenodo_tr_3"
    assert "CC-BY-SA-4.0" in CARD["zenodo_tr_3"].other_license_ids


def test_reader_refuses_an_unknown_source_id(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="source_id"):
        read_as(tmp_path, [], "zenodo_other")


def test_second_list_documents_carry_their_source(tmp_path: Path) -> None:
    (tmp_path / "second").mkdir()
    rows = [row("101", record("101"), article_pdf())]
    kept = read_as(tmp_path / "second", rows, "zenodo_tr_2")[0]
    assert REJECTION_KEY not in kept.metadata
    assert kept.metadata["source_id"] == "zenodo_tr_2"
    assert kept.id != read(tmp_path, rows)[0].id


SA = "This work is licensed under a Creative Commons Attribution-ShareAlike 4.0 License."
NC_SA = (
    "This work is licensed under a Creative Commons Attribution-NonCommercial-ShareAlike 4.0 "
    "License."
)


def test_second_list_takes_the_stricter_license(tmp_path: Path) -> None:
    rows = [
        row("201", record("201"), article_pdf(SA)),
        row("202", record("202"), article_pdf(NC_SA)),
        row("203", record("203"), article_pdf(SA + " All rights reserved.")),
        row("204", record("204", rights=("cc-by-3.0",)), article_pdf(SA)),
        row("205", record("205", rights=("cc-by-sa-4.0",)), article_pdf(SA)),
    ]
    documents = read_as(tmp_path, rows, "zenodo_tr_2")
    outcome = {
        doc.metadata["source_doc_id"]: (
            (doc.metadata.get(REJECTION_KEY) or {}).get("reason"),
            doc.metadata["license"],
        )
        for doc in documents
    }
    assert outcome["201"] == (None, "CC-BY-SA-4.0")
    assert outcome["202"][0] == "pdf_license_conflict"
    assert outcome["203"][0] == "pdf_license_conflict"
    assert outcome["204"][0] == "pdf_license_conflict"  # only CC BY 4.0 records
    assert outcome["205"] == (None, "CC-BY-SA-4.0")


def test_third_list_takes_the_stricter_license_and_its_own_ids(tmp_path: Path) -> None:
    rows = [
        row("301", record("301"), article_pdf(SA)),
        row("302", record("302"), article_pdf(NC_SA)),
    ]
    (tmp_path / "third").mkdir()
    kept, rejected = read_as(tmp_path / "third", rows, "zenodo_tr_3")
    assert kept.metadata["source_id"] == "zenodo_tr_3"
    assert kept.metadata["license"] == "CC-BY-SA-4.0"
    assert REJECTION_KEY not in kept.metadata
    assert rejected.metadata[REJECTION_KEY]["reason"] == "pdf_license_conflict"
    (tmp_path / "second").mkdir()
    second = read_as(tmp_path / "second", rows[:1], "zenodo_tr_2")[0]
    assert kept.id != second.id


def test_first_list_keeps_the_rule_it_was_built_with(tmp_path: Path) -> None:
    document = read(tmp_path, [row("201", record("201"), article_pdf(SA))])[0]
    assert document.metadata[REJECTION_KEY]["reason"] == "pdf_license_conflict"


def test_the_reviewed_lists_parse_and_do_not_overlap() -> None:
    configs = Path(__file__).resolve().parents[1] / "configs"
    first = {item.id for item in read_record_list(configs / "zenodo-records-v0.2.4.txt")}
    second = read_record_list(configs / "zenodo-records-v0.2.5.txt")
    assert len(second) == 1030
    assert not first & {item.id for item in second}
    third = read_record_list(configs / "zenodo-records-v0.2.6.txt")
    assert len(third) == 11318
    assert not (first | {item.id for item in second}) & {item.id for item in third}


def test_a_zenodo_thesis_is_a_thesis() -> None:
    facts = parse_record(record(resource="publication-dissertation"))
    assert facts.doc_type == "thesis"
