"""Turkish Wikibooks: page rules, the dump reader and a run, on invented pages."""

from __future__ import annotations

import bz2
import json
import logging
import os
from pathlib import Path
from typing import Any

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
from the_turkish_commons.core.ids import document_id
from the_turkish_commons.core.wikibooks import Exclusion, book_name, exclusion, full_title
from the_turkish_commons.dt.steps import REJECTION_KEY
from the_turkish_commons.runner import run_source
from the_turkish_commons.sources.registry import SourceInputs
from the_turkish_commons.sources.wikibooks import SOURCE, CirrusWikibooksReader, page_url

DUMP = "trwikibooks_content-20261213-00000.json.bz2"
MODIFIED = 1_797_242_400  # 2026-12-14T10:00:00Z
EXCLUDED = ["Kopya Kitap", "Olmayan Kitap"]


def test_titles_and_books() -> None:
    assert full_title("Köfteler", "Yemek") == "Yemek:Köfteler"
    assert full_title("Örnek Kitap/Giriş", "") == "Örnek Kitap/Giriş"
    assert book_name("Örnek Kitap/Bölüm 1/Alt bölüm") == "Örnek Kitap"
    assert book_name("Vikiçocuk:Diller/Türkçe") == "Vikiçocuk:Diller"
    assert book_name("Programlama:MATLAB") == "Programlama:MATLAB"
    assert page_url("Yemek:Köfteler") == "https://tr.wikibooks.org/wiki/Yemek:K%C3%B6fteler"


def test_exclusion() -> None:
    assert exclusion("Kopya Kitap/Giriş", [], EXCLUDED) == Exclusion("excluded_book", "Kopya Kitap")
    assert exclusion("Kopya Kitap", [], EXCLUDED) == Exclusion("excluded_book", "Kopya Kitap")
    assert exclusion("Kopya Kitapçık/Giriş", [], EXCLUDED) is None
    assert exclusion("Örnek/Giriş", ["Şablon:Çeviri"], EXCLUDED) == Exclusion(
        "translation_pending", None
    )
    assert exclusion("Örnek/Giriş", ["Şablon:Çeviri yok"], EXCLUDED) is None


# --- reader -------------------------------------------------------------------------------


def page(page_id: int, title: str, source_text: str, text: str, **extra: Any) -> dict[str, Any]:
    return {
        "page_id": page_id,
        "title": title,
        "namespace": 0,
        "namespace_text": "",
        "content_model": "wikitext",
        "page_type": "primary",
        "version": 3000 + page_id,
        "template": [],
        "text": text,
        "source_text": source_text,
        **extra,
    }


CODE_SOURCE = (
    "Diziler köşeli parantezle tanımlanır:\n"
    '<syntaxhighlight lang="csharp">\nint[] dizi = new int[3];\n</syntaxhighlight>\n'
    "Bu dizinin üç elemanı vardır.\n\n== Kaynakça ==\n* Bir kaynak.\n"
)
CODE_TEXT = (
    "Diziler köşeli parantezle tanımlanır: int[] dizi = new int[3]; "
    "Bu dizinin üç elemanı vardır. Kaynakça Bir kaynak."
)

PAGES = [
    page(1, "Örnek Programlama/Diziler", CODE_SOURCE, CODE_TEXT),
    page(
        2,
        "Köfteler",
        "Kıymayı soğanla yoğurun.\n",
        "Kıymayı soğanla yoğurun.",
        namespace=100,
        namespace_text="Yemek",
    ),
    page(
        3,
        "Hayvanlar/Kediler",
        "Kediler miyavlar ve süt içer.\n",
        "Kediler miyavlar ve süt içer.",
        namespace=110,
        namespace_text="Vikiçocuk",
    ),
    page(4, "Kopya Kitap/Giriş", "Başka yerden alınmış bir metin.\n", "Başka yerden alınmış."),
    page(
        5,
        "Örnek Kitap/Çevrilecek",
        "{{Çeviri}}\nThis part is still in English.\n",
        "This part is still in English.",
        template=["Şablon:Çeviri"],
    ),
    page(6, "Boş Sayfa", "{{Gezinti}}\n", ""),
    page(7, "Eski Ad", "#YÖNLENDİRME [[Örnek Kitap]]", "", page_type="redirect"),
    page(8, "Örnek", "Kullanıcı sayfası.\n", "Kullanıcı sayfası.", namespace=2),
    page(9, "Örnek Kitap/Ek", "Bir sayfa.\n", "Bir sayfa.", content_model="json"),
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


def build_reader(raw: Path, excluded: list[str] = EXCLUDED) -> CirrusWikibooksReader:
    paths_file = raw.parent / "inputs.txt"
    paths_file.write_text(f"{DUMP}\n", encoding="utf-8")
    inputs = SourceInputs(raw, (DUMP,), paths_file)
    reader = SOURCE.build_reader(inputs, {"excluded_books": excluded})
    assert isinstance(reader, CirrusWikibooksReader)
    return reader


def test_reader(raw_dir: Path, caplog: pytest.LogCaptureFixture) -> None:
    reader = build_reader(raw_dir)
    with caplog.at_level(logging.WARNING, logger="the_turkish_commons.sources.wikibooks"):
        documents: dict[str, Document] = {doc.metadata["title"]: doc for doc in reader.run()}
    assert set(documents) == {
        "Örnek Programlama/Diziler",
        "Yemek:Köfteler",
        "Vikiçocuk:Hayvanlar/Kediler",
        "Kopya Kitap/Giriş",
        "Örnek Kitap/Çevrilecek",
        "Boş Sayfa",
    }
    code = documents["Örnek Programlama/Diziler"]
    assert code.text == (
        "Diziler köşeli parantezle tanımlanır:\n\n"
        "```csharp\nint[] dizi = new int[3];\n```\n\n"
        "Bu dizinin üç elemanı vardır."
    )
    metadata = code.metadata
    assert metadata["url"] == "https://tr.wikibooks.org/wiki/%C3%96rnek_Programlama/Diziler"
    assert metadata["attribution"] == f"Wikibooks contributors, {metadata['url']}"
    assert (metadata["snapshot"], metadata["fetch_date"]) == (
        "trwikibooks_content-20261213",
        "2026-12-14",
    )
    assert (metadata["source_id"], metadata["source_doc_id"], metadata["revision"]) == (
        "wikibooks_tr",
        "1",
        3001,
    )
    assert (metadata["license"], metadata["rights_basis"], metadata["doc_type"]) == (
        "CC-BY-SA-4.0",
        "open_license",
        "book",
    )
    assert metadata["extraction"]["code_blocks"] == 1
    assert metadata["dropped_sections"] == ["Kaynakça"]
    recipe = documents["Yemek:Köfteler"].metadata
    assert (recipe["doc_type"], recipe["url"]) == (
        "cookbook",
        "https://tr.wikibooks.org/wiki/Yemek:K%C3%B6fteler",
    )
    assert documents["Vikiçocuk:Hayvanlar/Kediler"].metadata["doc_type"] == "wikijunior"
    rejections = {
        title: doc.metadata[REJECTION_KEY]
        for title, doc in documents.items()
        if REJECTION_KEY in doc.metadata
    }
    assert rejections == {
        "Kopya Kitap/Giriş": {"step": "reader", "reason": "excluded_book", "detail": "Kopya Kitap"},
        "Örnek Kitap/Çevrilecek": {
            "step": "reader",
            "reason": "translation_pending",
            "detail": None,
        },
        "Boş Sayfa": {"step": "reader", "reason": "empty_text", "detail": None},
    }
    assert reader.stats["excluded_book:Kopya Kitap"].total == 1
    assert reader.stats["translation_pending"].total == 1
    assert reader.stats["doc_type_book"].total == 4
    assert reader.stats["skipped_redirect"].total == 1
    assert reader.stats["skipped_not_article"].total == 2
    assert reader.stats["dropped_section:kaynakça"].total == 1
    warnings = [record for record in caplog.records if record.levelno == logging.WARNING]
    assert [(record.getMessage(), record.__dict__["books"]) for record in warnings] == [
        ("listed books not found in the files of this task", ["Olmayan Kitap"])
    ]


def test_no_warning_when_every_excluded_book_is_found(
    raw_dir: Path, caplog: pytest.LogCaptureFixture
) -> None:
    reader = build_reader(raw_dir, ["Kopya Kitap"])
    with caplog.at_level(logging.WARNING, logger="the_turkish_commons.sources.wikibooks"):
        assert len(list(reader.run())) == 6
    assert not caplog.records


@pytest.mark.parametrize(
    ("excluded", "message"),
    [
        ("Kopya Kitap", "must be a list"),
        (["Kopya Kitap", 3], "must be a list"),
        ([""], "is not a book name"),
        ([" Kopya Kitap"], "is not a book name"),
        (["Kopya Kitap/Giriş"], "is not a book name"),
        (["Kopya Kitap", "Kopya Kitap"], "more than once"),
    ],
)
def test_excluded_books_option(raw_dir: Path, excluded: Any, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        build_reader(raw_dir, excluded)


def test_language_lesson_books(raw_dir: Path) -> None:
    paths_file = raw_dir.parent / "inputs.txt"
    paths_file.write_text(f"{DUMP}\n", encoding="utf-8")
    inputs = SourceInputs(raw_dir, (DUMP,), paths_file)
    options = {"excluded_books": ["Kopya Kitap"], "language_lesson_books": ["Örnek Programlama"]}
    SOURCE.check_options(options)
    reader = SOURCE.build_reader(inputs, options)
    assert isinstance(reader, CirrusWikibooksReader)
    documents = {doc.metadata["title"]: doc for doc in reader.run()}
    assert documents["Örnek Programlama/Diziler"].metadata["quality_flags"] == ["language_lesson"]
    assert "quality_flags" not in documents["Yemek:Köfteler"].metadata
    assert reader.stats["language_lesson"].total == 1
    with pytest.raises(ValueError, match="both excluded and language lessons"):
        SOURCE.build_reader(
            inputs, {"excluded_books": ["Kopya Kitap"], "language_lesson_books": ["Kopya Kitap"]}
        )
    with pytest.raises(ValueError, match="language_lesson_books"):
        SOURCE.build_reader(inputs, {"excluded_books": [], "language_lesson_books": "Almanca"})


def test_options_and_dump_name(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="missing"):
        SOURCE.check_options({})
    SOURCE.check_options({"excluded_books": []})
    other = "trwiki_content-20261213-00000.json.bz2"
    inputs = SourceInputs(tmp_path, (other,), tmp_path / "inputs.txt")
    with pytest.raises(ValueError, match="dump file"):
        SOURCE.build_reader(inputs, {"excluded_books": []})


def test_run(tmp_path: Path, raw_dir: Path) -> None:
    write_license_snapshot(raw_dir, SOURCE.license_page)
    data = {
        "source": "wikibooks",
        "snapshot": "20261213",
        "run_id": "test-run",
        "version": "v0.0",
        "data_dir": str(tmp_path / "data"),
        "inputs": [{"path": str(raw_dir / DUMP)}, *snapshot_inputs(raw_dir)],
        "source_options": {"excluded_books": ["Kopya Kitap"]},
        "license_snapshot": "license.html",
    }
    result = run_source(parse_config(data, tmp_path))
    rows = {
        row["title"]: row
        for path in result.processed_dir.rglob("*.parquet")
        for row in pq.read_table(path).to_pylist()
    }
    assert set(rows) == {
        "Örnek Programlama/Diziler",
        "Yemek:Köfteler",
        "Vikiçocuk:Hayvanlar/Kediler",
    }
    assert "```csharp\nint[] dizi = new int[3];\n```" in rows["Örnek Programlama/Diziler"]["text"]
    assert {row["doc_type"] for row in rows.values()} == {"book", "cookbook", "wikijunior"}
    assert {row["license_snapshot_sha256"] for row in rows.values()} == {LICENSE_PAGE_SHA256}
    rejections = read_jsonl_gz(sorted((result.interim_dir / "rejections").rglob("*.jsonl.gz")))
    assert sorted((r["step"], r["reason"], r["id"]) for r in rejections) == sorted(
        [
            ("reader", "excluded_book", document_id("wikibooks_tr", "4")),
            ("reader", "translation_pending", document_id("wikibooks_tr", "5")),
            ("reader", "empty_text", document_id("wikibooks_tr", "6")),
        ]
    )
    assert all("text" not in record for record in rejections)
