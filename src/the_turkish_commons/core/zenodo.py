"""Zenodo records: the facts and gates of one open-access publication (``docs/zenodo.md``).

A record is read from its JSON export (``https://zenodo.org/records/ID/export/json``), the
InvenioRDM record as Zenodo serves it. The gates here are pure functions; the capture and the
reader are in ``sources.zenodo``.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

from the_turkish_commons.core.license_marks import LicenseName

HOST = "zenodo.org"

RIGHTS: Mapping[str, str] = {
    "cc-by-4.0": "CC-BY-4.0",
    "cc-by-3.0": "CC-BY-3.0",
    "cc-by-sa-4.0": "CC-BY-SA-4.0",
    "cc-by-sa-3.0": "CC-BY-SA-3.0",
    "cc-zero": "CC0-1.0",
    "cc0-1.0": "CC0-1.0",
}
"""Zenodo rights IDs that TTC accepts, with their TTC license IDs (``core.licenses``). A record
with any other rights entry, or with more than one, is rejected (``license``)."""

DOC_TYPES: Mapping[str, str] = {
    "publication-article": "research_article",
    "publication-preprint": "preprint",
    "publication-book": "book",
    "publication-section": "book_section",
    "publication-conferenceproceeding": "proceedings",
    "publication-conferencepaper": "proceedings",
    "publication-report": "report",
    "publication-technicalnote": "report",
    "publication-workingpaper": "report",
    "publication-deliverable": "report",
    "publication-thesis": "thesis",
    "publication-dissertation": "thesis",
}
"""Zenodo resource types in scope, with the ``doc_type`` their documents get. Zenodo's ID for
the type it shows as "Thesis" is ``publication-dissertation``. Other types (datasets, software
documentation, patents, proposals, whole journal issues, "other") are out of scope
(``resource_type``)."""


@dataclass(frozen=True, slots=True)
class ZenodoRecord:
    """The facts of one record that the gates and the provenance need."""

    id: str
    title: str
    resource_type: str
    rights: tuple[str, ...]
    """Zenodo rights IDs, in the record's order."""
    languages: tuple[str, ...]
    """ISO 639-3 codes; empty when the record gives none."""
    creators: tuple[str, ...]
    doi: str | None
    pdf_keys: tuple[str, ...]
    """Keys of the record's PDF files, in the record's order."""
    public: bool
    """The record and its files are public and no embargo is active."""

    @property
    def license(self) -> str | None:
        """The TTC license ID, when the record has exactly one accepted rights entry."""
        if len(self.rights) != 1:
            return None
        return RIGHTS.get(self.rights[0])

    @property
    def doc_type(self) -> str | None:
        return DOC_TYPES.get(self.resource_type)


def _mapping(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _text(value: Any) -> str:
    return " ".join(value.split()) if isinstance(value, str) else ""


def parse_record(payload: bytes) -> ZenodoRecord:
    """Read a record's JSON export. Raises ``ValueError`` when it is not one."""
    try:
        data = json.loads(payload)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError("not a JSON record") from error
    if not isinstance(data, dict) or not isinstance(data.get("metadata"), dict):
        raise ValueError("not a Zenodo record")
    metadata: dict[str, Any] = data["metadata"]
    access = _mapping(data.get("access"))
    embargo = _mapping(access.get("embargo"))
    entries = _mapping(_mapping(data.get("files")).get("entries"))
    creators = []
    for creator in metadata.get("creators") or []:
        person = creator.get("person_or_org") if isinstance(creator, dict) else None
        name = _text(person.get("name")) if isinstance(person, dict) else ""
        if name:
            creators.append(name)
    resource = metadata.get("resource_type")
    doi = _mapping(_mapping(data.get("pids")).get("doi")).get("identifier")
    return ZenodoRecord(
        id=str(data.get("id", "")),
        title=_text(metadata.get("title")),
        resource_type=str(resource.get("id", "")) if isinstance(resource, dict) else "",
        rights=tuple(
            str(entry.get("id", ""))
            for entry in metadata.get("rights") or []
            if isinstance(entry, dict)
        ),
        languages=tuple(
            str(entry.get("id", ""))
            for entry in metadata.get("languages") or []
            if isinstance(entry, dict)
        ),
        creators=tuple(creators),
        doi=str(doi) if doi else None,
        pdf_keys=tuple(str(key) for key in entries if str(key).lower().endswith(".pdf")),
        public=(
            access.get("record") == "public"
            and access.get("files") == "public"
            and not embargo.get("active", False)
        ),
    )


def record_rejection(
    record: ZenodoRecord, expected_id: str, file_key: str | None = None
) -> tuple[str, str | None] | None:
    """``(reason, detail)`` when the record is out of scope, else None.

    ``file_key`` is the PDF the review names; without one the record must have exactly one PDF.
    """
    if record.id != expected_id:
        return "record_id_mismatch", record.id or None
    if not record.public:
        return "not_open", None
    if record.doc_type is None:
        return "resource_type", record.resource_type or None
    if record.license is None:
        return "license", ", ".join(record.rights) or None
    if record.languages and "tur" not in record.languages:
        return "language", ", ".join(record.languages)
    if not record.creators:
        return "author_attribution_missing", None
    if file_key is not None:
        if file_key not in record.pdf_keys:
            return "pdf_missing", file_key
    elif len(record.pdf_keys) != 1:
        return ("pdf_missing" if not record.pdf_keys else "several_pdfs"), None
    return None


def pdf_key(record: ZenodoRecord, file_key: str | None = None) -> str:
    """The PDF a record's document is read from (after ``record_rejection`` passed)."""
    return file_key if file_key is not None else record.pdf_keys[0]


def license_name(license_id: str) -> LicenseName:
    """The ``LicenseName`` of a TTC CC license ID, for the PDF license check."""
    if license_id == "CC0-1.0":
        return LicenseName("zero", "1.0")
    family, version = license_id.removeprefix("CC-").lower().rsplit("-", 1)
    return LicenseName(family, version)


def record_url(record_id: str) -> str:
    return f"https://{HOST}/records/{record_id}"


def export_url(record_id: str) -> str:
    return f"https://{HOST}/records/{record_id}/export/json"


def file_url(record_id: str, key: str) -> str:
    return f"https://{HOST}/records/{record_id}/files/{quote(key)}?download=1"


def attribution(record: ZenodoRecord) -> str:
    """``"Creator; Creator; Title, DOI link"`` (the record page when there is no DOI)."""
    where = f"https://doi.org/{record.doi}" if record.doi else record_url(record.id)
    return f"{'; '.join(record.creators)}; {record.title}, {where}"
