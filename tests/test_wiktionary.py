"""Turkish Wiktionary: the Türkçe section, definitions, examples, inflections and the reader."""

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
from the_turkish_commons.core.wiktionary import (
    ENTRY,
    INFLECTED_FORM,
    Entry,
    entry_markdown,
    extract_entry,
    heading_key,
    normalize,
    turkish_section,
)
from the_turkish_commons.dt.steps import REJECTION_KEY
from the_turkish_commons.runner import run_source
from the_turkish_commons.sources import cirrus
from the_turkish_commons.sources.registry import SourceInputs
from the_turkish_commons.sources.wiktionary import SOURCE, CirrusWiktionaryReader, entry_url

DUMP = "trwiktionary_content-20261213-00000.json.bz2"
MODIFIED = 1_797_242_400  # 2026-12-14T10:00:00Z

# Invented entries. Each "text" imitates what MediaWiki renders for the page.
BIRD_SOURCE = """{{bakınız|Taşkuş}}
==Türkçe==
===Köken===
# {{k|otk|dil=tr}}
===Söyleniş===
* {{IPA|dil=tr|/taʃ\u02c8kuʃ/}}
===Ad===
{{tr-ad}}
[[Dosya:Taskus.jpg|küçükresim|Bir '''taşkuş''']]
# {{t|dil=tr|kuşlar}} Kayalıklarda yaşayan küçük, [[gri]] bir [[kuş]]<ref>Bir kaynak.</ref>.
#: {{örnek|dil=tr|'''Taşkuş''' sabahları öter.}}
#: {{örnek|dil=tr|Taşkuşlar uçuştu.|Bir Yazar}}
#* {{tanıklık|yazar=Bir Yazar|başlık=Bir Kitap|tanıklık=Taşkuş göründü.}}
#* Taşkuşu gördük.
#* {{eş anlamlılar|tr|kaya kuşu}}
# {{t|dil=tr|mecaz}}Çok [[hızlı]] davranan kimse.
#: {{ux|tr|O tam bir '''taşkuş'''.}}
#: {{ux|tr|Taşkuş gibi koştu.||Bir Yazar}}
# {{t|dil=tr|alay}} Yerinde duramayan çocuk.
# {{bilinmeyen|tr}} Bir şey.
#: {{örnek|dil=tr|Bu örnek düşer.}}
# {{t|dil=tr|denizcilik}}
# Kırık [[bağlantı.
<!-- # Gizli bir tanım. -->
====Çeviriler====
* İngilizce: {{ç|en|rockbird}}
===Kaynakça===
# Örnek Sözlük
==İngilizce==
===Ad===
# rock bird
"""
BIRD_TEXT = (
    "Eski Türkçe IPA(anahtar): /taʃ\u02c8kuʃ/ taşkuş (belirtme hâli taşkuşu, çoğulu taşkuşlar) "
    "(kuşlar) Kayalıklarda yaşayan küçük, gri bir kuş.\u00a0 Taşkuş sabahları öter. "
    "Taşkuşlar uçuştu. — Bir Yazar Taşkuş göründü. — Bir Yazar, Bir Kitap Taşkuşu gördük. "
    "eş anlamlısı: kaya kuşu (mecaz)Çok hızlı davranan kimse. O tam bir taşkuş. "
    "Taşkuş gibi koştu. — Bir Yazar (alay ifadeli sözcükler) Yerinde duramayan çocuk. "
    "bir bilinmeyen şey. Bu örnek düşer. (denizcilik) Kırık [[bağlantı. "
    "İngilizce: rockbird Örnek Sözlük taşkuş rock bird"
)
VERB_SOURCE = """==Türkçe==
===Eylem===
{{başlık başı|tr|çekimli eylem}}

# {{çekim|dil=tr|gelmek||3ç|pres|ind|neg}}
"""
VERB_TEXT = (
    "gelmiyorlar gelmek sözcüğünün üçüncü çoğul şahıs şimdiki zaman bildirme kipi olumsuz çekimi"
)


def entry(source: str, text: str, title: str) -> Entry:
    result = extract_entry(source, text, title)
    assert result is not None
    return result


def test_turkish_section() -> None:
    assert turkish_section(BIRD_SOURCE) is not None
    assert "rock bird" not in (turkish_section(BIRD_SOURCE) or "")
    assert turkish_section("==İngilizce==\n===Ad===\n# rock\n") is None
    assert extract_entry("==İngilizce==\n# rock\n", "rock", "rock") is None
    assert heading_key("Son ek 2") == "son ek"
    assert heading_key("İsim") == "isim"
    assert heading_key("Ön  Ad") == "ön ad"
    assert normalize(" a ,b ( c )\u00ad d\n") == "a,b (c) d"


def test_definitions_and_examples() -> None:
    result = entry(BIRD_SOURCE, BIRD_TEXT, "taşkuş")
    assert entry_markdown(result) == (
        "## Ad\n\n"
        "1. (kuşlar) Kayalıklarda yaşayan küçük, gri bir kuş.\n"
        "   - Taşkuş sabahları öter.\n"
        "2. (mecaz)Çok hızlı davranan kimse.\n"
        "   - O tam bir taşkuş.\n"
        "3. (alay ifadeli sözcükler) Yerinde duramayan çocuk."
    )
    assert result.doc_type == ENTRY
    assert result.unknown_templates == ("bilinmeyen",)
    stats = result.stats
    assert (stats.definition_lines, stats.definitions, stats.inflections) == (6, 3, 0)
    assert (stats.labels_from_text, stats.unknown_template, stats.no_text) == (1, 1, 1)
    assert (stats.broken_markup, stats.not_found) == (1, 0)
    assert (stats.examples, stats.quotations, stats.unmarked_examples) == (2, 3, 1)
    assert (stats.other_lines, stats.lines_of_dropped_definitions) == (1, 1)


def test_inflections() -> None:
    verb = entry(VERB_SOURCE, VERB_TEXT, "gelmiyorlar")
    assert verb.doc_type == INFLECTED_FORM
    assert entry_markdown(verb) == (
        "## Eylem\n\n"
        "1. gelmek sözcüğünün üçüncü çoğul şahıs şimdiki zaman bildirme kipi olumsuz çekimi"
    )
    assert verb.stats.inflections == 1

    def first(source: str, text: str, title: str) -> str:
        definitions = entry(source, text, title).parts[0].definitions
        return definitions[0].text

    tags = "tamlayan çoğul ikinci tekil şahıs iyelik çoğul"
    assert (
        first(
            "==Türkçe==\n===Ad===\n# {{tr-ünlü-çekimi}}\n",
            f"çitaların çita sözcüğünün çekimi: {tags} Heceleme: çi‧ta‧la‧rın",
            "çitaların",
        )
        == f"çita sözcüğünün çekimi: {tags}"
    )
    assert (
        first(
            "==Türkçe==\n===Ad===\n# {{tr-ünlü-çekimi}}.\n",
            "ses yapıları ses yapısı sözcüğünün çoğul çekimi.",
            "ses yapıları",
        )
        == "ses yapısı sözcüğünün çoğul çekimi."
    )
    # the module may write another lemma than its argument
    assert first(
        "==Türkçe==\n===Eylem===\n# {{tr-çekim|susma|söz=eylem}}\n",
        "susma susmamak sözcüğünün dilek-emir kipi basit ikinci tekil şahıs olumsuz çekimi",
        "susma",
    ).startswith("susmamak sözcüğünün dilek-emir kipi")


def test_inflection_not_found() -> None:
    for text in (
        "örenime Lua hatası 95 satırında: Modül yüklenemedi.",
        "örenime yazmak sözcüğünün çoğul çekimi",
        "örenime ören sözcüğünün bilinmeyen bir çekimi",
    ):
        result = entry("==Türkçe==\n===Ad===\n# {{tr-çekim|ören|söz=ad}}\n", text, "örenime")
        assert (result.parts, result.stats.not_found) == ((), 1)


def test_inflections_in_order_and_mixed_entries() -> None:
    source = (
        "==Türkçe==\n===Ad===\n# Kazanılan para.\n"
        "===Eylem===\n# {{tr-çekim|gelmek|söz=eylem}}\n# {{tr-çekim|gelmek|söz=eylem}}\n"
    )
    text = (
        "gelir Kazanılan para. gelir gelmek sözcüğünün bildirme kipi geniş zaman basit üçüncü "
        "tekil şahıs olumlu çekimi gelmek sözcüğünün bildirme kipi geniş zaman basit üçüncü "
        "çoğul şahıs olumlu çekimi"
    )
    result = entry(source, text, "gelir")
    assert result.doc_type == ENTRY
    assert [d.text.split()[-4] for d in result.parts[1].definitions] == ["tekil", "çoğul"]


def test_inflections_need_turkish_first() -> None:
    source = "==Azerice==\n===Ad===\n# ev\n==Türkçe==\n===Ad===\n# {{tr-çekim|ev|söz=ad}}\n"
    result = entry(source, "ev evde ev sözcüğünün bulunma tekil çekimi", "evde")
    assert (result.parts, result.stats.inflection_skipped) == ((), 1)


def test_templates() -> None:
    cases = {
        "{{özel ad|dil=tr|erkek ismi}} Örnek anlamında.": "Bir erkek adı. Örnek anlamında.",
        "{{özel ad|dil=tr|erkek adı|kız adı}}": "Hem erkek adı hem de kız adı.",
        "{{eş anlamlı|dil=tr|sözlük|lügat}}.": "lügat kelimesinin eş anlamlısı.",
        "{{eş anlamlı|dil=tr|yıldız haritası|kavram=1}}": (
            "yıldız haritası kavramının eş anlamlısı"
        ),
        "{{kısaltma|dil=tr|[[örnek|Örnek]] Kurumu}}": "Örnek Kurumu kavramının kısaltması",
        "{{farklı|örnekçe|k=1}}": "örnekçe sözcüğünün farklı yazılışı",
        "{{yanlış yazım|tr|örnekçe}}": "örnekçe kavramının yanlış kullanımı",
        "{{t|dil=tr|halk ağzı}} {{ağız|Bir|İki}} [[örnek]]": "(halk ağzı) (Bir, İki ağzı) örnek",
        "{{mânâ|doğrusu}} [[örnekçe]]": "(doğrusu): örnekçe",
        "{{mastarı|dil=tr|örneklemek}}": "örneklemek eyleminin mastarı",
        "{{çoğul ad}} [[örnek]]ler": "Çoğul ad çekimi. örnekler",
        "Bir {{l|tr|örnek}} ve {{w|Örnek Kuşu|örnek kuşu}}. {{belirtici|Exemplum}}": (
            "Bir örnek ve örnek kuşu. (Exemplum)"
        ),
    }
    for wikitext, expected in cases.items():
        source = f"==Türkçe==\n===Ad===\n# {wikitext}\n"
        result = entry(source, f"örnek önce {expected} sonra", "örnek")
        assert result.parts[0].definitions[0].text == expected, wikitext


# --- reader -------------------------------------------------------------------------------


def page(page_id: int, title: str, source_text: str, text: str, **extra: Any) -> dict[str, Any]:
    return {
        "page_id": page_id,
        "title": title,
        "namespace": 0,
        "content_model": "wikitext",
        "page_type": "primary",
        "version": 2000 + page_id,
        "text": text,
        "source_text": source_text,
        **extra,
    }


PAGES = [
    page(1, "taşkuş", BIRD_SOURCE, BIRD_TEXT),
    page(2, "gelmiyorlar", VERB_SOURCE, VERB_TEXT),
    page(3, "rockbird", "==İngilizce==\n===Ad===\n# taşkuş\n", "rockbird taşkuş"),
    page(4, "taskus", "", "#YÖNLENDİRME [[taşkuş]]", page_type="redirect"),
    page(5, "Kullanıcı:Örnek", "==Türkçe==\n", "", namespace=2),
    page(6, "boşsöz", "==Türkçe==\n===Köken===\n# {{k|ar|dil=tr}}\n", "Arapça"),
]


def write_dump(path: Path) -> None:
    lines = []
    for record in PAGES:
        lines.append(json.dumps({"index": {"_id": record["page_id"]}}))
        lines.append(json.dumps(record, ensure_ascii=False))
    path.write_bytes(bz2.compress(("\n".join(lines) + "\n").encode("utf-8")))
    os.utime(path, (MODIFIED, MODIFIED))


def build_reader(raw: Path) -> CirrusWiktionaryReader:
    paths_file = raw.parent / "inputs.txt"
    paths_file.write_text(f"{DUMP}\n", encoding="utf-8")
    reader = SOURCE.build_reader(SourceInputs(raw, (DUMP,), paths_file), {})
    assert isinstance(reader, CirrusWiktionaryReader)
    return reader


@pytest.fixture
def raw_dir(tmp_path: Path) -> Path:
    raw = tmp_path / "raw"
    raw.mkdir()
    write_dump(raw / DUMP)
    return raw


def test_reader(raw_dir: Path) -> None:
    reader = build_reader(raw_dir)
    documents: dict[str, Document] = {doc.metadata["title"]: doc for doc in reader.run()}
    assert set(documents) == {"taşkuş", "gelmiyorlar", "boşsöz"}
    bird = documents["taşkuş"].metadata
    assert bird["url"] == "https://tr.wiktionary.org/wiki/ta%C5%9Fku%C5%9F"
    assert bird["attribution"] == f"Wiktionary contributors, {bird['url']}"
    assert (bird["snapshot"], bird["fetch_date"]) == ("trwiktionary_content-20261213", "2026-12-14")
    assert (bird["source_id"], bird["source_doc_id"], bird["revision"]) == (
        "wiktionary_tr",
        "1",
        2001,
    )
    assert (bird["license"], bird["rights_basis"], bird["doc_type"]) == (
        "CC-BY-SA-4.0",
        "open_license",
        ENTRY,
    )
    assert bird["extraction"]["definitions"] == 3
    assert documents["gelmiyorlar"].metadata["doc_type"] == INFLECTED_FORM
    assert documents["boşsöz"].metadata[REJECTION_KEY] == {
        "step": "reader",
        "reason": "no_definitions",
        "detail": None,
    }
    assert reader.stats["skipped_no_turkish"].total == 1
    assert reader.stats["skipped_redirect"].total == 1
    assert reader.stats["skipped_not_article"].total == 1
    assert reader.stats["doc_type_inflected_form"].total == 1
    assert reader.stats["unknown_template:bilinmeyen"].total == 1
    assert reader.stats["extraction_quotations"].total == 3


def test_dump_names() -> None:
    assert cirrus.dump_snapshot(DUMP, "trwiktionary") == "trwiktionary_content-20261213"
    with pytest.raises(ValueError, match="dump file"):
        cirrus.dump_snapshot("trwiki_content-20261213-00000.json.bz2", "trwiktionary")
    assert entry_url("ayağını yorganına göre uzat").endswith(
        "/ayağını_yorganına_göre_uzat".replace("ğ", "%C4%9F")
        .replace("ı", "%C4%B1")
        .replace("ö", "%C3%B6")
    )


def test_run(tmp_path: Path, raw_dir: Path) -> None:
    write_license_snapshot(raw_dir, SOURCE.license_page)
    data = {
        "source": "wiktionary",
        "snapshot": "20261213",
        "run_id": "test-run",
        "version": "v0.0",
        "data_dir": str(tmp_path / "data"),
        "inputs": [{"path": str(raw_dir / DUMP)}, *snapshot_inputs(raw_dir)],
        "license_snapshot": "license.html",
    }
    result = run_source(parse_config(data, tmp_path))
    rows = {
        row["title"]: row
        for path in result.processed_dir.rglob("*.parquet")
        for row in pq.read_table(path).to_pylist()
    }
    assert set(rows) == {"taşkuş", "gelmiyorlar"}
    assert rows["gelmiyorlar"]["text"].startswith("## Eylem\n\n1. gelmek sözcüğünün")
    assert (rows["taşkuş"]["doc_type"], rows["gelmiyorlar"]["doc_type"]) == (ENTRY, INFLECTED_FORM)
    assert {row["license_snapshot_sha256"] for row in rows.values()} == {LICENSE_PAGE_SHA256}
    rejections = read_jsonl_gz(sorted((result.interim_dir / "rejections").rglob("*.jsonl.gz")))
    assert [(r["step"], r["reason"], r["id"]) for r in rejections] == [
        ("reader", "no_definitions", document_id("wiktionary_tr", "6"))
    ]
