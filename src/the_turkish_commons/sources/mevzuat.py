"""Group A legislation from mevzuat.gov.tr (``docs/mevzuat.md``).

Inputs: the ``.jsonl.gz`` file written by ``ttc mevzuat-pack`` (one line per
listed document: its list fields and its page HTML or PDF text), after
``ttc mevzuat-list`` and ``ttc mevzuat-fetch``, and the pack's record
(``<pack>.json``: list hash, counts, pack hash), a side input. The option
``pack`` names the pack; the reader checks it against its record.

Each line becomes a document in ``pd_official`` (FSEK Article 31), or a reader
rejection: ``out_of_scope`` (a type that Article 31 does not name),
``no_text_layer`` (a scanned PDF without text), ``garbled_text_layer`` (a PDF
whose font maps letters to symbols), ``mixed_gazette_page`` (a PDF of a gazette
page that also holds other documents), ``empty_text`` or ``no_body`` (a page
with only its title, header, a link to a PDF or a circular's letterhead).
Signature blocks at the end of texts, the site's index lines and the title
lines at their start (the release writes the title as a heading) are removed.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import orjson
from datatrove.data import Document
from datatrove.pipeline.readers.jsonl import JsonlReader

from the_turkish_commons.core.ids import document_id, is_sha256
from the_turkish_commons.core.licenses import FSEK_31
from the_turkish_commons.core.mevzuat import (
    DOC_TYPES,
    MIXED_GAZETTE,
    body_length,
    html_to_text,
    letter_share,
    pdf_body,
    pdf_to_text,
    remove_signature_block,
    split_title,
    strip_index_header,
    tidy_text,
)
from the_turkish_commons.download import file_digest
from the_turkish_commons.dt.steps import READER_STEP, mark_rejected
from the_turkish_commons.sources.registry import LicensePage, SourceInputs, SourceSpec

SOURCE_ID = "mevzuat"
BASE = "https://www.mevzuat.gov.tr"
LICENSE_EVIDENCE = BASE + "/mevzuat?MevzuatNo=5846&MevzuatTur=1&MevzuatTertip=3"
LICENSE_TEXT = (
    BASE + "/anasayfa/MevzuatFihristDetayIframe?MevzuatTur=1&MevzuatNo=5846&MevzuatTertip=3"
)
"""The frame that holds the text of Law No. 5846 (FSEK); the evidence page only frames it."""
"""Law No. 5846 on Intellectual and Artistic Works (FSEK), whose Article 31 frees these texts."""
ATTRIBUTION = "T.C. Cumhurbaşkanlığı Mevzuat Bilgi Sistemi (mevzuat.gov.tr)"
MIN_PDF_TEXT = 200
"""A PDF with less text than this (after the gazette header) is taken to be a scan."""
MIN_LETTER_SHARE = 0.5
"""A PDF text layer with fewer letters among its characters is a font without a text map."""
MIN_BODY = 120
"""Characters of body (``body_length``) a document needs; the shortest real ones have ~170."""

_PACK_FILE = re.compile(r"^mevzuat-[0-9A-Za-z._-]+\.jsonl\.gz$")


def document_url(record: Mapping[str, Any]) -> str:
    file_url = str(record.get("file_url") or "")
    if record.get("pdf_text") is not None and file_url.startswith(BASE + "/"):
        return file_url
    query = {
        "MevzuatNo": record["mevzuat_no"],
        "MevzuatTur": record["mevzuat_tur"],
        "MevzuatTertip": record["mevzuat_tertip"],
    }
    return BASE + "/mevzuat?" + urlencode(query)


class MevzuatReader(JsonlReader):
    """Read a ``mevzuat-pack`` file into group A legislation documents."""

    name = "ttc:mevzuat"

    def __init__(self, raw_dir: str | Path, paths_file: str | Path, snapshot: str) -> None:
        super().__init__(
            str(raw_dir), paths_file=str(paths_file), compression="infer", add_file_path=False
        )
        self.snapshot = snapshot

    # datatrove annotates this as its DocumentsPipeline NewType, which a generator cannot return.
    def read_file(self, filepath: str) -> Iterator[Document]:  # type: ignore[override]
        with self.data_folder.open(filepath, "r", compression=self.compression) as handle:
            for line_number, line in enumerate(handle, start=1):
                with self.track_time():
                    try:
                        record = orjson.loads(line)
                    except orjson.JSONDecodeError as error:
                        raise ValueError(f"{filepath}:{line_number}: invalid JSON") from error
                    if not isinstance(record, dict) or "key" not in record:
                        raise ValueError(f"{filepath}:{line_number}: not a mevzuat-pack line")
                    document = self._document(record)
                yield document

    def _document(self, record: dict[str, Any]) -> Document:
        key = str(record["key"])
        doc_type = DOC_TYPES.get(str(record["mevzuat_tur"]))
        metadata: dict[str, Any] = {
            "source_id": SOURCE_ID,
            "source_doc_id": key,
            "url": document_url(record),
            "title": " ".join(str(record.get("title") or "").split()) or None,  # one line
            "snapshot": self.snapshot,
            "fetch_date": record.get("fetch_date"),
            "rights_basis": "official_text",
            "license": FSEK_31,
            "license_evidence": LICENSE_EVIDENCE,
            "attribution": ATTRIBUTION,
            "doc_type": doc_type,
            "rg_section": None,
            "lang": None,
            "lang_score": None,
            "lid_score": None,
            "rg_date": record.get("rg_date"),
            "rg_number": record.get("rg_number"),
        }
        document = Document(text="", id=document_id(SOURCE_ID, key), metadata=metadata)
        if doc_type is None:
            self.stat_update("out_of_scope")
            mark_rejected(document, READER_STEP, "out_of_scope", f"type {record['mevzuat_tur']}")
            return document
        page_sha256 = record.get("page_sha256")
        if not is_sha256(page_sha256):
            raise ValueError(
                f"document {key} has no page_sha256: the pack was made by an older "
                "ttc mevzuat-pack; pack the list and the pages again"
            )
        metadata["content_sha256"] = page_sha256
        if record.get("html") is not None:
            text = html_to_text(str(record["html"]))
        else:
            text = pdf_body(pdf_to_text(str(record.get("pdf_text") or "")))
            reason = None
            if len(text) < MIN_PDF_TEXT:
                reason = "no_text_layer"
            elif letter_share(text) < MIN_LETTER_SHARE:
                reason = "garbled_text_layer"
            elif MIXED_GAZETTE in text:
                reason = "mixed_gazette_page"
            if reason is not None:
                self.stat_update(reason)
                mark_rejected(document, READER_STEP, reason, None)
                return document
        signature = remove_signature_block(text)
        if signature.removed:
            self.stat_update("signature_blocks")
            self.stat_update("signature_lines", value=len(signature.removed))
            metadata["signature_lines_removed"] = len(signature.removed)
        title, document.text = split_title(metadata["title"], strip_index_header(signature.text))
        metadata["title"] = title
        self.stat_update(f"doc_type_{doc_type}")
        if not document.text.strip():
            mark_rejected(document, READER_STEP, "empty_text", None)
        elif (length := body_length(title, document.text)) < MIN_BODY:
            self.stat_update("no_body")
            mark_rejected(document, READER_STEP, "no_body", f"{length} characters of body")
        else:
            document.text = tidy_text(document.text)
        return document


def _pack_file(options: Mapping[str, Any]) -> str:
    name = options["pack"]
    if not isinstance(name, str) or not _PACK_FILE.match(name):
        raise ValueError(
            f"pack must be the file name of a mevzuat-<date>.jsonl.gz input, got {name!r}"
        )
    return name


def _side_inputs(options: Mapping[str, Any]) -> frozenset[str]:
    return frozenset({f"{_pack_file(options)}.json"})


def check_pack(path: Path) -> dict[str, Any]:
    """The record ``ttc mevzuat-pack`` wrote next to ``path``, once the pack matches it."""
    try:
        record = json.loads(path.with_name(path.name + ".json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ValueError(f"cannot read the record of {path.name}: {error}") from None
    if not isinstance(record, dict) or record.get("sha256") != file_digest(path, "sha256"):
        raise ValueError(f"{path.name} does not match the SHA-256 in its record")
    return record


def _build_reader(inputs: SourceInputs, options: Mapping[str, Any]) -> MevzuatReader:
    pack = _pack_file(options)
    if inputs.files != (pack,):
        raise ValueError(
            f"the documents must come from the pack {pack!r} alone, got {list(inputs.files)}"
        )
    check_pack(inputs.raw_dir / pack)
    return MevzuatReader(inputs.raw_dir, inputs.paths_file, inputs.snapshot)


SOURCE = SourceSpec(
    name="mevzuat",
    description="Group A legislation from mevzuat.gov.tr (laws, regulations, communiqués)",
    source_id=lambda options: SOURCE_ID,
    build_reader=_build_reader,
    required_options=frozenset({"pack"}),
    side_inputs=_side_inputs,
    license_page=LicensePage(LICENSE_EVIDENCE, copy_from=LICENSE_TEXT),
)
