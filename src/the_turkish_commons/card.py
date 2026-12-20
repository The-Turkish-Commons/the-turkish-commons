"""The dataset card (``README.md``) of a release, written from its ``release.json`` record.

The card is meant for the Hugging Face dataset repository: YAML metadata with one
configuration per subset, then the sources, counts, fields, processing, known
limitations, license obligations and the takedown process. Facts about each source
are kept in ``SOURCES``; counts come from the record.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from the_turkish_commons.core.licenses import CC_BY_2_0_FR, FSEK_31, PUBLIC_DOMAIN, license_rule

REPOSITORY = "https://github.com/The-Turkish-Commons/the-turkish-commons"
DOCS = f"{REPOSITORY}/blob/main/docs"
HUB_DATASET = "the-turkish-commons/the-turkish-commons"
"""The dataset repository on the Hugging Face Hub (decision F2-7)."""


@dataclass(frozen=True)
class SourceInfo:
    name: str
    home: str
    license: str
    license_id: str
    """ID of the license in ``core.licenses``; the card links its legal text from there."""
    doc: str
    """File under ``docs/`` that describes the source's extraction."""
    notes: tuple[str, ...] = ()
    """Known limitations."""


SOURCES: Mapping[str, SourceInfo] = {
    "wikipedia_tr": SourceInfo(
        name="Turkish Wikipedia",
        home="https://tr.wikipedia.org",
        license="CC BY-SA 4.0",
        license_id="CC-BY-SA-4.0",
        doc="wikipedia.md",
        notes=(
            "Biographies of living people are left out.",
            "Reference lists, external links and similar closing sections are cut.",
            "Tables written in wikitext are converted to Markdown; tables that templates "
            "generate (such as population tables) are missing.",
            "`wrong_language` is also set on Turkish pages that are mostly a list of foreign "
            "names (districts of a German county, species of a genus); filter on it with care.",
            "23 pages that write a formula in templates also hold a flat copy of it "
            "without TeX (Euler's formula, lists of integrals).",
            "Some tables (Formula 1 standings, filmographies) end with an empty `Kaynak:` row "
            "where their reference note was cut.",
            "Numeric superscripts (`km²`, `10⁻¹⁴`) are restored from the `<sup>` tags of the "
            "wikitext only where the text around them matches; where it does not (some long "
            "tables of powers), the exponent stays as plain digits. Formulas in `$…$` keep the "
            "source's `^`.",
        ),
    ),
    "wiktionary_tr": SourceInfo(
        name="Turkish Wiktionary",
        home="https://tr.wiktionary.org",
        license="CC BY-SA 4.0",
        license_id="CC-BY-SA-4.0",
        doc="wiktionary.md",
        notes=(
            "Only definitions and editor examples are kept: quotations from published works "
            "and example sentences without clear markup are dropped.",
            "Most entries are inflected forms, marked with `doc_type = inflected_form`.",
        ),
    ),
    "tatoeba": SourceInfo(
        name="Tatoeba, Turkish sentences",
        home="https://tatoeba.org",
        license="CC BY 2.0 FR",
        license_id=CC_BY_2_0_FR,
        doc="tatoeba.md",
        notes=(
            "One document per sentence; sentences flagged with a license problem are left out.",
        ),
    ),
    "wikibooks_tr": SourceInfo(
        name="Turkish Wikibooks",
        home="https://tr.wikibooks.org",
        license="CC BY-SA 4.0",
        license_id="CC-BY-SA-4.0",
        doc="wikibooks.md",
        notes=(
            "Books, the cookbook and the children's books; printable copies, redirects and "
            "a few excluded books are left out, and navigation lines are removed. Pages with "
            "no prose (tables of contents, lists of names, empty stubs, pages of only code or "
            "only links) are left out too.",
            "Pages of language courses are tagged `language_lesson`; they mix Turkish with "
            "the language taught.",
        ),
    ),
    "wikivoyage_tr": SourceInfo(
        name="Turkish Wikivoyage",
        home="https://tr.wikivoyage.org",
        license="CC BY-SA 4.0",
        license_id="CC-BY-SA-4.0",
        doc="wikivoyage.md",
        notes=(
            "Travel guide pages; the main page and disambiguation pages are left out. "
            "Coordinates rendered by listing and marker templates are removed and listing "
            "phone numbers are masked.",
        ),
    ),
    "godot_docs_tr": SourceInfo(
        name="Godot Engine documentation (Turkish translation)",
        home="https://github.com/godotengine/godot-docs-l10n",
        license="CC BY 3.0",
        license_id="CC-BY-3.0",
        doc="oss-docs.md",
        notes=(
            "Human translation of the English documentation (`is_translation`); fuzzy, "
            "untranslated and unchanged entries are left out. Attribution: Juan Linietsky, "
            "Ariel Manzur and the Godot community.",
        ),
    ),
    "comprehensive_rust_tr": SourceInfo(
        name="Comprehensive Rust (Turkish translation)",
        home="https://github.com/google/comprehensive-rust",
        license="CC BY 4.0",
        license_id="CC-BY-4.0",
        doc="oss-docs.md",
        notes=(
            "Human translation of the English course text (`is_translation`); text from code "
            "samples (comments, strings), which are Apache-2.0, is left out.",
        ),
    ),
    "commoncrawl": SourceInfo(
        name="Web pages from Common Crawl (approved domains)",
        home="https://commoncrawl.org",
        license="Per domain: CC BY 4.0 (acikveri.bizizmir.com)",
        license_id="CC-BY-4.0",
        doc="commoncrawl.md",
        notes=(
            "Only domains whose license the user approved after a review of their Common Crawl "
            "copies; each page must still carry the license mark itself. Pages with AI opt-out "
            "signals and news pages are left out. Text extracted with trafilatura; leftovers "
            "such as buttons and dates can remain.",
        ),
    ),
    "react_docs_tr": SourceInfo(
        name="React documentation (Turkish translation)",
        home="https://github.com/reactjs/tr.react.dev",
        license="CC BY 4.0",
        license_id="CC-BY-4.0",
        doc="oss-docs.md",
        notes=(
            "Human translation of the English documentation (`is_translation`). The translation "
            "is partial: only the blocks that GlotLID reads as Turkish are kept, and pages with "
            "none are left out. Code blocks, sandboxes and team pages are removed.",
        ),
    ),
    "php_manual_tr": SourceInfo(
        name="PHP manual (Turkish translation)",
        home="https://github.com/php/doc-tr",
        license="CC BY 3.0 or later",
        license_id="CC-BY-3.0",
        doc="oss-docs.md",
        notes=(
            "Human translation of the English manual (`is_translation`). Code examples and "
            "synopses are removed; only the blocks that GlotLID reads as Turkish are kept. "
            "Attribution: PHP Belgelendirme Grubu (PHP Documentation Group).",
        ),
    ),
    "wikisource_tr": SourceInfo(
        name="Turkish Wikisource",
        home="https://tr.wikisource.org",
        license="Public domain in Turkey: the term of FSEK article 27, 70 years from the end of "
        "the year of the author's death (or of first publication, if later), ended before the "
        "snapshot year",
        license_id=PUBLIC_DOMAIN,
        doc="wikisource.md",
        notes=(
            "Only works on a reviewed list are included; each work's copyright status was "
            "checked by hand. Translations are left out.",
            "Text running over a page break is joined; a suffix printed alone on the next page "
            "can stay a separate word (`sıraların da`).",
            "Footnotes are left out: a transcription's notes may be an editor's or a "
            "contributor's rather than the author's.",
        ),
    ),
    "mevzuat": SourceInfo(
        name="Turkish legislation (mevzuat.gov.tr)",
        home="https://www.mevzuat.gov.tr",
        license="Official texts, free to use under Article 31 of the Turkish Copyright Law (FSEK)",
        license_id=FSEK_31,
        doc="mevzuat.md",
        notes=(
            "Laws, regulations, communiqués and presidential circulars as consolidated on "
            "mevzuat.gov.tr; the Constitution and the rules of procedure of parliament and "
            "the high courts are not included.",
            "Documents whose text is only an image, or whose PDF text layer cannot be read "
            "(most presidential circulars), are missing, as are pages that hold only a title "
            "and index lines.",
            "Some older texts keep letter-spaced words (`T O P L A M`) as the source spaces "
            "them. Laws, tüzük and the regulations of the Council of Ministers and of the "
            "Presidency keep their identity block (number, dates, Official Gazette) as lines at "
            "the start; other regulations and communiqués have none in the source.",
            "Forms and annexed schedules (application forms, rate schedules) keep the source's "
            "layout: empty form fields make sparse tables, and some schedules are flat lines. "
            "In long lists set as tables, section captions stay as rows of the table. A cell "
            "written over several lines in the source can keep a `; ` inside a phrase "
            "(`Dondurulmuş Meyve; ve sebze`).",
        ),
    ),
}

SUBSETS: Mapping[str, str] = {
    "pd_official": "Public-domain and official texts. No attribution is required, though naming "
    "the source is good practice.",
    "cc0": "CC0 1.0. No conditions.",
    "cc_by": "CC BY licenses. Reuse requires attribution: each document's `attribution` and "
    "`url`, and the license.",
    "cc_by_sa": "CC BY-SA licenses. Reuse requires attribution, and adaptations must be shared "
    "under the same license.",
}

FIELDS: tuple[tuple[str, str], ...] = (
    ("id", "Stable document ID"),
    ("text", "The text; Markdown headings, lists and tables where the source has them"),
    ("source_id", "Source (`wikipedia_tr`, `wiktionary_tr`, `tatoeba`, `mevzuat`, ...)"),
    ("source_doc_id", "ID in the source"),
    ("url", "Address of the document in the source"),
    ("title", "Title, if the source has one"),
    ("snapshot", "Dump or snapshot the document comes from"),
    ("fetch_date", "Download date"),
    ("content_sha256", "SHA-256 of the source content the document was made from, as taken"),
    (
        "warc_record",
        "Web documents: the Common Crawl WARC record they were made from (file, offset, length, "
        "record ID); null for other sources",
    ),
    ("rights_basis", "`public_domain`, `official_text` or `open_license`"),
    ("license", "SPDX identifier or `LicenseRef-*`"),
    ("license_url", "Address of the license's legal text; null if it has none"),
    ("license_evidence", "What the license claim rests on"),
    ("license_snapshot_sha256", "SHA-256 of the dated copy of the `license_evidence` page"),
    ("attribution", "Attribution required by CC BY and CC BY-SA licenses"),
    ("doc_type", "Document type, e.g. legislation type or `inflected_form`"),
    ("rg_section", "Official Gazette section"),
    (
        "is_translation",
        "`true` if the source says the document is a translation; null if it does not say",
    ),
    ("lang", "Most likely language (e.g. `tur_Latn`); null if identification did not run"),
    ("lang_score", "Probability of `lang`"),
    ("lid_score", "Probability of Turkish (`tur_Latn`)"),
    ("non_latin_ratio", "Share of letters that are not in Latin script"),
    ("pii_redactions", "Personal data masked: type and count"),
    ("quality_flags", "Checks the document was flagged by but kept"),
    ("pipeline_version", "Git commit of the code that wrote the document"),
)


def dataset_card(record: Mapping[str, Any]) -> str:
    """The card of a release, from its ``release.json`` record."""
    subsets: Mapping[str, Mapping[str, int]] = record["subsets"]
    sources: list[Mapping[str, Any]] = record["sources"]
    documents = sum(entry["documents"] for entry in subsets.values())
    characters = sum(entry["characters"] for entry in subsets.values())
    duplicates = sum(entry["duplicates"] for entry in subsets.values())
    words = sum(entry.get("words", 0) for entry in subsets.values())
    scored = sum(entry.get("lid_scored", 0) for entry in sources)
    lines = [
        "---",
        "pretty_name: The Turkish Commons",
        "language:",
        "- tr",
        "license: other",
        "license_name: mixed-open",
        f"license_link: {DOCS}/content-policy.md",
        "task_categories:",
        "- text-generation",
        "size_categories:",
        f"- {_size_category(documents)}",
        "configs:",
    ]
    # One configuration per subset that has documents: a configuration whose files are all
    # gone would not load. Files are <subset>/<source_id>/<file> (the_turkish_commons.layout).
    for subset in _published(subsets):
        lines += [f"- config_name: {subset}", f"  data_files: {subset}/*/*.parquet"]
    lines += [
        "---",
        "",
        f"# The Turkish Commons {record['name']}",
        "",
        "Turkish text that may be shared: public-domain and official texts and openly licensed "
        f"text, with the provenance and license of every document. Built with the pipelines in "
        f"[{REPOSITORY.removeprefix('https://')}]({REPOSITORY}); this card was written by "
        "`ttc release` from the release record (`release.json`).",
        "",
        f"This release has {documents:,} documents and {characters:,} characters of text"
        + (f" ({words:,} words, counted between spaces)." if words else "."),
        "",
        "## Subsets",
        "",
        "Each configuration holds the documents of one kind of license; use them separately or "
        "together according to their terms.",
        "",
        "| Configuration | Documents | Words | Characters | Terms |",
        "|---|---|---|---|---|",
    ]
    for subset in sorted(subsets):
        counts = subsets[subset]
        terms = SUBSETS.get(subset, "")
        lines.append(
            f"| `{subset}` | {counts['documents']:,} | {_count(counts, 'words')} | "
            f"{counts['characters']:,} | {terms} |"
        )
    lines += [
        "",
        "## Sources",
        "",
        "| Source | Configuration | Snapshot | Documents | Words | Characters | License |",
        "|---|---|---|---|---|---|---|",
    ]
    for entry in sources:
        info = SOURCES.get(entry["source_id"])
        name = f"[{info.name}]({info.home})" if info else f"`{entry['source_id']}`"
        license_text = _linked_license(info) if info else ""
        snapshot = ", ".join(f"`{value}`" for value in entry.get("snapshots", []))
        lines.append(
            f"| {name} | `{entry['subset']}` | {snapshot} | {entry['documents']:,} | "
            f"{_count(entry, 'words')} | {entry['characters']:,} | {license_text} |"
        )
    lines += _loading(subsets, sources)
    lines += ["", "## Fields", "", "| Field | Content |", "|---|---|"]
    lines += [f"| `{name}` | {content} |" for name, content in FIELDS]
    lines += [
        "",
        "## Processing",
        "",
        "Each source has its own extraction, described in the repository: "
        + ", ".join(
            f"[{SOURCES[entry['source_id']].name}]({DOCS}/{SOURCES[entry['source_id']].doc})"
            for entry in sources
            if entry["source_id"] in SOURCES
        )
        + f". Then every document goes through the same steps ([pipeline]({DOCS}/pipeline.md)):",
        "",
        "- Text repair (ftfy) and Unicode NFC normalization; invisible and direction-control "
        "characters are removed.",
        "- E-mail addresses, phone numbers, IBANs and Turkish ID numbers are masked; the counts "
        "are in `pii_redactions`.",
        "- Text in other scripts is kept and measured (`non_latin_ratio`); paragraphs mostly in "
        "another script are flagged `non_latin_paragraph`.",
        (
            f"- Language identification (GlotLID) scored all {documents:,} documents (`lang`, "
            "`lang_score`, `lid_score`)."
            if scored == documents
            else f"- Language identification (GlotLID) scored {scored:,} of the {documents:,} "
            "documents (`lang`, `lang_score`, `lid_score`); in the others these fields are null."
            if scored
            else "- Language identification did not run for this release: `lang`, `lang_score` "
            "and `lid_score` are null."
        ),
        "- Each document is checked against the schema before it is written.",
        "- At release, a document with a title gets a `# <title>` heading, unless its text "
        "already opens with the title. Then texts that are exactly the same are kept once: "
        f"{duplicates:,} copies were removed. The copy with the strongest rights basis is "
        "kept, then the one with the smallest ID.",
    ]
    notes = [
        f"- {info.name}: {note}"
        for entry in sources
        if (info := SOURCES.get(entry["source_id"])) is not None
        for note in info.notes
    ]
    flag_counts: list[Mapping[str, Any]] = record.get("quality_flags", [])
    if flag_counts:
        lines += [
            "",
            "## Quality flags",
            "",
            "Documents that a check flagged but kept carry the flag in `quality_flags`; filter "
            "on them as your use needs.",
            "",
            "| Source | Flag | Documents |",
            "|---|---|---|",
        ]
        for entry in flag_counts:
            info = SOURCES.get(entry["source_id"])
            name = info.name if info else f"`{entry['source_id']}`"
            lines.append(f"| {name} | `{entry['flag']}` | {entry['documents']:,} |")
    if notes:
        lines += ["", "## Known limitations", "", *notes]
    lines += [
        "",
        "## Licenses and attribution",
        "",
        "Every document carries its `license`, the address of the license's text "
        "(`license_url`), `license_evidence` and, where the license asks for it, its "
        "`attribution`. When you redistribute documents of the `cc_by` or `cc_by_sa` "
        "configurations, keep their attribution and URL and name the license; adaptations of "
        "`cc_by_sa` documents must be shared under the same license. The rules for what may "
        f"enter the dataset are in the [content policy]({DOCS}/content-policy.md).",
        "",
        "Where the license rests on a web page, the run that took the documents kept a dated "
        "copy of the page: `license_snapshot_sha256` identifies the copy, and "
        "`content_sha256` the source content each document was made from. The records of the "
        "copies and of the runs are in the `provenance/` folder of this repository "
        f"([provenance records]({DOCS}/provenance.md)).",
        "",
        "The documents differ from their sources: they were extracted from the source markup, "
        "normalized and had personal data masked, and some parts were left out, as the processing "
        "and known limitations above describe.",
    ]
    license_texts = _license_texts(sources)
    if license_texts:
        lines += [
            "",
            "License texts: "
            + ", ".join(f"[{name}]({url})" for name, url in license_texts)
            + ". Give the license, or its address, with the documents you share.",
        ]
    lines += [
        "",
        "## Personal data and takedown",
        "",
        "Personal data is masked where the filters can find it, and biographies of living "
        "people are left out of Wikipedia, but mistakes are possible. To ask for a document to "
        f"be removed, follow the [takedown process]({DOCS}/takedown.md).",
        "",
        *_citation(record),
    ]
    return "\n".join(lines)


def _citation(record: Mapping[str, Any]) -> list[str]:
    """A BibTeX entry for the release; the sources are credited as their licenses ask."""
    name = str(record["name"])
    key = "the_turkish_commons_" + re.sub(r"[^0-9A-Za-z]+", "_", name).strip("_")
    year = str(record.get("created_at", ""))[:4]
    return [
        "## Citation",
        "",
        "If you use this dataset, cite the release, and credit the sources as their licenses "
        "require (see Licenses and attribution above):",
        "",
        "```bibtex",
        f"@misc{{{key},",
        "  title        = {The Turkish Commons},",
        "  author       = {{The Turkish Commons contributors}},",
        *([f"  year         = {{{year}}},"] if year.isdigit() else []),
        f"  howpublished = {{\\url{{https://huggingface.co/datasets/{HUB_DATASET}}}}},",
        f"  note         = {{Release {name}}}",
        "}",
        "```",
        "",
    ]


def _published(subsets: Mapping[str, Mapping[str, int]]) -> list[str]:
    """The subsets that have documents, sorted."""
    return sorted(subset for subset, counts in subsets.items() if counts["documents"])


def _loading(
    subsets: Mapping[str, Mapping[str, int]], sources: list[Mapping[str, Any]]
) -> list[str]:
    """How to load a configuration, one source, or several configurations."""
    published = _published(subsets)
    if not published:
        return []
    kept = [entry for entry in sources if entry["documents"]]
    largest = max(kept, key=lambda entry: (entry["characters"], entry["source_id"]))
    folder = f"{largest['subset']}/{largest['source_id']}"
    lines = [
        "",
        "## Loading",
        "",
        "There is no default configuration: choose the license terms you load.",
        "",
        "```python",
        "from datasets import load_dataset",
        "",
        f'ds = load_dataset("{HUB_DATASET}", "{published[0]}", split="train")',
        "```",
        "",
        "Files are stored as `<configuration>/<source_id>/<file>.parquet`, so one source can be "
        "loaded, or downloaded, alone:",
        "",
        "```python",
        f'ds = load_dataset("{HUB_DATASET}", data_dir="{folder}", split="train")',
        "```",
    ]
    if len(published) > 1:
        files = ", ".join(f'"{subset}/*/*.parquet"' for subset in published[:2])
        lines += [
            "",
            "To load several configurations together, list their files; each document keeps the "
            "terms of its own license:",
            "",
            "```python",
            f'ds = load_dataset("{HUB_DATASET}", data_files=[{files}], split="train")',
            "```",
        ]
    return lines


def _license_url(info: SourceInfo) -> str | None:
    rule = license_rule(info.license_id)
    return rule.license_url if rule is not None else None


def _linked_license(info: SourceInfo) -> str:
    """The source's license, linked to its legal text where it has one."""
    url = _license_url(info)
    return f"[{info.license}]({url})" if url else info.license


def _license_texts(sources: list[Mapping[str, Any]]) -> list[tuple[str, str]]:
    """Name and legal text address of each license of the release's sources, once each."""
    texts: dict[str, tuple[str, str]] = {}
    for entry in sources:
        info = SOURCES.get(entry["source_id"])
        if info is None or info.license_id in texts:
            continue
        url = _license_url(info)
        if url:
            texts[info.license_id] = (info.license, url)
    return list(texts.values())


def _count(entry: Mapping[str, Any], name: str) -> str:
    """A count of the record, or a dash in a record written before it was counted."""
    return f"{entry[name]:,}" if name in entry else "-"


def _size_category(documents: int) -> str:
    bounds = [(1_000, "n<1K"), (10_000, "1K<n<10K"), (100_000, "10K<n<100K")]
    bounds += [(1_000_000, "100K<n<1M"), (10_000_000, "1M<n<10M"), (100_000_000, "10M<n<100M")]
    for bound, label in bounds:
        if documents < bound:
            return label
    return "100M<n<1B"
