"""The release step: title headings, exact deduplication, outputs and the dataset card."""

from __future__ import annotations

import gzip
import hashlib
import json
from datetime import date
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from the_turkish_commons.card import SOURCES, _license_texts, attribution_line, dataset_card
from the_turkish_commons.cli import main
from the_turkish_commons.core.licenses import license_rule
from the_turkish_commons.core.release import keep_order, text_key, titled_text
from the_turkish_commons.release import ReleaseError, build_release
from the_turkish_commons.schema import ARROW_SCHEMA

LAW = "ÖRNEK KANUNU\n\nMADDE 1 \u2013 (1) Bu Kanun örnektir."


def test_titled_text() -> None:
    assert titled_text(None, "Metin.") == "Metin."
    assert titled_text(" \n", "Metin.") == "Metin."
    assert titled_text("Ankara", "Ankara, bir kenttir.") == "# Ankara\n\nAnkara, bir kenttir."
    assert titled_text("Gaziantep", "Gaziantep ilinin ilçesi.").startswith("# Gaziantep\n\n")
    assert titled_text("  ev  ", "## Ad\n\n1. Konut.") == "# ev\n\n## Ad\n\n1. Konut."
    # legislation opens with its title, sometimes over several lines
    assert titled_text("ÖRNEK KANUNU", LAW) == LAW
    long_title = "ÖRNEK AYDINLATMA,\r\nISITMA KANUNU"
    law = "ÖRNEK AYDINLATMA,\n\nISITMA KANUNU\n\nKanun Numarası : 1"
    assert titled_text(long_title, law) == law
    assert titled_text("Örnek", "Örnek") == "Örnek"


def test_keep_order_and_keys() -> None:
    orders = [
        keep_order("open_license", "a"),
        keep_order("official_text", "z"),
        keep_order("unknown", "a"),
        keep_order("public_domain", "b"),
        keep_order("open_license", "0"),
    ]
    assert sorted(orders) == [
        (0, "z"),
        (1, "b"),
        (2, "0"),
        (2, "a"),
        (3, "a"),
    ]
    assert text_key("Aynı metin.") == text_key("Aynı metin.")
    assert text_key("Aynı metin.") != text_key("Aynı metin")


def row(doc_id: str, source_id: str, text: str, **fields: Any) -> dict[str, Any]:
    license_id, basis = fields.pop("license", ("CC-BY-SA-4.0", "open_license"))
    return {
        "id": doc_id,
        "text": text,
        "source_id": source_id,
        "source_doc_id": doc_id,
        "url": f"https://example.org/{doc_id}",
        "title": fields.pop("title", None),
        "snapshot": "2026-12-13",
        "fetch_date": date(2026, 12, 14),
        "content_sha256": hashlib.sha256(text.encode()).hexdigest(),
        "rights_basis": basis,
        "license": license_id,
        "license_url": fields.pop("license_url", None),
        "license_evidence": "https://example.org/license",
        "license_snapshot_sha256": None,
        "attribution": None,
        "doc_type": None,
        "rg_section": None,
        "lang": None,
        "lang_score": None,
        "lid_score": fields.pop("lid_score", None),
        "non_latin_ratio": 0.0,
        "pii_redactions": [],
        "quality_flags": [],
        "pipeline_version": "test",
        **fields,
    }


def write(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_pylist(rows, schema=ARROW_SCHEMA), path)


@pytest.fixture
def processed(tmp_path: Path) -> Path:
    root = tmp_path / "processed" / "v0.1-test"
    official = ("LicenseRef-TR-FSEK-31", "official_text")
    write(
        root / "pd_official" / "mevzuat" / "000_00000.parquet",
        [
            row("m1", "mevzuat", LAW, title="ÖRNEK KANUNU", license=official),
        ],
    )
    write(
        root / "cc_by_sa" / "wiktionary_tr" / "000_00000.parquet",
        [
            row("w1", "wiktionary_tr", "## Özel ad\n\n1. Bir soyadı.", title="Örnekoğlu"),
            row("w2", "wiktionary_tr", "## Özel ad\n\n1. Bir soyadı.", title="Denemeci"),
            row("w3", "wiktionary_tr", "## Ad\n\n1. Konut.", title="ev", lid_score=0.98),
        ],
    )
    write(
        root / "cc_by_sa" / "wikipedia_tr" / "000_00000.parquet",
        [
            row("a1", "wikipedia_tr", LAW, title="ÖRNEK KANUNU"),  # a copy of the law
            row("a2", "wikipedia_tr", "Ankara, bir kenttir.", title="Ankara"),
        ],
    )
    by = ("LicenseRef-CC-BY-2.0-FR", "open_license")
    write(
        root / "cc_by" / "tatoeba" / "000_00000.parquet",
        [
            row("t2", "tatoeba", "Merhaba.", license=by),
            row("t1", "tatoeba", "Merhaba.", license=by),
            row("t3", "tatoeba", "Merhaba.", license=by),
        ],
    )
    return root


def read(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = pq.read_table(path).to_pylist()
    return rows


def test_build_release(tmp_path: Path, processed: Path) -> None:
    output = tmp_path / "release" / "v0.1"
    result = build_release(processed, output, name="v0.1")
    assert result.output_dir == output and output.is_dir()
    assert not output.with_name("v0.1.partial").exists()

    law = read(output / "pd_official" / "mevzuat" / "000_00000.parquet")
    assert [(r["id"], r["text"]) for r in law] == [("m1", LAW)]
    wiktionary = read(output / "cc_by_sa" / "wiktionary_tr" / "000_00000.parquet")
    assert [r["text"] for r in wiktionary] == [
        "# Örnekoğlu\n\n## Özel ad\n\n1. Bir soyadı.",
        "# Denemeci\n\n## Özel ad\n\n1. Bir soyadı.",
        "# ev\n\n## Ad\n\n1. Konut.",
    ]
    wikipedia = read(output / "cc_by_sa" / "wikipedia_tr" / "000_00000.parquet")
    assert [r["id"] for r in wikipedia] == ["a2"]  # the law is kept as the official text
    tatoeba = read(output / "cc_by" / "tatoeba" / "000_00000.parquet")
    assert [r["id"] for r in tatoeba] == ["t1"]
    assert pq.read_schema(output / "cc_by" / "tatoeba" / "000_00000.parquet") == ARROW_SCHEMA

    with gzip.open(output / "rejections" / "exact_duplicate.jsonl.gz", "rt") as handle:
        rejections = [json.loads(line) for line in handle]
    assert sorted((r["id"], r["detail"]) for r in rejections) == [
        ("a1", "m1"),
        ("t2", "t1"),
        ("t3", "t1"),
    ]
    assert {r["reason"] for r in rejections} == {"exact_duplicate"}
    assert all("text" not in r for r in rejections)

    record = json.loads((output / "release.json").read_text(encoding="utf-8"))
    assert record == result.record
    assert record["quality_flags"] == []
    assert record["subsets"]["cc_by"] == {
        "documents_in": 3,
        "duplicates": 2,
        "near_duplicates": 0,
        "excluded": 0,
        "not_approved": 0,
        "documents": 1,
        "translations": 0,
        "lid_scored": 0,
        "words": 1,
        "characters": len("Merhaba."),
    }
    wiktionary_counts = next(s for s in record["sources"] if s["source_id"] == "wiktionary_tr")
    assert (wiktionary_counts["documents"], wiktionary_counts["lid_scored"]) == (3, 1)
    assert {s["source_id"]: s["snapshots"] for s in record["sources"]} == {
        "tatoeba": ["2026-12-13"],
        "wikipedia_tr": ["2026-12-13"],
        "wiktionary_tr": ["2026-12-13"],
        "mevzuat": ["2026-12-13"],
    }
    assert [i["path"] for i in record["inputs"]] == [
        "cc_by/tatoeba/000_00000.parquet",
        "cc_by_sa/wikipedia_tr/000_00000.parquet",
        "cc_by_sa/wiktionary_tr/000_00000.parquet",
        "pd_official/mevzuat/000_00000.parquet",
    ]
    assert [o["path"] for o in record["outputs"]] == [i["path"] for i in record["inputs"]]
    assert all(len(o["sha256"]) == 64 for o in record["outputs"])
    card = (output / "README.md").read_text(encoding="utf-8")
    assert card == dataset_card(record)

    with pytest.raises(ReleaseError, match="already exists"):
        build_release(processed, output, name="v0.1")


def test_dataset_card(tmp_path: Path, processed: Path) -> None:
    record = build_release(processed, tmp_path / "out", name="v0.1").record
    card = dataset_card(record)
    assert card.startswith("---\npretty_name: The Turkish Commons\n")
    for subset in ("pd_official", "cc_by", "cc_by_sa"):
        assert f"- config_name: {subset}\n  data_files: {subset}/*/*.parquet" in card
    assert "size_categories:\n- n<1K" in card
    assert "This release has 6 documents" in card
    assert "[Turkish Wikipedia](https://tr.wikipedia.org)" in card
    assert "Language identification (GlotLID) scored 1 of the 6 documents" in card
    no_scores = {**record, "sources": [{**s, "lid_scored": 0} for s in record["sources"]]}
    assert "Language identification did not run" in dataset_card(no_scores)
    all_scored = {
        **record,
        "sources": [{**s, "lid_scored": s["documents"]} for s in record["sources"]],
    }
    assert "scored all 6 documents (`lang`, `lang_score`, `lid_score`)." in dataset_card(all_scored)
    assert "## Quality flags" not in card
    flagged = {
        **record,
        "quality_flags": [{"source_id": "wikipedia_tr", "flag": "wrong_language", "documents": 3}],
    }
    assert "| Turkish Wikipedia | `wrong_language` | 3 |" in dataset_card(flagged)
    assert "3 copies were removed" in card
    assert "## Known limitations" in card
    assert "| `cc_by` | 1 | 1 | 8 |" in card  # documents, words, characters
    older = {
        **record,
        "sources": [{k: v for k, v in s.items() if k != "words"} for s in record["sources"]],
    }
    snapshot = "`2026-12-13`"
    assert (
        f"| [Turkish Wikipedia](https://tr.wikipedia.org) | `cc_by_sa` | {snapshot} | 1 | - |"
        in (dataset_card(older))
    )
    # A record written before releases listed snapshots leaves the cell empty.
    unlisted = {
        **record,
        "sources": [{k: v for k, v in s.items() if k != "snapshots"} for s in record["sources"]],
    }
    assert "| [Turkish Wikipedia](https://tr.wikipedia.org) | `cc_by_sa` |  | 1 |" in (
        dataset_card(unlisted)
    )
    assert "## Citation" in card and "@misc{the_turkish_commons_v0_1," in card
    assert "  note         = {Release v0.1}\n}" in card
    year = record["created_at"][:4]
    assert f"  year         = {{{year}}}," in card
    assert "/docs/takedown.md" in card


def test_dataset_card_links_the_license_texts(tmp_path: Path, processed: Path) -> None:
    record = build_release(processed, tmp_path / "out", name="v0.1").record
    card = dataset_card(record)
    by_fr = "[CC BY 2.0 FR](https://creativecommons.org/licenses/by/2.0/fr/legalcode)"
    by_sa = "[CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/legalcode)"
    tatoeba = (
        "| [Tatoeba, Turkish sentences](https://tatoeba.org) | `cc_by` | `2026-12-13` | 1 | 1 | 8 |"
    )
    wikipedia = (
        "| [Turkish Wikipedia](https://tr.wikipedia.org) | `cc_by_sa` | `2026-12-13` | 1 | 5 | 30 |"
    )
    fsek = "Official texts, free to use under Article 31 of the Turkish Copyright Law (FSEK)"
    # The sources table links each open license to its legal text, and leaves a rights basis
    # that is not a license as text.
    assert f"{tatoeba} {by_fr} |\n" in card
    assert f"{wikipedia} {by_sa} |\n" in card
    assert f"| {fsek} |\n" in card
    # The license section names each license text once, in the order of the sources.
    assert f"License texts: {by_fr}, {by_sa}. Give the license" in card
    assert "The documents differ from their sources" in card


def test_dataset_card_states_the_compilation_license(tmp_path: Path, processed: Path) -> None:
    record = build_release(processed, tmp_path / "out", name="v0.1").record
    card = dataset_card(record)
    line = (
        "The Turkish Commons (v0.1), "
        "https://huggingface.co/datasets/the-turkish-commons/the-turkish-commons, CC BY-SA 4.0"
    )
    assert attribution_line("v0.1") == line
    section = card.split("## Licenses and attribution\n", 1)[1].split("\n## ", 1)[0]
    # The compilation license and the attribution line open the section.
    assert section.startswith(
        "\nThe Turkish Commons as a compilation (the selection and arrangement of the documents"
    )
    assert (
        "licensed under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/legalcode), "
        "in every release. Attribute it as:\n\n> " + line + "\n"
    ) in section
    assert "Each document keeps its own license or legal status" in section
    assert "[Apache License 2.0](" in section
    # The documents keep mixed licenses, so the YAML license stays `other`.
    assert "\nlicense: other\n" in card


def test_license_texts_name_each_license_by_its_id() -> None:
    texts = dict(_license_texts([{"source_id": "zenodo_tr"}]))
    # Zenodo records may carry CC0: its text is named CC0 1.0, not the source's CC BY label.
    assert texts["CC0 1.0"] == "https://creativecommons.org/publicdomain/zero/1.0/legalcode"
    assert texts["CC BY 4.0"] == "https://creativecommons.org/licenses/by/4.0/legalcode"
    assert "CC BY 4.0 (per record)" not in texts


def test_dataset_card_loading(tmp_path: Path, processed: Path) -> None:
    record = build_release(processed, tmp_path / "out", name="v0.1").record
    card = dataset_card(record)
    repo = '"the-turkish-commons/the-turkish-commons"'
    assert f'load_dataset({repo}, "cc_by", split="train")' in card
    # One source alone: the source with the most characters (here Wiktionary).
    assert f'load_dataset({repo}, data_dir="cc_by_sa/wiktionary_tr", split="train")' in card
    together = 'data_files=["cc_by/*/*.parquet", "cc_by_sa/*/*.parquet"]'
    assert f"load_dataset({repo}, {together}, split=" in card
    # A subset without documents gets no configuration: its files would match nothing.
    empty = {**record["subsets"]["cc_by"], "documents": 0}
    without = dataset_card({**record, "subsets": {**record["subsets"], "cc_by": empty}})
    assert "config_name: cc_by\n" not in without
    assert "- config_name: cc_by_sa\n" in without
    assert f'load_dataset({repo}, "cc_by_sa", split="train")' in without


def test_card_sources_use_allowed_licenses() -> None:
    for info in SOURCES.values():
        assert license_rule(info.license_id) is not None, info.name


def test_release_errors(tmp_path: Path, processed: Path) -> None:
    with pytest.raises(ReleaseError, match="not a directory"):
        build_release(tmp_path / "missing", tmp_path / "out", name="x")
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(ReleaseError, match="no Parquet files"):
        build_release(empty, tmp_path / "out", name="x")
    # The layout before decision F2-14: <subset>/<counter>_<source_id>_<rank>.parquet
    old = processed / "cc_by" / "000_tatoeba_00000.parquet"
    write(old, [row("x", "tatoeba", "Metin.")])
    with pytest.raises(ReleaseError, match=r"not in <subset>/<source_id>/ \(e.g. cc_by/000_"):
        build_release(processed, tmp_path / "out", name="x")
    old.unlink()
    write(processed / "other" / "x" / "x.parquet", [row("x", "x", "Metin.")])
    with pytest.raises(ReleaseError, match=r"unknown subsets under .*: other"):
        build_release(processed, tmp_path / "out", name="x")


@pytest.mark.parametrize(
    ("path", "fields", "message"),
    [
        (("cc_by_sa", "wiktionary_tr"), {}, "source_id 'wikipedia_tr', but is in the folder of"),
        (("cc_by", "wikipedia_tr"), {}, "'CC-BY-SA-4.0', which belongs in 'cc_by_sa', but is in"),
        (("cc_by_sa", "wikipedia_tr"), {"license": ("CC-BY-NC-4.0", "open_license")}, "allowed"),
    ],
)
def test_release_stops_on_a_document_out_of_place(
    tmp_path: Path, processed: Path, path: tuple[str, str], fields: dict[str, Any], message: str
) -> None:
    write(
        processed.joinpath(*path, "001_00000.parquet"), [row("z", "wikipedia_tr", "Z.", **fields)]
    )
    output = tmp_path / "out"
    with pytest.raises(ReleaseError, match=message):
        build_release(processed, output, name="x")
    # The check comes before anything is written.
    assert not output.exists() and not output.with_name("out.partial").exists()


def test_a_file_left_without_documents_is_not_written(tmp_path: Path, processed: Path) -> None:
    # A copy of a Wikipedia article in a source of its own: the article (smaller ID) stays.
    write(
        processed / "cc_by_sa" / "wikibooks_tr" / "000_00000.parquet",
        [row("b1", "wikibooks_tr", "Ankara, bir kenttir.", title="Ankara")],
    )
    output = tmp_path / "out"
    record = build_release(processed, output, name="x").record
    assert not (output / "cc_by_sa" / "wikibooks_tr").exists()
    assert "cc_by_sa/wikibooks_tr/000_00000.parquet" in [i["path"] for i in record["inputs"]]
    assert "cc_by_sa/wikibooks_tr/000_00000.parquet" not in [o["path"] for o in record["outputs"]]
    wikibooks = next(s for s in record["sources"] if s["source_id"] == "wikibooks_tr")
    assert (wikibooks["documents_in"], wikibooks["duplicates"], wikibooks["documents"]) == (1, 1, 0)


def test_cli(tmp_path: Path, processed: Path, capsys: pytest.CaptureFixture[str]) -> None:
    output = tmp_path / "release"
    assert main(["release", str(processed), str(output), "--name", "v0.1"]) == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["subsets"]["pd_official"]["documents"] == 1
    assert main(["release", str(processed), str(output), "--name", "v0.1"]) == 1
    assert "already exists" in capsys.readouterr().err
