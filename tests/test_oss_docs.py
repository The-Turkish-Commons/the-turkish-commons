"""Translated open-source documentation: .po parsing, markup, the reader and a run."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
import pytest

from synthetic import read_jsonl_gz
from the_turkish_commons.config import parse_config
from the_turkish_commons.core.doc_markup import markdown_inline, rst_inline
from the_turkish_commons.core.ids import document_id
from the_turkish_commons.core.po import PoFormatError, parse_po, skip_reason, translated_pages
from the_turkish_commons.runner import run_source
from the_turkish_commons.sources.oss_docs import SOURCE, check_options

PO = r"""msgid ""
msgstr ""
"Last-Translator: Ad Soyad <ad@example.com>\n"
"Language: tr\n"

#: ../../docs/about/intro.rst:12
msgid "Second paragraph of the intro."
msgstr "Girişin ikinci paragrafı, :ref:`düğümler <doc_nodes>` ve ``Node`` ile."

#: ../../docs/about/intro.rst:4
msgid "Introduction"
msgstr "Giriş"

#: ../../docs/about/intro.rst:20
#, fuzzy
msgid "An old sentence."
msgstr "Eski bir cümle."

#: ../../docs/about/intro.rst:30
msgid "print(\"hi\")"
msgstr "print(\"hi\")"

#: ../../docs/about/faq.rst:3
msgid "Untranslated."
msgstr ""

#: ../../docs/about/list.rst:7
msgid ""
"A long "
"entry."
msgstr ""
"Uzun "
"bir giriş, **kalın** ve `bağlantı <https://example.com>`_ ile."

#~ msgid "Gone."
#~ msgstr "Gitti."
"""


def test_parse_po_and_skip_reasons() -> None:
    entries = parse_po(PO)
    assert [skip_reason(e) for e in entries] == [
        "header",
        None,
        None,
        "fuzzy",
        "unchanged",
        "untranslated",
        None,
        "obsolete",
    ]
    assert (
        entries[6].msgstr == "Uzun bir giriş, **kalın** ve `bağlantı <https://example.com>`_ ile."
    )
    assert entries[1].references == ("../../docs/about/intro.rst:12",)
    with pytest.raises(PoFormatError):
        parse_po('msgid "a"\nmsgstr b\n')


def test_pages_are_grouped_and_ordered() -> None:
    skipped: dict[str, int] = {}
    pages = translated_pages(parse_po(PO), skipped)
    assert [p.source_file for p in pages] == [
        "../../docs/about/intro.rst",
        "../../docs/about/list.rst",
    ]
    assert pages[0].entries[0].msgstr == "Giriş"
    assert skipped == {
        "header": 1,
        "fuzzy": 1,
        "unchanged": 1,
        "untranslated": 1,
        "obsolete": 1,
    }


def test_code_sample_entries() -> None:
    po = (
        '#: src/a.md\nmsgid "// The base case.\\n"\nmsgstr "// Temel durum.\\n"\n\n'
        '#: src/a.md\nmsgid "\\"Hello!\\""\nmsgstr "\\"Merhaba!\\""\n\n'
        '#: src/a.md\nmsgid "A \\"quoted\\" word in prose."\nmsgstr "Düzyazıda \\"alıntı\\"."\n'
    )
    entries = parse_po(po)
    assert [skip_reason(e) for e in entries] == ["code_sample", "code_sample", None]


def test_summary_references_go_to_the_page() -> None:
    po = (
        '#: src/SUMMARY.md src/index.md\nmsgid "Welcome"\nmsgstr "Hoş geldiniz"\n\n'
        '#: src/SUMMARY.md\nmsgid "Part"\nmsgstr "Bölüm"\n'
    )
    pages = translated_pages(parse_po(po), {})
    assert [p.source_file for p in pages] == ["src/index.md", "src/SUMMARY.md"]


def test_markup() -> None:
    assert rst_inline(":ref:`düğümler <doc_nodes>` ve :class:`Node`") == "düğümler ve Node"
    assert rst_inline("``get_node()`` ve `site <https://x.org>`_ ve **kalın**, *eğik*") == (
        "`get_node()` ve site ve kalın, eğik"
    )
    assert rst_inline(":ref:`~Node.get_parent`") == "get_parent"
    assert markdown_inline("[Rust](https://rust-lang.org) ile `snake_case` _desen_ **çok**") == (
        "Rust ile `snake_case` desen çok"
    )
    assert markdown_inline("bir_degisken_adi kalır") == "bir_degisken_adi kalır"
    assert markdown_inline('<span class="x">metin</span> ![resim](a.png)') == "metin"


def options(**changes: Any) -> dict[str, Any]:
    base = {
        "source_id": "ornek_docs_tr",
        "format": "po",
        "markup": "rst",
        "repo": "ornek/docs-l10n",
        "commit": "a" * 40,
        "commit_date": "2026-12-07",
        "translation_path": "weblate/tr.po",
        "license": "CC-BY-3.0",
        "license_path": "LICENSE.txt",
        "license_file": "LICENSE.txt",
        "attribution": "Örnek Topluluğu",
    }
    base.update(changes)
    return base


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"license": "CC-BY-NC-4.0"}, "not an allowed open license"),
        ({"license": "LicenseRef-TR-FSEK-31"}, "not an allowed open license"),
        ({"commit": "abc"}, "40-character"),
        ({"repo": "https://github.com/a/b"}, "owner/name"),
        ({"format": "xml"}, "format"),
        ({"markup": "html"}, "markup"),
        ({"translation_path": "../x.po"}, "relative path"),
        ({"commit_date": "7 Aralık"}, "YYYY-MM-DD"),
        ({"attribution": ""}, "non-empty"),
    ],
)
def test_options(changes: dict[str, Any], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        check_options(options(**changes))


def test_run(tmp_path: Path) -> None:
    raw = tmp_path / "raw"
    raw.mkdir()
    (raw / "tr.po").write_text(PO, encoding="utf-8")
    (raw / "LICENSE.txt").write_text("Attribution 3.0 Unported\n", encoding="utf-8")
    source_options = options()
    SOURCE.check_options(source_options)
    data = {
        "source": "oss_docs",
        "snapshot": "a" * 40,
        "run_id": "test-run",
        "version": "v0.0",
        "data_dir": str(tmp_path / "data"),
        "inputs": [{"path": str(raw / "tr.po")}, {"path": str(raw / "LICENSE.txt")}],
        "source_options": source_options,
    }
    result = run_source(parse_config(data, tmp_path))
    rows = {
        row["source_doc_id"]: row
        for path in result.processed_dir.rglob("*.parquet")
        for row in pq.read_table(path).to_pylist()
    }
    assert set(rows) == {"../../docs/about/intro.rst", "../../docs/about/list.rst"}
    intro = rows["../../docs/about/intro.rst"]
    assert intro["text"] == "Giriş\n\nGirişin ikinci paragrafı, düğümler ve `Node` ile."
    assert intro["is_translation"] is True
    assert (intro["license"], intro["doc_type"], intro["attribution"]) == (
        "CC-BY-3.0",
        "documentation",
        "Örnek Topluluğu",
    )
    assert intro["url"] == f"https://github.com/ornek/docs-l10n/blob/{'a' * 40}/weblate/tr.po"
    assert intro["license_evidence"] == (
        f"https://github.com/ornek/docs-l10n/blob/{'a' * 40}/LICENSE.txt"
    )
    assert intro["snapshot"] == f"ornek/docs-l10n@{'a' * 40}"
    assert "ad@example.com" not in "".join(row["text"] for row in rows.values())
    assert intro["id"] == document_id("ornek_docs_tr", "../../docs/about/intro.rst")
    rejections = read_jsonl_gz(sorted((result.interim_dir / "rejections").rglob("*.jsonl.gz")))
    assert rejections == []
