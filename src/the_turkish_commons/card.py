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
from the_turkish_commons.core.minhash import BANDS, MIN_WORDS, NGRAM, ROWS
from the_turkish_commons.core.release import COMMONCRAWL_SOURCES, WEB_SOURCES

REPOSITORY = "https://github.com/The-Turkish-Commons/the-turkish-commons"
DOCS = f"{REPOSITORY}/blob/main/docs"
HUB_DATASET = "the-turkish-commons/the-turkish-commons"
"""The dataset repository on the Hugging Face Hub (decision F2-7)."""

COMPILATION_LICENSE = "CC-BY-SA-4.0"
"""The license of the compilation, the dataset card and the provenance records, in every release
(content policy, compilation license)."""


def attribution_line(name: str) -> str:
    """How to attribute the compilation of release ``name``, for example ``v0.2.6``."""
    return (
        f"The Turkish Commons ({name}), https://huggingface.co/datasets/{HUB_DATASET}, "
        f"{_cc_name(COMPILATION_LICENSE)}"
    )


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
    other_license_ids: tuple[str, ...] = ()
    """Further licenses some of the source's documents carry (each in its ``license``)."""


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
        license="Per domain (see Web pages): CC BY 4.0",
        license_id="CC-BY-4.0",
        doc="commoncrawl.md",
        notes=(
            "Text extracted with trafilatura; leftovers such as buttons, dates and contact lines "
            "can remain.",
            "Names and postal addresses on web pages are not masked; only e-mail addresses, "
            "phone numbers, IBANs and Turkish ID numbers are.",
        ),
    ),
    "fedora_docs_tr": SourceInfo(
        name="Fedora guides (Turkish translation)",
        home="https://docs.fedoraproject.org",
        license="CC BY-SA 4.0 or 3.0 (per document)",
        license_id="CC-BY-SA-4.0",
        other_license_ids=("CC-BY-SA-3.0",),
        doc="fedora-docs.md",
        notes=(
            "Human translation of the English Installation Guide and System Administrator's "
            "Guide (`is_translation`). Each page comes from one guide version, the one with the "
            "most translated text; code listings and image macros are left out. Project "
            "attributes such as `{PRODUCT}` or `{MAJOROS}`, defined outside the translation, "
            "stay as written. "
            "Attribution: Fedora Project; licensed by Red Hat.",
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
    "zemin": SourceInfo(
        name="Zemin: Edebiyat, Dil ve Kültür Araştırmaları",
        home="https://zemindergi.com",
        license="CC BY 4.0",
        license_id="CC-BY-4.0",
        doc="open-web.md",
        notes=(
            "Only source-classified research articles and research notes are considered. Book "
            "reviews, document editions, notices and corrections are excluded; quotations and "
            "participant-level personal data may still require page review.",
        ),
    ),
    "kilavuzlar": SourceInfo(
        name="Kılavuzlar by Süleyman Poyraz",
        home="https://zaryob.github.io/kilavuzlar/",
        license="CC BY-SA 4.0",
        license_id="CC-BY-SA-4.0",
        doc="open-web.md",
        notes=(
            "Current guide pages and overviews only; archived or unverified pages and site code "
            "are excluded. Prose blocks containing removed inline code are also omitted; "
            "the corpus is not a complete executable guide.",
        ),
    ),
    "opendata_kadikoy": SourceInfo(
        name="Kadıköy Open Data Portal descriptions",
        home="https://acikveri.kadikoy.bel.tr",
        license="CC BY 4.0",
        license_id="CC-BY-4.0",
        doc="open-web.md",
        notes=(
            "Human-written catalog descriptions from nonempty CKAN notes and portal guides only; "
            "metadata-only pages and dataset payloads are excluded. Short descriptions may carry "
            "quality flags.",
        ),
    ),
    "opendata_konya": SourceInfo(
        name="Konya Open Data Portal descriptions",
        home="https://acikveri.konya.bel.tr",
        license="CC BY 4.0",
        license_id="CC-BY-4.0",
        doc="open-web.md",
        notes=(
            "Human-written catalog descriptions and portal guides only; dataset payloads, API, "
            "ratings, revision and history paths are excluded. Requests use a 10-second interval.",
        ),
    ),
    "opendata_tuzla": SourceInfo(
        name="Tuzla Open Data Portal descriptions",
        home="https://veri.tuzla.bel.tr",
        license="CC BY 4.0",
        license_id="CC-BY-4.0",
        doc="open-web.md",
        notes=(
            "Human-written catalog descriptions and portal guides only; dataset payloads, API, "
            "ratings, revision and history paths are excluded. Requests use a 10-second interval.",
        ),
    ),
    "openstreetmap_wiki_tr": SourceInfo(
        name="OpenStreetMap Wiki, Turkish pages",
        home="https://wiki.openstreetmap.org",
        license="CC BY-SA 2.0",
        license_id="CC-BY-SA-2.0",
        doc="openstreetmap-wiki.md",
        notes=(
            "Namespace-0 pages prefixed `Tr:` from the allowed XML dump only. Media is stripped; "
            "incomplete lines containing omitted wiki constructs are dropped. Explicit translation "
            "notices are marked; unknown translation status remains null. Explicit machine "
            "translations are excluded. "
            "Third-party quotations may remain where no exception is marked on the page. Standard "
            "PII masking does not remove names or postal addresses; review samples and takedown "
            "requests remain important.",
        ),
    ),
}


_JOURNALS: tuple[tuple[str, str, str], ...] = (
    (
        "dede_korkut",
        "Dede Korkut Türk Dili ve Edebiyatı Araştırmaları Dergisi",
        "dedekorkutdergisi.com.tr",
    ),
    ("nesir", "Nesir: Journal of Literary Studies", "nesirdergisi.com"),
    (
        "language_and_awareness",
        "International Journal of Language and Awareness",
        "journals.gen.tr",
    ),
    ("turk_dunyasi_ve_turkce_ogretimi", "Türk Dünyası ve Türkçe Öğretimi", "tdtodergisi.com"),
    ("ijesos", "International Journal of Educational and Social Sciences", "ijesos.com"),
    ("turkad", "Türkiye Araştırmaları Dergisi", "turkad.org"),
    ("sosyal_gelisim", "Sosyal Gelişim Dergisi", "sosyalgelisimdergisi.com"),
    (
        "dil_ve_kultur_calismalari",
        "Disiplinlerarası Dil ve Kültür Çalışmaları",
        "dilkulturcalismalari.com",
    ),
    ("tdei", "Türk Dili ve Edebiyatı İncelemeleri Dergisi", "tdeidergisi.com"),
    ("burana", "BURANA - Türkoloji Araştırmaları Dergisi", "buranadergisi.com"),
    ("tamga", "TAMGA - Türkiye Göstergebilim Araştırmaları Dergisi", "e-tamga.com"),
    ("jomra", "Journal of the Music Research Association", "jomra.org"),
    ("ulakdil", "UlakDil", "ulakdil.com"),
    (
        "sublime_porte",
        "Sublime Porte: Journal of Studies in the Transmissions of Thought",
        "sublimeporte.org",
    ),
    ("turkeri", "Türkeri Dil ve Edebiyat Dergisi", "turkeridergisi.com"),
    ("balkan_spectrum", "Balkan Spectrum Journal", "balkansj.com"),
    ("ulakbilge", "Ulakbilge Sosyal Bilimler Dergisi", "ulakbilge.com"),
    ("idil", "idil Sanat ve Dil Dergisi", "idildergisi.com"),
    ("tead", "Türk Edebiyatları Araştırma Dergisi (TEAD)", "tea-der.com"),
    ("tarih_tetkikleri", "Tarih Tetkikleri Dergisi", "tarihtetkikleri.com"),
    ("sportif_bakis", "Sportif Bakış: Spor ve Eğitim Bilimleri Dergisi", "sportifbakis.com"),
    ("nortis", "Nortis Journal of Sports Sciences", "nortisjournal.com"),
    ("aharde", "Uluslararası Ahıska Araştırmaları Dergisi (AHARDE)", "aharde.com"),
    ("atlantis", "ATLANTİS Uluslararası Tarih Dergisi", "atlantistarih.com"),
    ("turmr", "Turkish Management Review", "turmr.com"),
)
"""Open-access journals read from their article PDFs (``journals.md``): key, name, host."""

_JOURNAL_NOTE = (
    "Research articles and notes only, read from the article's own PDF; each article page must "
    "carry its own {license} mark. References, abstracts in other languages, footnotes and "
    "tables are removed."
)
_JOURNAL_SCOPE: Mapping[str, str] = {
    "nortis": "Most articles are in English; only those listed and identified as Turkish are "
    "included.",
    "ated": "Articles from 2021 onward, which the journal licenses under CC BY-SA 4.0; earlier "
    "articles carry no license mark of their own and are left out.",
}
"""Scope notes of journals that need one, besides the note every journal gets."""


_STRICTER_NOTE = (
    "The journal's own license signals conflict (CC BY 4.0 on the articles, a ShareAlike "
    "condition or a CC BY-SA 4.0 link in its license text); TTC takes the stricter accepted "
    'license, CC BY-SA 4.0 (content policy, "Conflicting license signals").'
)


def _journal_notes(key: str, license_name: str) -> tuple[str, ...]:
    note = _JOURNAL_NOTE.format(license=license_name)
    return (note, _JOURNAL_SCOPE[key]) if key in _JOURNAL_SCOPE else (note,)


SOURCES = {
    **SOURCES,
    **{
        f"journal_{key}": SourceInfo(
            name=name,
            home=f"https://{host}",
            license="CC BY 4.0",
            license_id="CC-BY-4.0",
            doc="journals.md",
            notes=_journal_notes(key, "CC BY 4.0"),
        )
        for key, name, host in _JOURNALS
    },
    "journal_ated": SourceInfo(
        name="Araştırma Temelli Etkinlik Dergisi (ATED)",
        home="https://www.ated.info.tr",
        license="CC BY-SA 4.0",
        license_id="CC-BY-SA-4.0",
        doc="journals.md",
        notes=_journal_notes("ated", "CC BY-SA 4.0"),
    ),
    **{
        f"journal_{key}": SourceInfo(
            name=name,
            home=f"https://{host}",
            license="CC BY-SA 4.0",
            license_id="CC-BY-SA-4.0",
            doc="journals.md",
            notes=(*_journal_notes(key, "CC BY 4.0 or CC BY-SA 4.0"), _STRICTER_NOTE),
        )
        for key, name, host in (
            (
                "fsm",
                "FSM İlmî Araştırmalar İnsan ve Toplum Bilimleri Dergisi",
                "dergi.fsm.edu.tr",
            ),
            ("ibn_haldun", "İbn Haldun Çalışmaları", "journal.ihu.edu.tr"),
        )
    },
    "zenodo_tr": SourceInfo(
        name="Zenodo (open-access Turkish publications)",
        home="https://zenodo.org",
        license="CC BY 4.0 (per record)",
        license_id="CC-BY-4.0",
        doc="zenodo.md",
        notes=(
            "Each document carries the license of its own Zenodo record (`license`), the record "
            "page as `license_evidence` and the SHA-256 of the record as captured as "
            "`license_snapshot_sha256`. PDFs whose text states another license, or all rights "
            "reserved, are left out.",
        ),
        other_license_ids=("CC0-1.0", "CC-BY-SA-4.0", "CC-BY-3.0", "CC-BY-SA-3.0"),
    ),
    "zenodo_tr_2": SourceInfo(
        name="Zenodo (open-access Turkish publications, second list)",
        home="https://zenodo.org",
        license="CC BY 4.0 (per record)",
        license_id="CC-BY-4.0",
        doc="zenodo.md",
        notes=(
            "The second reviewed list of Zenodo records (v0.2.5), read like `zenodo_tr`: each "
            "document carries the license of its own record (`license`), the record page as "
            "`license_evidence` and the SHA-256 of the record as captured as "
            "`license_snapshot_sha256`. PDFs whose text states an NC or ND license, another "
            "license, or all rights reserved, are left out.",
            "Where a CC BY 4.0 record's PDF states CC BY-SA 4.0, the document carries CC BY-SA "
            "4.0 and is in the `cc_by_sa` subset (content policy, conflicting license signals).",
        ),
        other_license_ids=("CC0-1.0", "CC-BY-SA-4.0", "CC-BY-3.0", "CC-BY-SA-3.0"),
    ),
    "zenodo_tr_3": SourceInfo(
        name="Zenodo (open-access Turkish publications, third list)",
        home="https://zenodo.org",
        license="CC BY 4.0 (per record)",
        license_id="CC-BY-4.0",
        doc="zenodo.md",
        notes=(
            "The third reviewed list of Zenodo records (v0.2.6), read like `zenodo_tr`: each "
            "document carries the license of its own record (`license`), the record page as "
            "`license_evidence` and the SHA-256 of the record as captured as "
            "`license_snapshot_sha256`. PDFs whose text states an NC or ND license, another "
            "license, or all rights reserved, are left out.",
            "Where a CC BY 4.0 record's PDF states CC BY-SA 4.0, the document carries CC BY-SA "
            "4.0 and is in the `cc_by_sa` subset (content policy, conflicting license signals).",
        ),
        other_license_ids=("CC0-1.0", "CC-BY-SA-4.0", "CC-BY-3.0", "CC-BY-SA-3.0"),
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
        *_near_duplicate_lines(record, sources),
    ]
    if incremental := record.get("incremental"):
        parent = incremental["parent"]
        lines.append(
            f"- Additive release from {parent['name']} (commit `{parent['revision']}`). "
            f"All {parent['documents']:,} parent documents and shards are unchanged. "
            f"{incremental['added_documents']:,} documents were added. Parent documents "
            "always win ID, exact and MinHash candidate matches, regardless of rights priority; "
            "the stated rights ordering applies within the incoming batch. Parent processing "
            "and provenance are inherited."
        )
    lines += _translation_lines(sources)
    lines += _web_lines(record, sources)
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
        *_compilation_lines(str(record["name"])),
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
        f"be removed, follow the [takedown process]({DOCS}/takedown.md)"
        + (
            "; site owners can ask for their whole site to be left out the same way."
            if _web_sources(sources)
            else "."
        ),
        "",
        *_citation(record),
    ]
    return "\n".join(lines)


def _source_name(source_id: str) -> str:
    info = SOURCES.get(source_id)
    return info.name if info is not None else f"`{source_id}`"


def _scope(entry: Mapping[str, Any]) -> str:
    """The part of a reviewed domain its approval covers: hosts, then path rules."""
    hosts = entry.get("hosts") or [entry["domain"]]
    text = ", ".join(f"`{host}`" for host in hosts)
    if entry.get("include_paths"):
        text += " (only " + ", ".join(f"`{p}`" for p in entry["include_paths"]) + ")"
    if entry.get("exclude_paths"):
        text += " (not " + ", ".join(f"`{p}`" for p in entry["exclude_paths"]) + ")"
    return text


def _web_sources(sources: list[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    return [entry for entry in sources if entry["source_id"] in WEB_SOURCES]


def _commoncrawl_sources(sources: list[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    return [entry for entry in sources if entry["source_id"] in COMMONCRAWL_SOURCES]


def _near_duplicate_lines(record: Mapping[str, Any], sources: list[Mapping[str, Any]]) -> list[str]:
    """The processing bullets of the near-duplicate step and the web re-checks, if they ran."""
    settings: Mapping[str, Any] = record.get("near_duplicates") or {}
    lines = []
    if settings.get("enabled"):
        removed = sum(entry.get("near_duplicates", 0) for entry in sources)
        line = (
            f"- Near-duplicates are removed with MinHash (word {NGRAM}-grams, {BANDS} bands of "
            f"{ROWS} hashes) over the texts of at least {MIN_WORDS} words: texts that share "
            "a band form a cluster, and each cluster keeps one text, the one with the strongest "
            "rights basis, then one that is not from the web, then the smallest ID. "
            f"{removed:,} documents were removed."
        )
        exempt = [_source_name(name) for name in settings.get("exempt_sources", [])]
        if exempt:
            line += (
                " Texts of " + ", ".join(exempt) + " were not compared with each other (texts of "
                "one template), only with other sources."
            )
        lines.append(line)
    if settings.get("negative_index") is not None:
        excluded = sum(entry.get("excluded", 0) for entry in sources)
        lines.append(
            "- Web pages are also compared with text this dataset leaves out on purpose (such as "
            "Wikiquote and Wikinews); "
            + (f"{excluded:,} that matched were removed." if excluded else "none matched.")
        )
    withdrawn = sum(entry.get("not_approved", 0) for entry in sources)
    if withdrawn:
        lines.append(
            f"- {withdrawn:,} web pages were removed because their domain is no longer approved."
        )
    if lines:
        lines.append(
            "- The IDs of removed documents, with the reason, are in `rejections/` (never the "
            "text)."
        )
    return lines


def _translation_lines(sources: list[Mapping[str, Any]]) -> list[str]:
    """How many documents their source marks as translations, and from which sources."""
    marked = [entry for entry in sources if entry.get("translations")]
    if not marked:
        return []
    total = sum(entry["translations"] for entry in marked)
    names = ", ".join(
        f"{_source_name(entry['source_id'])} ({entry['translations']:,})" for entry in marked
    )
    return [
        "",
        "## Translations",
        "",
        f"{total:,} documents are human translations, as their source says "
        f"(`is_translation = true`): {names}. Filter on the field to keep only text first "
        "written in Turkish.",
    ]


def _web_lines(record: Mapping[str, Any], sources: list[Mapping[str, Any]]) -> list[str]:
    """The web section for Common Crawl and directly acquired licensed pages."""
    web = _web_sources(sources)
    if not web:
        return []
    crawls = sorted(
        {
            snapshot
            for entry in _commoncrawl_sources(sources)
            for snapshot in entry.get("snapshots", [])
        }
    )
    direct = [entry for entry in web if entry["source_id"] not in COMMONCRAWL_SOURCES]
    if direct:
        if crawls:
            introduction = (
                "Web text comes from two reviewed paths. Common Crawl pages ("
                + ", ".join(f"`{crawl}`" for crawl in crawls)
                + ") are limited to individually reviewed domains with a site-wide open license; "
                "news publishers, forums and other user content, Wikipedia mirrors and academic "
                "journal platforms are excluded. Each page must carry its license mark and must "
                "not be a news page. Its `warc_record`, `license_evidence` and "
                "`license_snapshot_sha256` preserve the crawl record and license evidence. The "
                "review records are in "
                f"[`configs/commoncrawl_domains.toml`]({REPOSITORY}/blob/main/configs/"
                "commoncrawl_domains.toml) and in `provenance/` "
                f"([Common Crawl method]({DOCS}/commoncrawl.md))."
            )
        else:
            introduction = (
                "Direct-source pages are included only under source-specific path, license and "
                "robots checks. Each document carries its source URL, license evidence and "
                "snapshot provenance."
            )
    else:
        introduction = (
            "Web pages come from Common Crawl ("
            + ", ".join(f"`{crawl}`" for crawl in crawls)
            + ") and only from domains that were reviewed one by one and approved. A domain is "
            "approved only if its owner states an open license for the whole site; news "
            "publishers, forums and other user content, Wikipedia mirrors and academic journal "
            "platforms are left out. Each page must also carry the license mark itself, and news "
            "pages are left out. The evidence for a review is the crawl's own copy of the site; "
            "no request was sent to the sites. Each web document's `warc_record` gives the Common "
            "Crawl record it was made from, and `license_evidence` and `license_snapshot_sha256` "
            "the license page and its copy in the crawl. The review records are in "
            f"[`configs/commoncrawl_domains.toml`]({REPOSITORY}/blob/main/configs/"
            "commoncrawl_domains.toml) and in `provenance/` "
            f"([web source]({DOCS}/commoncrawl.md))."
        )
    if direct:
        removal = (
            "**Removal requests.** Site owners and rightsholders can use the "
            f"[takedown process]({DOCS}/takedown.md). Common Crawl domains are checked against "
            "current review records; removal of a previously released direct-source page "
            "requires a corrective release."
        )
    else:
        removal = (
            "**Site owners.** To have a site left out, write to the address in the "
            f"[takedown process]({DOCS}/takedown.md). The domain's approval is withdrawn "
            "(`owner_request`), and every release checks its web pages against the review "
            "records again, so the site's pages leave with the next release."
        )
    lines = [
        "",
        "## Web pages",
        "",
        introduction,
    ]
    if direct:
        lines.append(
            "Directly acquired pages come only from source-specific paths, content kinds and "
            "license marks recorded in each document's `license_evidence`; the acquisition "
            "tool checks the pinned robots.txt rules and source request interval. See "
            f"[open web methods]({DOCS}/open-web.md) and "
            f"[OpenStreetMap Wiki method]({DOCS}/openstreetmap-wiki.md)."
        )
    domains: list[Mapping[str, Any]] = record.get("web_domains", [])
    if domains:
        lines += [
            "",
            "| Site | Owner | License | Crawl reviewed | Approved | Documents |",
            "|---|---|---|---|---|---|",
        ]
        for entry in domains:
            rule = license_rule(entry["license"])
            license_text = (
                f"[{entry['license']}]({rule.license_url})"
                if rule is not None and rule.license_url
                else entry["license"]
            )
            lines.append(
                f"| {_scope(entry)} | {entry['owner']} | {license_text} | "
                f"`{entry['crawl']}` | {entry['approved']} | {entry['documents']:,} |"
            )
    lines += [
        "",
        "**AI opt-outs.** A site or page with a detected AI-training/TDM opt-out is excluded. "
        "Checks include AI crawler rules and content signals in robots.txt, page-level `noai` "
        "and `X-Robots-Tag` headers, and `tdm-reservation: 1` "
        f"([web signals]({DOCS}/web-signals.md)).",
        "",
        removal,
    ]
    return lines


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


def _compilation_lines(name: str) -> list[str]:
    """The compilation license and how to attribute the release."""
    rule = license_rule(COMPILATION_LICENSE)
    license_name = _cc_name(COMPILATION_LICENSE)
    linked = f"[{license_name}]({rule.license_url})" if rule and rule.license_url else license_name
    return [
        "The Turkish Commons as a compilation (the selection and arrangement of the documents, "
        "and any database right in them), this dataset card and the provenance records are "
        f"licensed under {linked}, in every release. Attribute it as:",
        "",
        f"> {attribution_line(name)}",
        "",
        "Each document keeps its own license or legal status: `cc_by` documents their CC BY "
        "license, `cc_by_sa` documents their CC BY-SA license, and `pd_official` documents the "
        "public domain or Article 31 of the Turkish Copyright Law (FSEK). The compilation "
        "license adds no conditions to the documents and claims no rights in public-domain or "
        "official texts. Whoever redistributes the compilation, or a substantial part of it, "
        f"shares that compilation layer under {license_name}; single documents, and text taken "
        "from their sources, keep only their own terms. The code that builds the dataset is "
        f"licensed under the [Apache License 2.0]({REPOSITORY}/blob/main/LICENSE).",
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
        if info is None:
            continue
        for license_id in (info.license_id, *info.other_license_ids):
            rule = license_rule(license_id)
            if license_id in texts or rule is None or not rule.license_url:
                continue
            texts[license_id] = (_license_name(license_id, info), rule.license_url)
    return list(texts.values())


def _license_name(license_id: str, info: SourceInfo) -> str:
    """The name of a license, from its ID, or the source's own name for it."""
    if license_id == "CC0-1.0":
        return "CC0 1.0"
    if license_id == CC_BY_2_0_FR:
        return "CC BY 2.0 FR"
    if license_id.startswith("CC-"):
        return _cc_name(license_id)
    return info.license


def _cc_name(license_id: str) -> str:
    """``CC-BY-SA-4.0`` -> ``CC BY-SA 4.0``."""
    parts = license_id.split("-")
    return f"CC {'-'.join(parts[1:-1])} {parts[-1]}"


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
