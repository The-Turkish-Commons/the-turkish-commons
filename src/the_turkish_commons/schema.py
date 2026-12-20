"""Document schema: Arrow schema, validation and conversion to output rows.

Inside pipelines a document is a datatrove ``Document``: ``id``, ``text`` and a
``metadata`` dict that carries every other field below. Validation works on
those three parts so that it does not depend on datatrove.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from typing import Any, TypeGuard

import pyarrow as pa

from the_turkish_commons.core.decision import is_valid_label
from the_turkish_commons.core.ids import document_id, is_sha256
from the_turkish_commons.core.language import is_valid_lang_code
from the_turkish_commons.core.licenses import RightsBasis, license_rule

SCHEMA_VERSION = "0.4.0"

PII_REDACTION = pa.struct(
    [
        pa.field("type", pa.string(), nullable=False),
        pa.field("count", pa.int32(), nullable=False),
    ]
)

WARC_RECORD = pa.struct(
    [
        pa.field("filename", pa.string(), nullable=False),
        pa.field("offset", pa.int64(), nullable=False),
        pa.field("length", pa.int64(), nullable=False),
        pa.field("record_id", pa.string(), nullable=False),
    ]
)
"""Where the WARC record a web document was made from is kept: the archive's file name, the
byte offset and length of the record's gzip member in it, and its ``WARC-Record-ID``."""

WARC_RECORD_KEYS = frozenset(WARC_RECORD.names)

_WARC_RECORD_ID = re.compile(
    r"<urn:uuid:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}>"
)
"""``WARC-Record-ID`` as Common Crawl writes it: a lowercase UUID URN in angle brackets."""

ARROW_SCHEMA = pa.schema(
    [
        pa.field("id", pa.string(), nullable=False),
        pa.field("text", pa.string(), nullable=False),
        pa.field("source_id", pa.string(), nullable=False),
        pa.field("source_doc_id", pa.string(), nullable=False),
        pa.field("url", pa.string(), nullable=False),
        pa.field("title", pa.string()),
        pa.field("snapshot", pa.string(), nullable=False),
        pa.field("fetch_date", pa.date32(), nullable=False),
        pa.field("content_sha256", pa.string(), nullable=False),
        pa.field("warc_record", WARC_RECORD),
        pa.field("rights_basis", pa.string(), nullable=False),
        pa.field("license", pa.string(), nullable=False),
        pa.field("license_url", pa.string()),
        pa.field("license_evidence", pa.string(), nullable=False),
        pa.field("license_snapshot_sha256", pa.string()),
        pa.field("attribution", pa.string()),
        pa.field("doc_type", pa.string()),
        pa.field("rg_section", pa.string()),
        pa.field("is_translation", pa.bool_()),
        pa.field("lang", pa.string()),
        pa.field("lang_score", pa.float32()),
        pa.field("lid_score", pa.float32()),
        pa.field("non_latin_ratio", pa.float32(), nullable=False),
        pa.field("pii_redactions", pa.list_(PII_REDACTION), nullable=False),
        pa.field("quality_flags", pa.list_(pa.string()), nullable=False),
        pa.field("pipeline_version", pa.string(), nullable=False),
    ],
    metadata={"ttc_schema_version": SCHEMA_VERSION},
)

FIELD_NAMES: tuple[str, ...] = tuple(ARROW_SCHEMA.names)
METADATA_FIELDS: tuple[str, ...] = tuple(name for name in FIELD_NAMES if name not in {"id", "text"})


@dataclass(frozen=True, slots=True)
class FieldError:
    """One validation failure, e.g. ``attribution:required``."""

    field: str
    code: str

    def __str__(self) -> str:
        return f"{self.field}:{self.code}"


class _Checker:
    def __init__(self, metadata: Mapping[str, Any]) -> None:
        self.metadata = metadata
        self.errors: list[FieldError] = []

    def error(self, field: str, code: str) -> None:
        self.errors.append(FieldError(field, code))

    def required_str(self, field: str) -> str | None:
        value = self.metadata.get(field)
        if value is None:
            self.error(field, "missing")
        elif not isinstance(value, str):
            self.error(field, "bad_type")
        elif not value.strip():
            self.error(field, "empty")
        else:
            return value
        return None

    def optional_str(self, field: str) -> str | None:
        value = self.metadata.get(field)
        if value is None:
            return None
        if not isinstance(value, str):
            self.error(field, "bad_type")
        elif not value.strip():
            # Absent values are None, never "", so that nulls are unambiguous.
            self.error(field, "empty")
        else:
            return value
        return None


def _is_number(value: object) -> TypeGuard[int | float]:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _parse_date(value: object) -> date | None:
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value)
        except ValueError:
            return None
    return None


def _valid_redactions(value: object) -> bool:
    if not isinstance(value, list):
        return False
    for item in value:
        if not isinstance(item, Mapping) or set(item) != {"type", "count"}:
            return False
        kind, count = item["type"], item["count"]
        if not isinstance(kind, str) or not is_valid_label(kind):
            return False
        if not isinstance(count, int) or isinstance(count, bool) or count <= 0:
            return False
    return True


def _is_int(value: object) -> TypeGuard[int]:
    return isinstance(value, int) and not isinstance(value, bool)


def is_warc_record_id(value: object) -> bool:
    """True for a ``WARC-Record-ID`` such as ``<urn:uuid:01a23381-2a36-7607-8a3d-29ef69ad47c4>``."""
    return isinstance(value, str) and _WARC_RECORD_ID.fullmatch(value) is not None


def _valid_warc_record(value: object) -> bool:
    if not isinstance(value, Mapping) or set(value) != WARC_RECORD_KEYS:
        return False
    filename, offset, length = value["filename"], value["offset"], value["length"]
    return (
        isinstance(filename, str)
        and bool(filename)
        and filename == filename.strip()
        and _is_int(offset)
        and 0 <= offset < 2**63
        and _is_int(length)
        and 0 < length < 2**63
        and is_warc_record_id(value["record_id"])
    )


def _valid_flags(value: object) -> bool:
    return (
        isinstance(value, list)
        and all(isinstance(flag, str) and is_valid_label(flag) for flag in value)
        and len(set(value)) == len(value)
    )


def _is_share(value: object) -> bool:
    return _is_number(value) and 0.0 <= value <= 1.0


def validate_document(doc_id: str, text: str, metadata: Mapping[str, Any]) -> list[FieldError]:
    """Check one document against the schema and the license policy.

    Returns an empty list when the document is valid.
    """
    check = _Checker(metadata)

    if not isinstance(text, str) or not text.strip():
        check.error("text", "empty")
    elif not unicodedata.is_normalized("NFC", text):
        check.error("text", "not_nfc")

    source_id = check.required_str("source_id")
    if source_id is not None and not is_valid_label(source_id):
        check.error("source_id", "bad_format")
    source_doc_id = check.required_str("source_doc_id")
    if source_id is not None and source_doc_id is not None:
        try:
            expected_id = document_id(source_id, source_doc_id)
        except ValueError:
            check.error("source_doc_id", "bad_format")
        else:
            if doc_id != expected_id:
                check.error("id", "mismatch")

    url = check.required_str("url")
    if url is not None and not url.startswith(("https://", "http://")):
        check.error("url", "bad_scheme")
    check.optional_str("title")
    check.required_str("snapshot")

    if metadata.get("fetch_date") is None:
        check.error("fetch_date", "missing")
    elif _parse_date(metadata["fetch_date"]) is None:
        check.error("fetch_date", "bad_format")
    content = check.required_str("content_sha256")
    if content is not None and not is_sha256(content):
        check.error("content_sha256", "bad_format")
    warc_record = metadata.get("warc_record")
    if warc_record is not None and not _valid_warc_record(warc_record):
        check.error("warc_record", "bad_value")

    rights_basis = check.required_str("rights_basis")
    if rights_basis is not None and rights_basis not in {basis.value for basis in RightsBasis}:
        check.error("rights_basis", "unknown")
    license_id = check.required_str("license")
    rule = license_rule(license_id) if license_id is not None else None
    if license_id is not None and rule is None:
        check.error("license", "not_allowed")
    if rule is not None and rights_basis is not None and rights_basis != rule.rights_basis:
        check.error("rights_basis", "license_mismatch")
    license_url = check.optional_str("license_url")
    if rule is not None and license_url != rule.license_url:
        check.error("license_url", "license_mismatch")
    check.required_str("license_evidence")
    snapshot = check.optional_str("license_snapshot_sha256")
    if snapshot is not None and not is_sha256(snapshot):
        check.error("license_snapshot_sha256", "bad_format")
    attribution = check.optional_str("attribution")
    if rule is not None and rule.requires_attribution and attribution is None:
        check.error("attribution", "required")

    check.optional_str("doc_type")
    check.optional_str("rg_section")
    is_translation = metadata.get("is_translation")
    if is_translation is not None and not isinstance(is_translation, bool):
        check.error("is_translation", "bad_type")

    lang = check.optional_str("lang")
    if lang is not None and not is_valid_lang_code(lang):
        check.error("lang", "bad_format")
    lang_score = metadata.get("lang_score")
    if lang_score is not None and not _is_share(lang_score):
        check.error("lang_score", "bad_value")
    if (lang is None) != (lang_score is None):
        check.error("lang", "incomplete")
    lid_score = metadata.get("lid_score")
    if lid_score is not None and not _is_share(lid_score):
        check.error("lid_score", "bad_value")

    if metadata.get("non_latin_ratio") is None:
        check.error("non_latin_ratio", "missing")
    elif not _is_share(metadata["non_latin_ratio"]):
        check.error("non_latin_ratio", "bad_value")

    if "pii_redactions" not in metadata:
        check.error("pii_redactions", "missing")
    elif not _valid_redactions(metadata["pii_redactions"]):
        check.error("pii_redactions", "bad_value")

    if "quality_flags" not in metadata:
        check.error("quality_flags", "missing")
    elif not _valid_flags(metadata["quality_flags"]):
        check.error("quality_flags", "bad_value")

    check.required_str("pipeline_version")
    return check.errors


def to_row(doc_id: str, text: str, metadata: Mapping[str, Any]) -> dict[str, Any]:
    """Convert a validated document into a row matching ``ARROW_SCHEMA``.

    Metadata keys that are not schema fields are dropped. Call only after
    ``validate_document`` returned no errors.
    """
    row: dict[str, Any] = {"id": doc_id, "text": text}
    for name in METADATA_FIELDS:
        row[name] = metadata.get(name)
    row["fetch_date"] = _parse_date(row["fetch_date"])
    for name in ("lang_score", "lid_score", "non_latin_ratio"):
        if row[name] is not None:
            row[name] = float(row[name])
    row["quality_flags"] = list(row["quality_flags"])
    row["pii_redactions"] = [
        {"type": item["type"], "count": item["count"]} for item in row["pii_redactions"]
    ]
    if row["warc_record"] is not None:
        row["warc_record"] = {key: row["warc_record"][key] for key in WARC_RECORD.names}
    return row
