"""Turkish translations of Fedora's guides (``docs/fedora-docs.md``; plan §9.2).

The run input is the tar that ``ttc fedora-pack`` writes (``sources.fedora_fetch``):
``manifest.json`` first, then the translation ``.po`` files of the Installation Guide and the
System Administrator's Guide. Each file is a page of one version of a guide (``f26`` ...
``f40``, ``rawhide``). Versions repeat most pages, so for each page of a guide one version's
file is read: the one with the most words of usable translation, and of equal ones the newest
(``fNN`` by number, ``rawhide`` after all of them, ``main`` or ``master`` before them). The
newest versions are often barely translated, so the newest file alone would lose most of the
translation (``docs/fedora-docs.md``).

Each page of the original with at least one usable translation becomes a document
(``core.po``; entries of listings, passthrough blocks and image macros are ``non_prose``).
Inline AsciiDoc is turned into plain text (``core.doc_markup.asciidoc_inline``) and entries
are joined with blank lines. ``title`` is the page's level-0 title when it is translated;
``source_doc_id`` is ``<guide>/<version>/<original file>``; ``url`` the translation file at the
commit; ``license``, ``license_evidence`` and ``license_snapshot_sha256`` come from the manifest:
the license each version's own Legal Notice page names, that page's address and SHA-256. The
Legal Notice pages themselves are rejected as ``legal_notice``; a page with fewer than 10 words
outside its section and block titles (po4a ``type: Title`` or ``type: Block title``) per title,
or none, as ``headings_only``, since a list of headings is not text (hand check of 2026-12-20,
``BODY_WORDS_PER_HEADING``); a page whose text is empty after markup removal as ``empty_text``.
``is_translation`` is true.

Option: ``source_id`` (``fedora_docs_tr``).
"""

from __future__ import annotations

import json
import re
import tarfile
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any

from datatrove.data import Document
from datatrove.pipeline.readers.jsonl import JsonlReader

from the_turkish_commons.core.decision import is_valid_label
from the_turkish_commons.core.doc_markup import asciidoc_inline
from the_turkish_commons.core.ids import content_sha256, document_id
from the_turkish_commons.core.licenses import RightsBasis, license_rule
from the_turkish_commons.core.po import PoEntry, parse_po, translated_pages
from the_turkish_commons.dt.steps import READER_STEP, mark_rejected
from the_turkish_commons.sources.fedora_fetch import MANIFEST, MANIFEST_FORMAT
from the_turkish_commons.sources.registry import SourceInputs, SourceSpec

DOC_TYPE = "documentation"
REQUIRED = frozenset({"source_id"})
_FEDORA_VERSION = re.compile(r"^f(\d+)$")
_TITLE = "type: Title ="
_HEADING_TYPES = ("type: Title ", "type: Block title")
BODY_WORDS_PER_HEADING = 10
"""A page needs at least this many words outside its section and block titles for each title,
and at least one: pages that are mostly a list of untranslated sections' headings are not text
(hand check of 2026-12-20; the rule rejects the 10 pages judged unclear and keeps the 19 judged
good and the one left without a verdict)."""
_RECORD_KEYS = frozenset(
    {
        "path",
        "origin",
        "project",
        "version",
        "page",
        "url",
        "snapshot",
        "fetch_date",
        "sha256",
        "license",
        "license_evidence",
        "license_snapshot_sha256",
        "attribution",
    }
)


def version_order(version: str) -> tuple[int, int]:
    """Sort key of a version: ``main``/``master`` < ``f26`` < ... < ``f40`` < ``rawhide``."""
    match = _FEDORA_VERSION.match(version)
    if match:
        return (2, int(match.group(1)))
    return (3, 0) if version == "rawhide" else (1, 0)


def best_files(
    records: Sequence[Mapping[str, Any]], words: Mapping[str, int]
) -> list[Mapping[str, Any]]:
    """For each (project, page), the record with the most usable words (``words`` by path),
    then the newest version; in manifest order."""
    best: dict[tuple[str, str], Mapping[str, Any]] = {}

    def rank(record: Mapping[str, Any]) -> tuple[int, tuple[int, int], str]:
        return words.get(record["path"], 0), version_order(record["version"]), record["version"]

    for record in records:
        key = (record["project"], record["page"])
        current = best.get(key)
        if current is None or rank(record) > rank(current):
            best[key] = record
    chosen = {id(record) for record in best.values()}
    return [record for record in records if id(record) in chosen]


def read_manifest(archive: tarfile.TarFile) -> list[dict[str, Any]]:
    member = archive.next()
    if member is None or member.name != MANIFEST:
        raise ValueError(f"the first member of the input must be {MANIFEST}")
    handle = archive.extractfile(member)
    if handle is None:  # pragma: no cover - a regular file always extracts
        raise ValueError(f"cannot read {MANIFEST}")
    data = json.loads(handle.read().decode("utf-8"))
    if data.get("format") != MANIFEST_FORMAT:
        raise ValueError(f"{MANIFEST}: format must be {MANIFEST_FORMAT!r}")
    records: list[dict[str, Any]] = data["files"]
    for record in records:
        missing = _RECORD_KEYS - record.keys()
        if missing:
            raise ValueError(f"{MANIFEST}: {record.get('path')!r} lacks {sorted(missing)}")
        rule = license_rule(record["license"])
        if rule is None or rule.rights_basis is not RightsBasis.OPEN_LICENSE:
            raise ValueError(f"{record['path']}: license {record['license']!r} is not allowed")
    return records


class FedoraDocsReader(JsonlReader):
    """Read the packed translation files into one document per page (module docstring)."""

    name = "ttc:fedora_docs"

    def __init__(self, raw_dir: str | Path, paths_file: str | Path, options: Mapping[str, Any]):
        super().__init__(
            str(raw_dir), paths_file=str(paths_file), compression=None, add_file_path=False
        )
        self.options = dict(options)

    def read_file(self, filepath: str) -> Iterator[Document]:  # type: ignore[override]
        with (
            self.data_folder.open(filepath, "rb") as handle,
            tarfile.open(fileobj=handle, mode="r:") as archive,
        ):
            records = read_manifest(archive)
            members = {m.name: m for m in archive if m.isfile()}
            texts: dict[str, str] = {}
            words: dict[str, int] = {}
            for record in records:
                member = members.get(record["path"])
                if member is None:
                    raise ValueError(f"{record['path']} is in the manifest but not in the tar")
                extracted = archive.extractfile(member)
                if extracted is None:  # pragma: no cover
                    raise ValueError(f"cannot read {record['path']}")
                raw_bytes = extracted.read()
                if content_sha256(raw_bytes) != record["sha256"]:
                    raise ValueError(f"{record['path']}: SHA-256 differs from the manifest")
                text = raw_bytes.decode("utf-8")
                texts[record["path"]] = text
                words[record["path"]] = sum(
                    len(entry.msgstr.split())
                    for page in translated_pages(parse_po(text), {})
                    for entry in page.entries
                )
            chosen = best_files(records, words)
            self.stat_update("files", value=len(records))
            self.stat_update("files_other_version", value=len(records) - len(chosen))
            seen: set[str] = set()
            for page_file in chosen:
                yield from self._documents(page_file, texts[page_file["path"]], seen)

    def _documents(
        self, record: Mapping[str, Any], text: str, seen: set[str]
    ) -> Iterator[Document]:
        skipped: dict[str, int] = {}
        pages = translated_pages(parse_po(text), skipped)
        for reason, count in skipped.items():
            self.stat_update(f"entry_{reason}", value=count)
        for page in pages:
            source_file = page.source_file.removeprefix("./")
            source_doc_id = f"{record['project']}/{record['version']}/{source_file}"
            if source_doc_id in seen:
                self.stat_update("page_repeated")
                continue
            seen.add(source_doc_id)
            self.stat_update("entries_used", value=len(page.entries))
            paragraphs = [asciidoc_inline(entry.msgstr) for entry in page.entries]
            body = "\n\n".join(p for p in paragraphs if p)
            raw = "\n\n".join(entry.msgstr for entry in page.entries)
            document = _document(self.options, record, source_doc_id, _title(page.entries), raw)
            document.text = body
            if source_file.endswith("_partials/Legal_Notice.adoc"):
                self.stat_update("legal_notice")
                mark_rejected(document, READER_STEP, "legal_notice", None)
            elif _headings_only(page.entries):
                self.stat_update("headings_only")
                mark_rejected(document, READER_STEP, "headings_only", None)
            elif not body.strip():
                mark_rejected(document, READER_STEP, "empty_text", None)
            yield document


def _is_heading(entry: PoEntry) -> bool:
    """Whether po4a marks the entry as a section or block title."""
    return any(comment.startswith(_HEADING_TYPES) for comment in entry.comments)


def _body_words(entries: list[PoEntry]) -> int:
    return sum(len(asciidoc_inline(e.msgstr).split()) for e in entries if not _is_heading(e))


def _headings_only(entries: list[PoEntry]) -> bool:
    """Fewer than ``BODY_WORDS_PER_HEADING`` body words per title, or none."""
    words = _body_words(entries)
    headings = sum(_is_heading(entry) for entry in entries)
    return words == 0 or words < BODY_WORDS_PER_HEADING * headings


def _title(entries: list[PoEntry]) -> str | None:
    for entry in entries:
        if _TITLE in entry.comments:
            title = asciidoc_inline(entry.msgstr)
            return title or None
    return None


def _document(
    options: Mapping[str, Any],
    record: Mapping[str, Any],
    source_doc_id: str,
    title: str | None,
    raw: str,
) -> Document:
    metadata: dict[str, Any] = {
        "source_id": options["source_id"],
        "source_doc_id": source_doc_id,
        "url": record["url"],
        "title": title,
        "snapshot": record["snapshot"],
        "fetch_date": record["fetch_date"],
        "content_sha256": content_sha256(raw),
        "rights_basis": "open_license",
        "license": record["license"],
        "license_evidence": record["license_evidence"],
        "license_snapshot_sha256": record["license_snapshot_sha256"],
        "attribution": record["attribution"],
        "doc_type": DOC_TYPE,
        "is_translation": True,
        "rg_section": None,
        "lang": None,
        "lang_score": None,
        "lid_score": None,
    }
    return Document(text="", id=document_id(options["source_id"], source_doc_id), metadata=metadata)


def _build_reader(inputs: SourceInputs, options: Mapping[str, Any]) -> FedoraDocsReader:
    _source_id(options)
    if len(inputs.files) != 1:
        raise ValueError(f"expected one packed tar among the inputs, got {inputs.files}")
    return FedoraDocsReader(inputs.raw_dir, inputs.paths_file, options)


def _source_id(options: Mapping[str, Any]) -> str:
    source_id = options["source_id"]
    if not isinstance(source_id, str) or not is_valid_label(source_id):
        raise ValueError(f"source_id must be a snake_case label, got {source_id!r}")
    return source_id


SOURCE = SourceSpec(
    name="fedora_docs",
    description="Turkish translations of Fedora's guides (localization repositories)",
    source_id=_source_id,
    build_reader=_build_reader,
    required_options=REQUIRED,
)
