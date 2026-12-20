from datetime import date
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from synthetic import as_validated, make_record
from the_turkish_commons.card import FIELDS as CARD_FIELDS
from the_turkish_commons.schema import (
    ARROW_SCHEMA,
    FIELD_NAMES,
    SCHEMA_VERSION,
    is_warc_record_id,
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


def test_card_lists_every_field() -> None:
    assert tuple(name for name, _ in CARD_FIELDS) == FIELD_NAMES


WARC_RECORD_ID = "<urn:uuid:01a23381-2a36-7607-8a3d-29ef69ad47c4>"


def warc_record(**overrides: Any) -> dict[str, Any]:
    record: dict[str, Any] = {
        "filename": "crawl-data/CC-MAIN-2026-51/segments/1/warc/CC-MAIN-1-00000.warc.gz",
        "offset": 299428256,
        "length": 38486,
        "record_id": WARC_RECORD_ID,
    }
    return record | overrides


class TestSchemaV4:
    def test_version(self) -> None:
        assert SCHEMA_VERSION == "0.4.0"
        assert ARROW_SCHEMA.field("warc_record").nullable
        assert ARROW_SCHEMA.field("is_translation").type == pa.bool_()

    def test_defaults_are_null(self) -> None:
        doc_id, text, metadata = valid_parts()
        assert "warc_record" not in metadata and "is_translation" not in metadata
        assert validate_document(doc_id, text, metadata) == []
        row = to_row(doc_id, text, metadata)
        assert (row["warc_record"], row["is_translation"]) == (None, None)

    @pytest.mark.parametrize("value", [True, False])
    def test_is_translation(self, value: bool) -> None:
        assert errors_for(is_translation=value) == set()

    @pytest.mark.parametrize("value", ["true", 1, 0, "yes"])
    def test_is_translation_must_be_bool(self, value: object) -> None:
        assert "is_translation:bad_type" in errors_for(is_translation=value)

    def test_warc_record(self) -> None:
        assert errors_for(warc_record=warc_record()) == set()
        assert errors_for(warc_record=warc_record(offset=0)) == set()

    @pytest.mark.parametrize(
        "value",
        [
            "crawl-data/x.warc.gz",
            warc_record(filename=""),
            warc_record(filename=" crawl-data/x.warc.gz"),
            warc_record(offset=-1),
            warc_record(offset=True),
            warc_record(offset=1.0),
            warc_record(length=0),
            warc_record(length="38486"),
            warc_record(record_id="urn:uuid:01a23381-2a36-7607-8a3d-29ef69ad47c4"),
            warc_record(record_id="<urn:uuid:01A23381-2A36-7607-8A3D-29EF69AD47C4>"),
            warc_record(record_id=b"\x01\xa2"),
            {key: value for key, value in warc_record().items() if key != "record_id"},
            warc_record(digest="sha1:ABC"),
        ],
    )
    def test_bad_warc_record(self, value: object) -> None:
        assert "warc_record:bad_value" in errors_for(warc_record=value)

    def test_to_row(self) -> None:
        doc_id, text, metadata = valid_parts(
            warc_record=warc_record(), is_translation=True, url="https://example.org/a"
        )
        assert validate_document(doc_id, text, metadata) == []
        row = to_row(doc_id, text, metadata)
        assert row["warc_record"] == warc_record()
        assert row["is_translation"] is True
        table = pa.Table.from_pylist([row], schema=ARROW_SCHEMA)
        assert table.column("warc_record").to_pylist() == [warc_record()]
        assert table.schema.metadata[b"ttc_schema_version"] == b"0.4.0"

    def test_record_id_format(self) -> None:
        assert is_warc_record_id(WARC_RECORD_ID)
        assert not is_warc_record_id(WARC_RECORD_ID[1:-1])
        assert not is_warc_record_id(None)
