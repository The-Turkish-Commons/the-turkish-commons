"""Turkish Wikivoyage: page rules, the dump reader and a run, on invented pages."""

from __future__ import annotations

import bz2
import json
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
from the_turkish_commons.core.wikivoyage import (
    clean_listings,
    exclusion,
    has_body,
    is_stub,
    mask_listing_phones,
    strip_coordinates,
)
from the_turkish_commons.dt.steps import REJECTION_KEY
from the_turkish_commons.runner import run_source
from the_turkish_commons.sources.registry import SourceInputs
from the_turkish_commons.sources.wikivoyage import SOURCE, CirrusWikivoyageReader, page_url

DUMP = "trwikivoyage_content-20261213-00000.json.bz2"
MODIFIED = 1_797_242_400  # 2026-12-14T10:00:00Z
LONG = " ".join(f"Kentte {n}. sokak vardır." for n in range(1, 16))
"""Enough words for a page not to be a stub."""


def test_strip_coordinates() -> None:
    assert strip_coordinates("- -33.4375-70.651 Santiago — başkent.") == "- Santiago — başkent."
    assert strip_coordinates("40.76935429.4267936 Osman Hamdi Bey Müzesi") == (
        "Osman Hamdi Bey Müzesi"
    )
    assert strip_coordinates("Göynük 40.431.855 Kıbrıscık") == "Göynük Kıbrıscık"
    assert strip_coordinates("40.76018529.9168364 TCG Gayret") == "TCG Gayret"
    # Ordinary numbers stay: a single decimal, a version, a date, a price.
    for text in (
        "Nüfusu 1.5 milyon.",
        "Sürüm 2.1.3 çıktı.",
        "Tarih: 12.05.2024",
        "Fiyat 3.50-4.20 TL",
    ):
        assert strip_coordinates(text) == text


def test_mask_listing_phones() -> None:
    assert mask_listing_phones("Müze, ☏ +90 232 274-21-87. Açık.") == "Müze, ☏ <PHONE>. Açık."
    assert mask_listing_phones("☏ + 264-61-221 355, faks: + 264-61-221 34") == (
        "☏ <PHONE>, faks: <PHONE>"
    )
    assert mask_listing_phones("Telefonu yok.") == "Telefonu yok."


def test_clean_listings_keeps_indentation_elsewhere() -> None:
    text = "## Görün\n\n\u00a0 40.183-29.2141 Ulu Cami, ☏ +90 224 000 00 00.\n\n  - alt madde\n"
    assert clean_listings(text) == "## Görün\n\nUlu Cami, ☏ <PHONE>.\n\n  - alt madde"


def test_exclusion_and_body() -> None:
    assert exclusion("Anasayfa", [], []) == "main_page"
    assert exclusion("Tuzla (anlam ayrımı)", ["Şablon:Anlam ayrımı"], []) == "disambiguation"
    assert exclusion("Tuzla", [], ["Anlam ayrımı"]) == "disambiguation"
    assert exclusion("Tuzla", ["Şablon:Kapakfotoğrafı"], ["Türkiye"]) is None
    assert not has_body("## Anlayın\n\n## Gidin\n")
    assert has_body("## Anlayın\n\nBir ilçedir.")
    assert is_stub("Bir ilçedir.")
    assert not is_stub(" ".join(["kelime"] * 50))
    assert page_url("Şili") == "https://tr.wikivoyage.org/wiki/%C5%9Eili"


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
        "category": [],
        "text": text,
        "source_text": source_text,
        **extra,
    }


PAGES = [
    page(
        1,
        "Örnekşehir",
        "'''Örnekşehir''' bir kenttir. " + LONG + "\n\n== Görün ==\n"
        "* {{marker|type=see|name=Ulu Cami|wikidata=Q1}} — tarihi bir cami.\n",
        "Örnekşehir bir kenttir. " + LONG + " Görün 40.18329.2141 Ulu Cami — tarihi bir cami.",
    ),
    page(7, "Taslak", "Taslak bir köydür.\n", "Taslak bir köydür."),
    page(2, "Anasayfa", "Keşfet\n\n* [[Proje]]\n", "Keşfet Proje"),
    page(
        3,
        "Tuzla (anlam ayrımı)",
        "{{Anlam ayrımı}}\n* [[Tuzla]]: bir ilçe.\n",
        "Tuzla: bir ilçe.",
        template=["Şablon:Anlam ayrımı"],
        category=["Anlam ayrımı"],
    ),
    page(4, "İskelet", "== Anlayın ==\n== Gidin ==\n", "Anlayın Gidin"),
    page(5, "Eski Ad", "#YÖNLENDİRME [[Örnekşehir]]", "", page_type="redirect"),
    page(6, "Kullanıcı", "Bir sayfa.\n", "Bir sayfa.", namespace=2),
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


def build_reader(raw: Path) -> CirrusWikivoyageReader:
    paths_file = raw.parent / "inputs.txt"
    paths_file.write_text(f"{DUMP}\n", encoding="utf-8")
    reader = SOURCE.build_reader(SourceInputs(raw, (DUMP,), paths_file), {})
    assert isinstance(reader, CirrusWikivoyageReader)
    return reader


def test_reader(raw_dir: Path) -> None:
    reader = build_reader(raw_dir)
    documents: dict[str, Document] = {doc.metadata["title"]: doc for doc in reader.run()}
    assert set(documents) == {
        "Örnekşehir",
        "Anasayfa",
        "Tuzla (anlam ayrımı)",
        "İskelet",
        "Taslak",
    }
    city = documents["Örnekşehir"]
    assert "40.18329.2141" not in city.text
    assert "Ulu Cami — tarihi bir cami." in city.text
    metadata = city.metadata
    assert (metadata["source_id"], metadata["doc_type"], metadata["license"]) == (
        "wikivoyage_tr",
        "travel_guide",
        "CC-BY-SA-4.0",
    )
    assert metadata["attribution"] == f"Wikivoyage contributors, {metadata['url']}"
    assert (metadata["snapshot"], metadata["fetch_date"]) == (
        "trwikivoyage_content-20261213",
        "2026-12-14",
    )
    rejections = {
        title: doc.metadata[REJECTION_KEY]["reason"]
        for title, doc in documents.items()
        if REJECTION_KEY in doc.metadata
    }
    assert rejections == {
        "Anasayfa": "main_page",
        "Tuzla (anlam ayrımı)": "disambiguation",
        "İskelet": "empty_text",
        "Taslak": "stub",
    }
    assert reader.stats["skipped_redirect"].total == 1
    assert reader.stats["skipped_not_article"].total == 1


def test_options_and_dump_name(tmp_path: Path) -> None:
    SOURCE.check_options({})
    with pytest.raises(ValueError, match="unknown"):
        SOURCE.check_options({"excluded_pages": []})
    other = "trwikibooks_content-20261213-00000.json.bz2"
    inputs = SourceInputs(tmp_path, (other,), tmp_path / "inputs.txt")
    with pytest.raises(ValueError, match="dump file"):
        SOURCE.build_reader(inputs, {})


def test_run(tmp_path: Path, raw_dir: Path) -> None:
    write_license_snapshot(raw_dir, SOURCE.license_page)
    data = {
        "source": "wikivoyage",
        "snapshot": "20261213",
        "run_id": "test-run",
        "version": "v0.0",
        "data_dir": str(tmp_path / "data"),
        "inputs": [{"path": str(raw_dir / DUMP)}, *snapshot_inputs(raw_dir)],
        "license_snapshot": "license.html",
    }
    result = run_source(parse_config(data, tmp_path))
    rows = [
        row
        for path in result.processed_dir.rglob("*.parquet")
        for row in pq.read_table(path).to_pylist()
    ]
    assert [row["title"] for row in rows] == ["Örnekşehir"]
    assert "cc_by_sa" in {path.parts[-3] for path in result.processed_dir.rglob("*.parquet")}
    assert rows[0]["license_snapshot_sha256"] == LICENSE_PAGE_SHA256
    rejections = read_jsonl_gz(sorted((result.interim_dir / "rejections").rglob("*.jsonl.gz")))
    assert sorted((r["reason"], r["id"]) for r in rejections) == sorted(
        [
            ("main_page", document_id("wikivoyage_tr", "2")),
            ("disambiguation", document_id("wikivoyage_tr", "3")),
            ("empty_text", document_id("wikivoyage_tr", "4")),
            ("stub", document_id("wikivoyage_tr", "7")),
        ]
    )
    assert all("text" not in record for record in rejections)
