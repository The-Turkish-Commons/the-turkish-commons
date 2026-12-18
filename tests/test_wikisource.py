"""Turkish Wikisource: work rules, scanned pages, the dump reader and a run, on invented pages."""

from __future__ import annotations

import bz2
import hashlib
import json
import logging
import os
from pathlib import Path
from typing import Any

import mwparserfromhell
import pyarrow.parquet as pq
import pytest
from datatrove.data import Document

from synthetic import read_jsonl_gz
from the_turkish_commons.config import parse_config
from the_turkish_commons.core.ids import document_id
from the_turkish_commons.core.wiki_extract import extract_article, to_markdown
from the_turkish_commons.core.wikisource import (
    ALL_WORKS_OF,
    FIRST_LATIN_YEAR,
    WIKISOURCE_OPTIONS,
    WORKS,
    Edition,
    Exclusion,
    Header,
    TransclusionError,
    Work,
    exclusion,
    expand_pages,
    header,
    is_contents_page,
    is_front_matter,
    later_edition,
    page_body,
    public_domain_until,
    referenced_indexes,
    selected_work,
    tag_pages_as_tags,
    term_start,
    transcluded_text,
)
from the_turkish_commons.dt.steps import REJECTION_KEY
from the_turkish_commons.runner import run_source
from the_turkish_commons.sources.registry import SourceInputs
from the_turkish_commons.sources.wikisource import SOURCE, CirrusWikisourceReader, page_url

DUMP = "trwikisource_content-20261213-00000.json.bz2"
MODIFIED = 1_797_242_400  # 2026-12-14T10:00:00Z


# --- rules --------------------------------------------------------------------------------


def test_reviewed_list_meets_the_policy() -> None:
    entries = [*WORKS, *ALL_WORKS_OF]
    assert len(WORKS) == 9 and len(ALL_WORKS_OF) == 2
    for work in entries:
        assert work.died <= public_domain_until(2026) == 1955, work
        assert work.first_published >= FIRST_LATIN_YEAR, work
        assert work.born < work.first_published <= max(work.died, work.first_published), work
        assert work.evidence, work
        assert term_start(work) <= public_domain_until(2026), work
        assert work.edition is None or work.edition.year >= work.first_published, work
    titles = [work.title for work in WORKS]
    assert len(set(titles)) == len(titles) and all(titles)
    assert all("/" not in title for title in titles)
    assert all(work.title == "" for work in ALL_WORKS_OF)


def test_header() -> None:
    assert header(
        "{{eser başlığı\n|başlık= Gün Olur\n|yazar= [[Kişi:Orhan Veli Kanık|Orhan Veli]]\n}}\nŞiir"
    ) == Header("Orhan Veli Kanık", None)
    assert header("{{Şablon:Eser_başlığı|eser sahibi=Sabahattin Ali|çevirmen=}}") == Header(
        "Sabahattin Ali", None
    )
    assert header("{{Eser başlığı|esersahibi=Jean de La Fontaine|çeviren=[[Kişi:A B|A]]}}") == (
        Header("Jean de La Fontaine", "A B")
    )
    assert header("{{Orta|Başlıksız sayfa}}") == Header(None, None)
    # {{eser}} heads most short works, Orhan Veli Kanık's poems among them.
    assert header(
        "{{eser\n| önceki=\n| sonraki=\n| başlık= Gün Olur\n| bölüm= \n"
        "| yazar= Orhan Veli Kanık\n| notlar=\n}}\n\n{{orta|<poem>\nGün olur\n</poem>}}"
    ) == Header("Orhan Veli Kanık", None)
    assert header("{{Eser|başlık=Fabl|yazar=Orhan Veli Kanık|bağsızçevirmen=Biri}}") == Header(
        "Orhan Veli Kanık", "Biri"
    )


def test_selection_and_exclusion() -> None:
    madonna = selected_work("Kürk Mantolu Madonna/Bölüm 2", None)
    assert madonna is not None and madonna.author == "Sabahattin Ali"
    assert selected_work("Kürk Mantolu Madonnalar", None) is None
    poet = selected_work("Gün Olur", "Orhan Veli Kanık")
    assert poet is not None and poet.died == 1950
    assert selected_work("Gün Olur", "Orhan Veli") is None
    assert exclusion(None, Header(None, None), 2026) == Exclusion("not_selected", None)
    assert exclusion(poet, Header("Orhan Veli Kanık", "X"), 2026) == Exclusion("translation", "X")
    assert exclusion(poet, Header("Orhan Veli Kanık", None), 2026) is None
    assert exclusion(poet, Header("Orhan Veli Kanık", None), 2020) == Exclusion(
        "not_public_domain", "Orhan Veli Kanık"
    )


def test_a_scan_on_a_page_of_an_author_listed_with_all_works_is_held() -> None:
    poet = selected_work("Bayrak", "Orhan Veli Kanık")
    assert poet is not None and poet.title == ""
    assert exclusion(poet, Header("Orhan Veli Kanık", None), 2026, {"Dergi.pdf"}) == Exclusion(
        "scan_not_reviewed", "Dergi.pdf"
    )
    assert exclusion(poet, Header("Orhan Veli Kanık", None), 2026, ()) is None  # typed in
    # A work reviewed by title vouches for its scan.
    madonna = selected_work("Kürk Mantolu Madonna", None)
    assert exclusion(madonna, Header("Sabahattin Ali", None), 2026, {"Kürk.djvu"}) is None


def test_a_work_published_after_the_authors_death_counts_from_publication() -> None:
    # FSEK 27/2 counts from the death, article 26 not before publication: the later year.
    posthumous = Work("Son Kitap", "Bir Yazar", 1900, 1950, 1956, "Test")
    assert term_start(posthumous) == 1956
    assert exclusion(posthumous, Header("Bir Yazar", None), 2026) == Exclusion(
        "not_public_domain", "Bir Yazar"
    )
    assert exclusion(posthumous, Header("Bir Yazar", None), 2027) is None


def test_a_work_from_a_later_edition_is_held() -> None:
    semai = selected_work("İstanbul'da Semai Kahveleri ve Meydan Şairleri", None)
    assert semai is not None
    assert later_edition(semai) == Edition(2007, "Merkez Kitapçılık")
    assert exclusion(semai, Header("Osman Cemal Kaygılı", None), 2026) == Exclusion(
        "later_edition", "Merkez Kitapçılık, 2007"
    )
    # On the list, it is the only work whose scan is a later edition.
    held = [work.title for work in WORKS if later_edition(work) is not None]
    assert held == ["İstanbul'da Semai Kahveleri ve Meydan Şairleri"]
    # A first edition printed after the author's death is the author's text.
    karabekir = selected_work("İstiklâl Harbimizin Esasları", None)
    assert karabekir is not None and karabekir.edition == Edition(1951, "Sinan Yayınları")
    assert karabekir.died < karabekir.edition.year == karabekir.first_published
    assert later_edition(karabekir) is None

    def work(edition: int) -> Work:
        return Work("Eser", "Yazar", 1900, 1950, 1940, "Test", Edition(edition, "Yayınevi"))

    assert later_edition(work(1940)) is None  # the first edition
    assert later_edition(work(1948)) is None  # a later edition in the author's lifetime
    assert later_edition(work(1950)) is None  # printed in the year of the author's death
    assert later_edition(work(1951)) == Edition(1951, "Yayınevi")
    assert later_edition(Work("Eser", "Yazar", 1900, 1950, 1940, "Test")) is None  # no scan


SCANS = {
    "Kitap.pdf/1": '<noinclude><pagequality level="3" />Üst bilgi</noinclude>Kapak sayfası.',
    "Kitap.pdf/2": (
        "<noinclude>{{üst|12}}</noinclude>Birinci paragraf burada.\n\n"
        '<section begin="iki" />İkinci bölüm başlar.<noinclude>{{alt}}</noinclude>'
    ),
    "Kitap.pdf/3": 'İkinci bölüm sürer.<section end="iki" />\n\nÜçüncü bölüm.',
}


def available(index: str) -> list[int]:
    return sorted(int(title.rsplit("/", 1)[1]) for title in SCANS if title.startswith(index))


def tag(wikitext: str) -> Any:
    return mwparserfromhell.parse(wikitext).filter_tags()[0]


def test_page_body() -> None:
    assert page_body(SCANS["Kitap.pdf/1"]) == "Kapak sayfası."
    assert page_body(SCANS["Kitap.pdf/2"]).endswith("İkinci bölüm başlar.")


def test_transcluded_text() -> None:
    assert transcluded_text(tag('<pages index="Kitap.pdf" from=1 to=2 />'), SCANS, available) == (
        "Kapak sayfası.\n\nBirinci paragraf burada.\n\nİkinci bölüm başlar."
    )
    assert transcluded_text(tag('<pages index="Kitap.pdf" />'), SCANS, available).count("\n\n") == 4
    # Pages are numbered from 1: a range from 0 starts at page 1.
    assert transcluded_text(tag('<pages index="Kitap.pdf" from=0 to=1 />'), SCANS, available) == (
        "Kapak sayfası."
    )
    assert (
        transcluded_text(tag("<pages index=Kitap.pdf include=1,3 />"), SCANS, available)
        == "Kapak sayfası.\n\nİkinci bölüm sürer.\n\nÜçüncü bölüm."
    )
    assert (
        transcluded_text(tag("<pages index=Kitap.pdf from=1 to=3 exclude=2 />"), SCANS, available)
        == "Kapak sayfası.\n\nİkinci bölüm sürer.\n\nÜçüncü bölüm."
    )
    assert (
        transcluded_text(
            tag("<pages index=Kitap.pdf from=2 to=3 fromsection=iki tosection=iki />"),
            SCANS,
            available,
        )
        == "İkinci bölüm başlar.\n\nİkinci bölüm sürer."
    )


@pytest.mark.parametrize(
    ("wikitext", "reason"),
    [
        ("<pages index=Kitap.pdf from=3 to=4 />", "missing_page"),
        ("<pages index=Yok.pdf />", "missing_page"),
        ("<pages from=1 to=2 />", "no_index"),
        ("<pages index=Kitap.pdf from=bir to=2 />", "bad_page_list"),
        ("<pages index=Kitap.pdf include=1-x />", "bad_page_list"),
        ("<pages index=Kitap.pdf from=1 to=1 onlysection=yok />", "section_not_found"),
    ],
)
def test_transclusion_errors(wikitext: str, reason: str) -> None:
    with pytest.raises(TransclusionError) as error:
        transcluded_text(tag(wikitext), SCANS, available)
    assert error.value.reason == reason


def test_expand_pages() -> None:
    source = '{{Eser başlığı|yazar=X}}\n<pages index="kitap.pdf" from=1 to=1 />\n{{Eser son}}'
    assert referenced_indexes(source) == {"Kitap.pdf"}
    assert referenced_indexes("Düz metin.") == set()
    expanded = expand_pages(source, SCANS, available)
    assert "\n\nKapak sayfası.\n\n" in expanded and "<pages" not in expanded
    assert expand_pages("Düz metin.", SCANS, available) == "Düz metin."


def test_the_parser_function_form_is_read_as_the_tag() -> None:
    source = (
        "{{eser|başlık=Ahmetler|yazar=Orhan Veli Kanık}}\n"
        '{{#tag:pages||index="Ahmetler.png" \n |from= Ahmetler.png\n |to= Ahmetler.png\n}}'
    )
    assert tag_pages_as_tags(source) == (
        "{{eser|başlık=Ahmetler|yazar=Orhan Veli Kanık}}\n"
        '<pages index="Ahmetler.png" from="Ahmetler.png" to="Ahmetler.png" />'
    )
    assert referenced_indexes(source) == {"Ahmetler.png"}
    numbered = "{{ #Tag:Pages | | index=kitap.pdf|from=1|to=1}}"
    assert referenced_indexes(numbered) == {"Kitap.pdf"}
    assert expand_pages(numbered, SCANS, available).strip() == "Kapak sayfası."
    assert tag_pages_as_tags("{{#tag:poem|Bir dize}}") == "{{#tag:poem|Bir dize}}"


# --- reader -------------------------------------------------------------------------------


def page(page_id: int, title: str, source_text: str, text: str, **extra: Any) -> dict[str, Any]:
    return {
        "page_id": page_id,
        "title": title,
        "namespace": 0,
        "namespace_text": "",
        "content_model": "wikitext",
        "page_type": "primary",
        "version": 5000 + page_id,
        "template": [],
        "text": text,
        "source_text": source_text,
        **extra,
    }


def scan(page_id: int, title: str, source_text: str) -> dict[str, Any]:
    return page(
        page_id,
        title,
        source_text,
        "",
        namespace=250,
        namespace_text="Sayfa",
        content_model="proofread-page",
    )


HEADER = "{{Eser başlığı\n|başlık= Kürk Mantolu Madonna\n|eser sahibi= Sabahattin Ali\n}}\n"
FOOTER = "\n{{Eser son|telif={{KM-Türkiye}}}}\n"
NOVEL_SOURCE = HEADER + '<pages index="Roman.pdf" from=2 to=3 />' + FOOTER
NOVEL_TEXT = (
    "Kürk Mantolu Madonna Sabahattin Ali "
    "Bir sabah erkenden yola çıktım ve uzun süre yürüdüm. "
    "Akşam olunca küçük bir hana vardım. "
    "Handa yaşlı bir adam oturuyordu ve bana gülümsedi. "
    "Bu eser kamu malıdır."
)
POEM_SOURCE = (
    "{{eser başlığı\n|başlık= Gün Olur\n|yazar= [[Kişi:Orhan Veli Kanık|Orhan Veli]]\n}}\n\n"
    "{{orta|<poem>\nBir gün olur sabah erkenden,\nDenize doğru yürürüm.\n\n"
    "Martılar uçar başımın üstünde;\n</poem>}}\n" + FOOTER
)
POEM_TEXT = (
    "Gün Olur Orhan Veli Bir gün olur sabah erkenden, Denize doğru yürürüm. "
    "Martılar uçar başımın üstünde; Bu eser kamu malıdır."
)

ESER_POEM_SOURCE = (
    "{{eser\n| önceki=\n| sonraki=\n| başlık= Galata Köprüsü\n| bölüm= \n"
    "| yazar= Orhan Veli Kanık\n| notlar=\n}}\n\n"
    "{{orta|<poem>\nDikilir Köprü üzerine,\nKeyifle seyrederim hepinizi.\n</poem>}}\n" + FOOTER
)
ESER_POEM_TEXT = (
    "Galata Köprüsü Orhan Veli Kanık Dikilir Köprü üzerine, Keyifle seyrederim hepinizi. "
    "Bu eser kamu malıdır."
)
SEMAI = "İstanbul'da Semai Kahveleri ve Meydan Şairleri"
MAGAZINE_POEM_SOURCE = (
    "{{eser\n| başlık= Bayrak\n| yazar= Orhan Veli Kanık\n}}\n"
    '<pages index="Dergi.pdf" from=1 to=1 />\n'
)

PAGES = [
    page(1, "Kürk Mantolu Madonna", NOVEL_SOURCE, NOVEL_TEXT),
    scan(2, "Roman.pdf/1", "Kapak."),
    scan(
        3,
        "Roman.pdf/2",
        "<noinclude>{{üst|5}}</noinclude>Bir sabah erkenden yola çıktım ve uzun süre yürüdüm.\n\n"
        "Akşam olunca küçük bir hana vardım.<noinclude>{{alt}}</noinclude>",
    ),
    scan(4, "Roman.pdf/3", "Handa yaşlı bir adam oturuyordu ve bana gülümsedi."),
    page(
        5,
        "Kürk Mantolu Madonna/Ek",
        "Romanın sonuna eklenmiş kısa bir not.\n",
        "Romanın sonuna eklenmiş kısa bir not.",
    ),
    page(6, "Gün Olur", POEM_SOURCE, POEM_TEXT),
    page(
        7,
        "Masallar",
        "{{Eser başlığı|yazar=Orhan Veli Kanık|çevirmen=Orhan Veli Kanık}}\nTilki ile karga.\n",
        "Tilki ile karga.",
    ),
    page(
        8, "Aşk-ı Memnu", "{{Eser başlığı|yazar=Halit Ziya Uşaklıgil}}\nBir roman.\n", "Bir roman."
    ),
    page(
        9,
        "Geometri",
        "{{Eser başlığı|yazar=Mustafa Kemal Atatürk}}\n<pages index=Geometri.pdf from=1 to=2 />",
        "Geometri kitabı.",
    ),
    scan(10, "Geometri.pdf/1", "Birinci sayfa."),
    scan(11, "Başka.pdf/1", "Seçilmemiş bir kitabın sayfası."),
    page(12, "Eski Ad", "#YÖNLENDİRME [[Gün Olur]]", "", page_type="redirect"),
    page(13, "Orhan Veli Kanık", "Bir yazar sayfası.", "", namespace=102, namespace_text="Kişi"),
    page(14, "Galata Köprüsü", ESER_POEM_SOURCE, ESER_POEM_TEXT),
    page(
        15,
        SEMAI,
        "{{Eser başlığı|yazar=Osman Cemal Kaygılı}}\nKahvede saz şairleri vardı.\n",
        "Kahvede saz şairleri vardı.",
    ),
    page(16, "Bayrak", MAGAZINE_POEM_SOURCE, "Bayrak Orhan Veli Kanık Ey kardeşim!"),
    scan(17, "Dergi.pdf/1", "Ey kardeşim!"),
    # A scan shown with the parser function form: held like the tag (decision of #63).
    page(
        18,
        "Ahmetler",
        "{{eser|başlık=Ahmetler|yazar=Orhan Veli Kanık}}\n"
        "{{#tag:pages||index=Ahmetler.png|from=Ahmetler.png|to=Ahmetler.png}}\n",
        "Ahmetler Orhan Veli Kanık",
    ),
]


def write_dump(path: Path) -> None:
    lines = []
    for record in PAGES:
        lines.append(json.dumps({"index": {"_id": record["page_id"]}}))
        lines.append(json.dumps(record, ensure_ascii=False))
    path.write_bytes(bz2.compress(("\n".join(lines) + "\n").encode("utf-8")))
    os.utime(path, (MODIFIED, MODIFIED))


@pytest.fixture
def raw_dir(tmp_path: Path) -> Path:
    raw = tmp_path / "raw"
    raw.mkdir()
    write_dump(raw / DUMP)
    return raw


def build_reader(raw: Path) -> CirrusWikisourceReader:
    paths_file = raw.parent / "inputs.txt"
    paths_file.write_text(f"{DUMP}\n", encoding="utf-8")
    reader = SOURCE.build_reader(SourceInputs(raw, (DUMP,), paths_file), {})
    assert isinstance(reader, CirrusWikisourceReader)
    return reader


def test_reader(raw_dir: Path, caplog: pytest.LogCaptureFixture) -> None:
    reader = build_reader(raw_dir)
    with caplog.at_level(logging.WARNING, logger="the_turkish_commons.sources.wikisource"):
        documents: dict[str, Document] = {doc.metadata["title"]: doc for doc in reader.run()}
    assert set(documents) == {
        "Kürk Mantolu Madonna",
        "Kürk Mantolu Madonna/Ek",
        "Gün Olur",
        "Masallar",
        "Aşk-ı Memnu",
        "Geometri",
        "Galata Köprüsü",
        SEMAI,
        "Bayrak",
        "Ahmetler",
    }
    novel = documents["Kürk Mantolu Madonna"]
    assert novel.text == (
        "Bir sabah erkenden yola çıktım ve uzun süre yürüdüm.\n\n"
        "Akşam olunca küçük bir hana vardım.\n\n"
        "Handa yaşlı bir adam oturuyordu ve bana gülümsedi."
    )
    metadata = novel.metadata
    assert metadata["url"] == "https://tr.wikisource.org/wiki/K%C3%BCrk_Mantolu_Madonna"
    assert metadata["attribution"] == f"Sabahattin Ali; Wikisource contributors, {metadata['url']}"
    assert (metadata["license"], metadata["rights_basis"], metadata["doc_type"]) == (
        "LicenseRef-Public-Domain",
        "public_domain",
        "work",
    )
    assert (metadata["author"], metadata["author_died"], metadata["first_published"]) == (
        "Sabahattin Ali",
        1948,
        1943,
    )
    assert metadata["edition"] == "Remzi Kitabevi, 1943"
    assert (metadata["snapshot"], metadata["fetch_date"], metadata["revision"]) == (
        "trwikisource_content-20261213",
        "2026-12-14",
        5001,
    )
    assert documents["Kürk Mantolu Madonna/Ek"].text == "Romanın sonuna eklenmiş kısa bir not."
    assert documents["Gün Olur"].text == (
        "Bir gün olur sabah erkenden,\nDenize doğru yürürüm.\n\nMartılar uçar başımın üstünde;"
    )
    # The {{eser}} header names the author and, like Eser başlığı, is cut from the text.
    poem = documents["Galata Köprüsü"]
    assert poem.text == "Dikilir Köprü üzerine,\nKeyifle seyrederim hepinizi."
    assert poem.metadata["author"] == "Orhan Veli Kanık"
    assert "edition" not in poem.metadata
    rejections = {
        title: doc.metadata[REJECTION_KEY]
        for title, doc in documents.items()
        if REJECTION_KEY in doc.metadata
    }
    assert rejections == {
        "Masallar": {"step": "reader", "reason": "translation", "detail": "Orhan Veli Kanık"},
        "Aşk-ı Memnu": {"step": "reader", "reason": "not_selected", "detail": None},
        "Geometri": {"step": "reader", "reason": "missing_page", "detail": "Geometri.pdf/2"},
        SEMAI: {"step": "reader", "reason": "later_edition", "detail": "Merkez Kitapçılık, 2007"},
        "Bayrak": {"step": "reader", "reason": "scan_not_reviewed", "detail": "Dergi.pdf"},
        "Ahmetler": {"step": "reader", "reason": "scan_not_reviewed", "detail": "Ahmetler.png"},
    }
    assert reader.stats["kept"].total == 4
    assert reader.stats["later_edition"].total == 1
    assert reader.stats["pages_expanded"].total == 1
    assert reader.stats["skipped_not_article"].total == 2
    warnings = [record for record in caplog.records if record.levelno == logging.WARNING]
    assert len(warnings) == 1
    missing = warnings[0].__dict__["works"]
    assert "Kürk Mantolu Madonna" not in missing and "Geometri" not in missing
    assert "Orhan Veli Kanık" not in missing and "Rüştü Onur" in missing


def test_options_and_dump_name(tmp_path: Path) -> None:
    SOURCE.check_options({})
    with pytest.raises(ValueError, match="unknown"):
        SOURCE.check_options({"works": []})
    other = "trwikibooks_content-20261213-00000.json.bz2"
    inputs = SourceInputs(tmp_path, (other,), tmp_path / "inputs.txt")
    with pytest.raises(ValueError, match="dump file"):
        SOURCE.build_reader(inputs, {})
    assert page_url("Gün Olur") == "https://tr.wikisource.org/wiki/G%C3%BCn_Olur"


def test_run(tmp_path: Path, raw_dir: Path) -> None:
    data = {
        "source": "wikisource",
        "snapshot": "20261213",
        "run_id": "test-run",
        "version": "v0.0",
        "data_dir": str(tmp_path / "data"),
        "inputs": [{"path": str(raw_dir / DUMP)}],
    }
    result = run_source(parse_config(data, tmp_path))
    rows = {
        row["title"]: row
        for path in result.processed_dir.rglob("*.parquet")
        for row in pq.read_table(path).to_pylist()
    }
    assert set(rows) == {
        "Kürk Mantolu Madonna",
        "Kürk Mantolu Madonna/Ek",
        "Gün Olur",
        "Galata Köprüsü",
    }
    assert {row["license"] for row in rows.values()} == {"LicenseRef-Public-Domain"}
    # The evidence is the reviewed list in this repository: no page to copy, no license text.
    assert {(row["license_url"], row["license_snapshot_sha256"]) for row in rows.values()} == {
        (None, None)
    }
    assert rows["Gün Olur"]["content_sha256"] == hashlib.sha256(POEM_SOURCE.encode()).hexdigest()
    # A page that shows scan pages: the digest is of the wikitext with the scans in place.
    scans = {r["title"]: r["source_text"] for r in PAGES if r["title"].startswith("Roman.pdf/")}
    expanded = expand_pages(NOVEL_SOURCE, scans, lambda index: [1, 2, 3], skip_front_matter=True)
    assert "Akşam olunca küçük bir hana vardım." in expanded
    novel = rows["Kürk Mantolu Madonna"]["content_sha256"]
    assert novel == hashlib.sha256(expanded.encode()).hexdigest()
    rejections = read_jsonl_gz(sorted((result.interim_dir / "rejections").rglob("*.jsonl.gz")))
    assert sorted((r["step"], r["reason"], r["id"]) for r in rejections) == sorted(
        [
            ("reader", "translation", document_id("wikisource_tr", "7")),
            ("reader", "not_selected", document_id("wikisource_tr", "8")),
            ("reader", "missing_page", document_id("wikisource_tr", "9")),
            ("reader", "later_edition", document_id("wikisource_tr", "15")),
            ("reader", "scan_not_reviewed", document_id("wikisource_tr", "16")),
            ("reader", "scan_not_reviewed", document_id("wikisource_tr", "18")),
        ]
    )
    assert all("text" not in record for record in rejections)


def test_front_matter_and_contents_pages() -> None:
    cover = "{{orta|'''KİTAP ADI'''}}\n{{orta|Yazar Adı}}\n\nİSTANBUL<br>BİR KİTABEVİ, 1943"
    assert is_front_matter(cover) and is_front_matter("") and is_front_matter("[[Dosya:K.pdf]]")
    assert not is_front_matter("Bir sabah erkenden yola çıktım.")
    assert not is_front_matter(" ".join(["kelime"] * 41))
    pages = {
        "Kitap.pdf/1": cover,
        "Kitap.pdf/2": "Birinci paragraf burada başlar.",
        "Kitap.pdf/3": cover,
    }
    numbers = {"Kitap.pdf": [1, 2, 3]}
    source = '<pages index="Kitap.pdf" from=1 to=3 />'
    expanded = expand_pages(source, pages, numbers.__getitem__, skip_front_matter=True)
    # Only the cover before the text is left out.
    assert "Birinci paragraf burada başlar." in expanded and expanded.count("KİTAP ADI") == 1
    assert expand_pages(source, pages, numbers.__getitem__).count("KİTAP ADI") == 2
    contents = (
        "{{tamamlanmamış}}{{Eser başlığı|yazar=X}}\n* [[Eser/Birinci|Birinci]]\n"
        "* [[Eser/İkinci|İkinci]]\n\n[[Kategori:Kitaplar]]"
    )
    assert is_contents_page(contents, "Eser")
    assert not is_contents_page(contents + "\nGiriş paragrafı.", "Eser")
    assert not is_contents_page("{{Eser başlığı|yazar=X}}", "Eser")


def test_right_aligned_and_indented_text_is_kept() -> None:
    signature = "{{Sağa hizala|'''Heyeti Temsiliye Namına M. KEMAL'''|offset=2em}}"
    telegram = "{{RunningHeader|{{gap|1em}}Zata mahsustur.| |'''Sivas 12/12/335'''}}"
    source = (
        "{{Eser başlığı|başlık=Önsöz|esersahibi=Bir Yazar}}\n"
        "İşte programını anlatmak istiyorum.\n"
        "{{sağa hizala|1 İkinciteşrin 935 <br> Bir Yazar}}\n\n"
        f"{telegram}\n\n"
        "{{metin girintisi|1em|Vesikaları daha iyi gözden geçirerek basmaya devam.}}\n\n"
        f"{signature}\n\n"
        "{{rh|left=Üye<br>Birinci Üye|right=Üye<br>İkinci Üye}}\n\n"
        "{{orta|{{xx-larger|Erzurum Kongresine Doğru}}}}\n\n"
        "{{Sağa hizala|'''<u>Erzurum</u><p>20/6/335'''}}\n\n"
        "{{orta|'''Ali{{gap|3em}}Fuat{{gap|3em}}Refet'''}}\n"
    )
    text = (
        "Önsöz Bir Yazar İşte programını anlatmak istiyorum. 1 İkinciteşrin 935 Bir Yazar "
        "Zata mahsustur. Sivas 12/12/335 "
        "Vesikaları daha iyi gözden geçirerek basmaya devam. Heyeti Temsiliye Namına M. KEMAL "
        "Üye Birinci Üye Üye İkinci Üye Erzurum Kongresine Doğru Erzurum 20/6/335 AliFuatRefet"
    )
    markdown = to_markdown(extract_article(text, source, WIKISOURCE_OPTIONS).blocks)
    assert "1 İkinciteşrin 935" in markdown and "Bir Yazar" in markdown
    assert "Zata mahsustur. Sivas 12/12/335" in markdown
    assert "Vesikaları daha iyi gözden geçirerek basmaya devam." in markdown
    assert "Heyeti Temsiliye Namına M. KEMAL" in markdown
    assert "Birinci Üye" in markdown and "İkinci Üye" in markdown
    assert markdown.index("Birinci Üye") < markdown.index("İkinci Üye")
    assert "Erzurum Kongresine Doğru" in markdown
    assert "Erzurum 20/6/335" in markdown and "<p>" not in markdown
    assert markdown.count("AliFuatRefet") == 1  # as the search text runs it together
    assert "1em" not in markdown and "offset" not in markdown and "left" not in markdown
    assert markdown.startswith("İşte programını anlatmak istiyorum.")


def test_a_sentence_that_goes_on_to_the_next_page_stays_one_paragraph() -> None:
    scans = {
        "Roman.pdf/1": "Derin bir kuyuya inecek bir",
        "Roman.pdf/2": "kahraman bulmak gerekti. O an herkes,",
        "Roman.pdf/3": "sustu.",
        "Roman.pdf/4": "Yeni Bölüm",
        "Roman.pdf/5": "yeni bir sayfa.",
    }

    def pages_of(index: str) -> list[int]:
        return sorted(int(title.rsplit("/", 1)[1]) for title in scans if title.startswith(index))

    assert transcluded_text(tag('<pages index="Roman.pdf" />'), scans, pages_of) == (
        "Derin bir kuyuya inecek bir kahraman bulmak gerekti. O an herkes, sustu.\n\n"
        "Yeni Bölüm\n\nyeni bir sayfa."
    )


def test_a_word_split_over_two_pages_stays_in_its_paragraph() -> None:
    scans = {
        "Roman.pdf/1": "Bir kuyuya inecek bir {{ysb|kahra|kahraman}}",
        "Roman.pdf/2": "{{yss|man|kahraman}} bulmak gerekti.",
    }

    def pages_of(index: str) -> list[int]:
        return sorted(int(title.rsplit("/", 1)[1]) for title in scans if title.startswith(index))

    text = transcluded_text(tag('<pages index="Roman.pdf" />'), scans, pages_of)
    assert "\n" not in text and text.startswith("Bir kuyuya inecek bir {{ysb")


def test_a_split_word_with_a_plain_second_half_stays_in_its_paragraph() -> None:
    scans = {
        "Kitap.pdf/1": "Ermeni edebiyatının esasının Türk {{ysb|mü|münafereti}}",
        "Kitap.pdf/2": "nafereti değil Türk dostluğu olacağını kabul ettiler.",
    }

    def pages_of(index: str) -> list[int]:
        return sorted(int(title.rsplit("/", 1)[1]) for title in scans if title.startswith(index))

    text = transcluded_text(tag('<pages index="Kitap.pdf" />'), scans, pages_of)
    assert text == (
        "Ermeni edebiyatının esasının Türk {{ysb|mü|münafereti}} "
        "nafereti değil Türk dostluğu olacağını kabul ettiler."
    )
