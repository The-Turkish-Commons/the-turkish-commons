"""The input contract of the CirrusSearch dump readers (``sources/cirrus.py``).

A dump whose format changed (a renamed or retyped field) must stop the run, not end it
with no documents and no error.
"""

from __future__ import annotations

import bz2
import json
import logging
import os
from pathlib import Path
from typing import Any

import pytest

from the_turkish_commons.sources import cirrus
from the_turkish_commons.sources.cirrus import (
    CONTENT_FIELDS,
    FAIL_FAST_RECORDS,
    InputContract,
    contract_violations,
)
from the_turkish_commons.sources.wikipedia import CirrusWikipediaReader
from the_turkish_commons.sources.wikisource import CirrusWikisourceReader
from the_turkish_commons.sources.wiktionary import CirrusWiktionaryReader

MODIFIED = 1_797_242_400  # 2026-12-14T10:00:00Z
WIKIPEDIA_DUMP = "trwiki_content-20261213-00000.json.bz2"
WIKISOURCE_DUMP = "trwikisource_content-20261213-00000.json.bz2"
WIKTIONARY_DUMP = "trwiktionary_content-20261213-00000.json.bz2"


def page(page_id: int, **extra: Any) -> dict[str, Any]:
    """An invented article page with every field the readers need."""
    return {
        "page_id": page_id,
        "title": f"Örnek Madde {page_id}",
        "namespace": 0,
        "namespace_text": "",
        "content_model": "wikitext",
        "page_type": "primary",
        "version": 1000 + page_id,
        "category": [],
        "template": [],
        "wikibase_item": None,
        "text": f"Örnek madde {page_id} bir sayfadır.",
        "source_text": f"'''Örnek madde {page_id}''' bir sayfadır.",
        **extra,
    }


def renamed(record: dict[str, Any], old: str, new: str) -> dict[str, Any]:
    return {new if key == old else key: value for key, value in record.items()}


def write_dump(path: Path, pages: list[dict[str, Any]]) -> None:
    lines = []
    for record in pages:
        lines.append(json.dumps({"index": {"_id": record.get("page_id")}}))
        lines.append(json.dumps(record, ensure_ascii=False))
    path.write_bytes(bz2.compress(("\n".join(lines) + "\n").encode("utf-8")))
    os.utime(path, (MODIFIED, MODIFIED))


def wikipedia_reader(tmp_path: Path, pages: list[dict[str, Any]]) -> CirrusWikipediaReader:
    raw = tmp_path / "raw"
    raw.mkdir()
    write_dump(raw / WIKIPEDIA_DUMP, pages)
    paths_file = tmp_path / "inputs.txt"
    paths_file.write_text(f"{WIKIPEDIA_DUMP}\n", encoding="utf-8")
    return CirrusWikipediaReader(raw, paths_file, {})


# --- contract_violations ------------------------------------------------------------------


def test_a_complete_record_has_no_violations() -> None:
    assert contract_violations(page(1), CONTENT_FIELDS) == []


def test_missing_and_retyped_fields_are_violations() -> None:
    record = renamed(page(1), "text", "body")
    record["page_id"] = "1"
    record["version"] = None
    assert contract_violations(record, CONTENT_FIELDS) == ["page_id", "version", "text"]


def test_a_bool_is_not_an_int() -> None:
    assert contract_violations({**page(1), "page_id": True}, CONTENT_FIELDS) == ["page_id"]


# --- InputContract ------------------------------------------------------------------------


def test_contract_counts_and_examples() -> None:
    contract = InputContract("dump.json")
    contract.pages = 2
    assert contract.check(page(1), CONTENT_FIELDS, 1)
    assert not contract.check(renamed(page(2), "text", "body"), CONTENT_FIELDS, 3)
    assert contract.violations == 1
    assert contract.stats == {"contract_violation": 1, "contract_violation_text": 1}
    assert contract.examples == ["line 3: text"]


def test_contract_fails_fast_when_every_record_breaks_it() -> None:
    contract = InputContract("dump.json")
    broken = renamed(page(1), "text", "body")
    for line_number in range(FAIL_FAST_RECORDS - 1):
        contract.pages += 1
        contract.check(broken, CONTENT_FIELDS, line_number)
    contract.pages += 1
    with pytest.raises(ValueError, match="first 100 records break the input contract"):
        contract.check(broken, CONTENT_FIELDS, FAIL_FAST_RECORDS)


def test_contract_finish_raises_above_the_rate(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cirrus, "MAX_CONTRACT_VIOLATION_RATE", 0.01)
    contract = InputContract("dump.json", pages=200, primary=200, violations=2)
    contract.finish()  # 1%: logged, not raised
    contract = InputContract("dump.json", pages=200, primary=200, violations=3)
    with pytest.raises(ValueError, match="3 of 200 records break the input contract"):
        contract.finish()


def test_contract_finish_raises_without_a_primary_page() -> None:
    with pytest.raises(ValueError, match="no primary page"):
        InputContract("dump.json", pages=3, primary=0).finish()
    InputContract("dump.json").finish()  # no page records at all: nothing to say


# --- readers ------------------------------------------------------------------------------


def test_wikipedia_reads_a_complete_dump(tmp_path: Path) -> None:
    reader = wikipedia_reader(tmp_path, [page(1), page(2)])
    documents = list(reader.run())
    assert [doc.metadata["source_doc_id"] for doc in documents] == ["1", "2"]
    assert "contract_violation" not in reader.stats.stats


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("text", "body"),  # would be read as empty pages
        ("source_text", "wikitext"),
        ("page_type", "kind"),  # would be read as redirects
        ("namespace", "ns"),  # would be read as other namespaces
        ("category", "categories"),  # would turn off the living-person rule
    ],
)
def test_wikipedia_stops_on_a_renamed_field(tmp_path: Path, old: str, new: str) -> None:
    reader = wikipedia_reader(tmp_path, [renamed(page(n), old, new) for n in range(1, 4)])
    with pytest.raises(ValueError, match=f"3 of 3 records break the input contract.*{old}"):
        list(reader.run())


def test_wikipedia_stops_when_no_page_is_primary(tmp_path: Path) -> None:
    reader = wikipedia_reader(tmp_path, [page(n, page_type="content") for n in range(1, 4)])
    with pytest.raises(ValueError, match="3 page records and no primary page"):
        list(reader.run())


def test_wikipedia_skips_and_counts_a_rare_violation(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    pages = [page(n) for n in range(1, 2001)]
    pages[9] = renamed(pages[9], "text", "body")  # 1 of 2000 is 0.05%, under 0.1%
    reader = wikipedia_reader(tmp_path, pages)
    with caplog.at_level(logging.WARNING, logger="the_turkish_commons.sources.cirrus"):
        documents = list(reader.run())
    assert len(documents) == 1999
    assert "10" not in {doc.metadata["source_doc_id"] for doc in documents}
    assert reader.stats["contract_violation"].total == 1
    assert reader.stats["contract_violation_text"].total == 1
    assert "1 of 2000 records break the input contract (line 19: text)" in caplog.text


def test_wikipedia_does_not_require_a_wikidata_item(tmp_path: Path) -> None:
    record = page(1)
    del record["wikibase_item"]
    assert len(list(wikipedia_reader(tmp_path, [record]).run())) == 1


def test_redirects_need_only_their_page_type(tmp_path: Path) -> None:
    redirect = {"page_id": 2, "title": "Eski Ad", "page_type": "redirect"}
    reader = wikipedia_reader(tmp_path, [page(1), redirect])
    assert len(list(reader.run())) == 1
    assert reader.stats["skipped_redirect"].total == 1
    assert "contract_violation" not in reader.stats.stats


def test_wiktionary_stops_on_a_renamed_field(tmp_path: Path) -> None:
    raw = tmp_path / "raw"
    raw.mkdir()
    write_dump(raw / WIKTIONARY_DUMP, [renamed(page(n), "source_text", "src") for n in (1, 2)])
    paths_file = tmp_path / "inputs.txt"
    paths_file.write_text(f"{WIKTIONARY_DUMP}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="2 of 2 records break the input contract"):
        list(CirrusWiktionaryReader(raw, paths_file).run())


def test_wikisource_stops_on_a_renamed_field(tmp_path: Path) -> None:
    raw = tmp_path / "raw"
    raw.mkdir()
    write_dump(raw / WIKISOURCE_DUMP, [renamed(page(n), "title", "name") for n in (1, 2)])
    paths_file = tmp_path / "inputs.txt"
    paths_file.write_text(f"{WIKISOURCE_DUMP}\n", encoding="utf-8")
    reader = CirrusWikisourceReader(raw, paths_file)
    with pytest.raises(ValueError, match="2 of 2 records break the input contract"):
        list(reader.run())
