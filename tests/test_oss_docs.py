"""Translated open-source documentation: .po parsing, markup, the reader and a run."""

from __future__ import annotations

import io
import tarfile
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
import pytest

from synthetic import FakeLanguageIdentifier, read_jsonl_gz
from the_turkish_commons.config import parse_config
from the_turkish_commons.core.doc_markup import markdown_inline, rst_inline
from the_turkish_commons.core.docbook import docbook_page, expand_entities, parse_entities
from the_turkish_commons.core.ids import document_id
from the_turkish_commons.core.mdx import mdx_page, turkish_blocks
from the_turkish_commons.core.po import PoFormatError, parse_po, skip_reason, translated_pages
from the_turkish_commons.dt.steps import REJECTION_KEY
from the_turkish_commons.runner import run_source
from the_turkish_commons.sources.oss_docs import SOURCE, TreeDocsReader, check_options
from the_turkish_commons.sources.registry import SourceInputs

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
        ({"format": "tree", "markup": "markdown"}, "markup"),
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


MDX = """---
title: 'Bileşen Oluşturma'
---

<Intro>

Bileşenler React'in temel yapı taşlarıdır ve ğ harfi içeren uzun bir giriş paragrafıdır.

</Intro>

<InlineToc />

---

## Başlık {/*heading*/}

Bu paragraf çevrilmiştir, değerli [bağlantı](/learn) ve `kod` ile ğüzel bir anlatım.

```js
function App() { return <div>Merhaba</div>; }
```

<Sandpack>

```js
export default function App() {}
```

</Sandpack>

### Short

This paragraph was not translated yet and stays in English for now.

<Note>

Notun içi de çevrildi ve ğ harfiyle yeterince uzun bir paragraf oluyor.

</Note>

<TeamMember name="Ada" github="ada">
Ada likes karaoke and other things.
</TeamMember>

<img src="/images/x.png" width="300" style={{margin: '0 auto'}} />
"""


def test_mdx_page_blocks() -> None:
    page = mdx_page(MDX)
    assert page.title == "Bileşen Oluşturma"
    assert page.blocks == (
        "Bileşenler React'in temel yapı taşlarıdır ve ğ harfi içeren uzun bir giriş paragrafıdır.",
        "## Başlık",
        "Bu paragraf çevrilmiştir, değerli bağlantı ve `kod` ile ğüzel bir anlatım.",
        "### Short",
        "This paragraph was not translated yet and stays in English for now.",
        "Notun içi de çevrildi ve ğ harfiyle yeterince uzun bir paragraf oluyor.",
    )


def test_turkish_blocks_follow_the_next_judged_block() -> None:
    page = mdx_page(MDX)
    fake = FakeLanguageIdentifier()
    decisions = turkish_blocks(page.blocks, lambda b: fake.predict(b).turkish_score or 0.0)
    assert decisions.kept == (page.blocks[0], page.blocks[1], page.blocks[2], page.blocks[5])
    assert (decisions.judged, decisions.judged_turkish, decisions.dropped) == (4, 3, 2)
    # Short blocks at the end follow the last judged block.
    tail = turkish_blocks(
        ["Uzun ğ paragrafı, kırk karakterden uzun olsun diye.", "## Son"], len_score
    )
    assert tail.kept == ("Uzun ğ paragrafı, kırk karakterden uzun olsun diye.", "## Son")
    assert turkish_blocks(["## Yalnız başlık"], len_score).kept == ()


def len_score(block: str) -> float:
    return 1.0


def _tar(path: Path, files: dict[str, str]) -> None:
    with tarfile.open(path, "w") as archive:
        for name, text in files.items():
            data = text.encode("utf-8")
            info = tarfile.TarInfo(name)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))


def test_tree_reader(tmp_path: Path) -> None:
    raw = tmp_path / "raw"
    raw.mkdir()
    _tar(
        raw / "repo.tar",
        {
            "README.md": "Not in the tree, ğ but long enough to be judged as Turkish text.",
            "src/content/learn/components.md": MDX,
            "src/content/learn/english.md": (
                "---\ntitle: English\n---\n\n"
                "This page is only in English and long enough to be judged.\n"
            ),
            "src/content/learn/empty.md": "---\ntitle: Boş\n---\n\n<InlineToc />\n",
            "src/content/images/x.png": "not a page",
        },
    )
    paths = tmp_path / "paths.txt"
    paths.write_text("repo.tar\n", encoding="utf-8")
    tree = options(format="tree", markup="mdx", translation_path="src/content", license="CC-BY-4.0")
    SOURCE.check_options(tree)
    with pytest.raises(ValueError, match="language"):
        SOURCE.build_reader(SourceInputs(raw, ("repo.tar",), paths), tree)
    reader = SOURCE.build_reader(
        SourceInputs(raw, ("repo.tar",), paths, identifier=FakeLanguageIdentifier()), tree
    )
    assert isinstance(reader, TreeDocsReader)
    documents = {d.metadata["source_doc_id"]: d for d in reader.read_file("repo.tar")}
    assert set(documents) == {
        "src/content/learn/components.md",
        "src/content/learn/empty.md",
        "src/content/learn/english.md",
    }
    page = documents["src/content/learn/components.md"]
    assert page.metadata["title"] == "Bileşen Oluşturma"
    assert page.metadata["url"] == (
        f"https://github.com/ornek/docs-l10n/blob/{'a' * 40}/src/content/learn/components.md"
    )
    assert page.metadata["is_translation"] is True
    assert "English" not in page.text and "karaoke" not in page.text
    assert "function App" not in page.text and "Merhaba" not in page.text
    assert page.text.startswith("Bileşenler React'in")
    assert REJECTION_KEY not in page.metadata
    assert documents["src/content/learn/english.md"].metadata[REJECTION_KEY]["reason"] == (
        "untranslated"
    )
    assert documents["src/content/learn/empty.md"].metadata[REJECTION_KEY]["reason"] == (
        "empty_text"
    )


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"format": "tree", "markup": "rst"}, "markup for format tree"),
        ({"format": "po", "markup": "mdx"}, "markup for format po"),
    ],
)
def test_markup_per_format(changes: dict[str, Any], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        check_options(options(**changes))


ENTITIES = (
    "<!ENTITY return.success 'Başarı durumunda &true;, başarısızlık durumunda &false; döner.'>\n"
    '<!ENTITY example.outputs \'<para xmlns="http://docbook.org/ns/docbook">\n'
    "Yukarıdaki örneğin çıktısı:</para>'>\n"
)

DOCBOOK = """<?xml version="1.0" encoding="utf-8"?>
<!-- EN-Revision: abc Maintainer: ornek Status: ready -->
<refentry xmlns="http://docbook.org/ns/docbook" xml:id="function.strlen">
 <refnamediv>
  <refname>strlen</refname>
  <refpurpose>Dizge uzunluğunu döndürür</refpurpose>
 </refnamediv>
 <refsect1 role="description">
  &reftitle.description;
  <methodsynopsis><type>int</type><methodname>strlen</methodname></methodsynopsis>
  <para>
   Belirtilen <parameter>dizge</parameter> dizgesinin ğ uzunluğunu döndürür.
   <variablelist>
    <varlistentry>
     <term><parameter>dizge</parameter></term>
     <listitem><para>Uzunluğu ölçülecek dizge.</para></listitem>
    </varlistentry>
   </variablelist>
  </para>
 </refsect1>
 <refsect1 role="returnvalues">
  <title>Dönen Değerler</title>
  <para>&return.success;</para>
  <example>
   <title>Bir <function>strlen</function> örneği</title>
   <programlisting role="php"><![CDATA[<?php echo strlen('abc'); ?>]]></programlisting>
   &example.outputs;
   <screen>3</screen>
  </example>
  <informaltable>
   <tgroup cols="2"><tbody>
    <row><entry>7.1.0</entry><entry><para>Bir <literal>ğ</literal> eklendi.</para></entry></row>
   </tbody></tgroup>
  </informaltable>
 </refsect1>
</refentry>
"""


def test_docbook_page() -> None:
    entities = parse_entities(ENTITIES)
    assert set(entities) == {"return.success", "example.outputs"}
    page = docbook_page(DOCBOOK, entities)
    assert page.title == "strlen — Dizge uzunluğunu döndürür"
    assert page.blocks == (
        "Belirtilen `dizge` dizgesinin ğ uzunluğunu döndürür.",
        "`dizge`",
        "Uzunluğu ölçülecek dizge.",
        "## Dönen Değerler",
        "Başarı durumunda `true`, başarısızlık durumunda `false` döner.",
        "## Bir `strlen` örneği",
        "Yukarıdaki örneğin çıktısı:",
        "7.1.0 | Bir `ğ` eklendi.",
    )
    assert page.unknown_entities == {"reftitle.description": 1}
    expanded = expand_entities("&lt;&amp;&loop;", {"loop": "&loop;"})
    assert expanded.text == "&lt;&amp;"
    assert expanded.unknown == {"loop": 1}


def test_docbook_section_title() -> None:
    page = docbook_page(
        '<sect1 xmlns="http://docbook.org/ns/docbook"><title>bool</title>'
        "<simpara>Yalnızca iki değer &true; ve &false;.</simpara>"
        "<sect2><title>Sözdizimi</title><para>Metin.</para></sect2></sect1>",
        {},
    )
    assert page.title == "bool"
    assert page.blocks == (
        "Yalnızca iki değer `true` ve `false`.",
        "## Sözdizimi",
        "Metin.",
    )


def test_tree_reader_docbook(tmp_path: Path) -> None:
    raw = tmp_path / "raw"
    raw.mkdir()
    _tar(
        raw / "repo.tar",
        {
            "language-snippets.ent": ENTITIES,
            "bookinfo.xml": (
                "<info><simpara>Telif hakkı ve ğ lisans notu, kırk karakterden uzun."
                "</simpara></info>"
            ),
            "reference/strlen.xml": DOCBOOK,
            "reference/broken.xml": "<para>Kapanmayan ğ etiket",
        },
    )
    paths = tmp_path / "paths.txt"
    paths.write_text("repo.tar\n", encoding="utf-8")
    tree = options(
        format="tree",
        markup="docbook",
        translation_path=".",
        entities="language-snippets.ent",
        exclude=["bookinfo.xml"],
    )
    SOURCE.check_options(tree)
    check_options(tree)
    reader = SOURCE.build_reader(
        SourceInputs(raw, ("repo.tar",), paths, identifier=FakeLanguageIdentifier()), tree
    )
    assert isinstance(reader, TreeDocsReader)
    documents = {d.metadata["source_doc_id"]: d for d in reader.read_file("repo.tar")}
    assert set(documents) == {"reference/strlen.xml", "reference/broken.xml"}
    page = documents["reference/strlen.xml"]
    assert page.metadata["title"] == "strlen — Dizge uzunluğunu döndürür"
    assert page.text.startswith("Belirtilen `dizge` dizgesinin ğ uzunluğunu döndürür.")
    assert "echo strlen" not in page.text
    assert documents["reference/broken.xml"].metadata[REJECTION_KEY]["reason"] == "malformed"


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"entities": "../x.ent", "format": "tree", "markup": "docbook"}, "entities must"),
        ({"entities": "x.ent"}, "entities is for format tree"),
        ({"exclude": "bookinfo.xml"}, "exclude must"),
        ({"translation_path": "."}, "relative path"),
    ],
)
def test_tree_options(changes: dict[str, Any], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        check_options(options(**changes))
