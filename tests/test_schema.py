from datetime import date
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from synthetic import as_validated, make_record
from the_turkish_commons.schema import (
    ARROW_SCHEMA,
    FIELD_NAMES,
    SCHEMA_VERSION,
    to_row,
    validate_document,
)

DOCS_SCHEMA = Path(__file__).resolve().parents[1] / "docs" / "schema.md"


def valid_parts(**metadata_overrides: Any) -> tuple[str, str, dict[str, Any]]:
    record = make_record(1, pii_checked=True)
    metadata = as_validated(record["metadata"] | metadata_overrides)
    return record["id"], record["text"], metadata


def errors_for(**metadata_overrides: Any) -> set[str]:
    doc_id, text, metadata = valid_parts(**metadata_overrides)
    return {str(error) for error in validate_document(doc_id, text, metadata)}


def test_valid_document_has_no_errors() -> None:
    assert errors_for() == set()


@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        ({"source_id": "Bad-Id"}, "source_id:bad_format"),
        ({"source_doc_id": "other"}, "id:mismatch"),
        ({"url": "ftp://example.org/x"}, "url:bad_scheme"),
        ({"url": None}, "url:missing"),
        ({"content_sha256": None}, "content_sha256:missing"),
        ({"content_sha256": "ABC"}, "content_sha256:bad_format"),
        ({"content_sha256": "A" * 64}, "content_sha256:bad_format"),
        ({"license_url": None}, "license_url:license_mismatch"),
        ({"license_url": "https://example.org/license"}, "license_url:license_mismatch"),
        ({"license_url": ""}, "license_url:empty"),
        ({"license_snapshot_sha256": "x" * 64}, "license_snapshot_sha256:bad_format"),
        ({"license_snapshot_sha256": ""}, "license_snapshot_sha256:empty"),
        ({"title": ""}, "title:empty"),
        ({"title": 5}, "title:bad_type"),
        ({"snapshot": "  "}, "snapshot:empty"),
        ({"fetch_date": "14.12.2026"}, "fetch_date:bad_format"),
        ({"fetch_date": None}, "fetch_date:missing"),
        ({"rights_basis": "fair_use"}, "rights_basis:unknown"),
        ({"license": "CC-BY-NC-4.0"}, "license:not_allowed"),
        ({"license": "CC-BY-2.0-FR"}, "license:not_allowed"),
        ({"rights_basis": "official_text"}, "rights_basis:license_mismatch"),
        ({"license_evidence": None}, "license_evidence:missing"),
        ({"attribution": None}, "attribution:required"),
        ({"lang": "tur_Latn"}, "lang:incomplete"),
        ({"lang": "tur_Latn", "lang_score": 1.5}, "lang_score:bad_value"),
        ({"lang": "tur_Latn", "lang_score": True}, "lang_score:bad_value"),
        ({"lang": "tr", "lang_score": 0.9}, "lang:bad_format"),
        ({"pii_redactions": [{"type": "tckn", "count": 0}]}, "pii_redactions:bad_value"),
        ({"pii_redactions": [{"type": "TCKN", "count": 1}]}, "pii_redactions:bad_value"),
        ({"pii_redactions": "none"}, "pii_redactions:bad_value"),
        ({"pipeline_version": None}, "pipeline_version:missing"),
    ],
)
def test_invalid_fields(overrides: dict[str, Any], expected: str) -> None:
    assert expected in errors_for(**overrides)


def test_missing_pii_redactions() -> None:
    doc_id, text, metadata = valid_parts()
    del metadata["pii_redactions"]
    assert "pii_redactions:missing" in {str(e) for e in validate_document(doc_id, text, metadata)}


def test_text_checks() -> None:
    doc_id, _, metadata = valid_parts()
    assert "text:empty" in {str(e) for e in validate_document(doc_id, " ", metadata)}
    decomposed = (
        "c\N{COMBINING CEDILLA}ic\N{COMBINING CEDILLA}ek"  # "çiçek" with combining cedillas
    )
    assert "text:not_nfc" in {str(e) for e in validate_document(doc_id, decomposed, metadata)}


def test_optional_fields_accept_valid_values() -> None:
    assert (
        errors_for(
            lang="tur_Latn",
            lang_score=0.98,
            doc_type="yonetmelik",
            pii_redactions=[{"type": "tckn", "count": 2}],
        )
        == set()
    )


def test_official_text() -> None:
    assert (
        errors_for(
            license="LicenseRef-TR-FSEK-31",
            rights_basis="official_text",
            attribution=None,
            doc_type="kanun",
        )
        == set()
    )


def test_to_row_matches_arrow_schema() -> None:
    doc_id, text, metadata = valid_parts(
        lang="tur_Latn", lang_score=1, pii_redactions=[{"type": "email", "count": 1}]
    )
    metadata["file_path"] = "/tmp/not-a-schema-field"
    row = to_row(doc_id, text, metadata)
    assert tuple(row) == FIELD_NAMES
    assert row["fetch_date"] == date(2026, 12, 14)
    assert row["lang_score"] == 1.0
    table = pa.Table.from_pylist([row], schema=ARROW_SCHEMA)
    assert table.num_rows == 1
    assert table.schema.metadata[b"ttc_schema_version"] == SCHEMA_VERSION.encode()


def test_docs_list_every_field() -> None:
    docs = DOCS_SCHEMA.read_text(encoding="utf-8")
    for name in FIELD_NAMES:
        assert f"| `{name}` |" in docs, f"{name} missing from docs/schema.md"
