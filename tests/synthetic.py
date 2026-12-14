"""Synthetic test documents. No real data and no real personal data."""

from __future__ import annotations

import gzip
import json
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from ttc.core.decision import KEEP, Decision, reject
from ttc.core.ids import document_id
from ttc.core.licenses import license_rule

SOURCE_ID = "fixture_src"


def doc_token(index: int) -> str:
    """Unique marker contained in the text of synthetic document ``index``."""
    return f"[doc-{index:05d}]"


def make_metadata(source_doc_id: str, *, license_id: str = "CC-BY-SA-4.0") -> dict[str, Any]:
    rule = license_rule(license_id)
    return {
        "source_id": SOURCE_ID,
        "source_doc_id": source_doc_id,
        "url": f"https://example.org/{source_doc_id}",
        "title": f"Örnek {source_doc_id}",
        "snapshot": "2026-12-01",
        "fetch_date": "2026-12-14",
        "rights_basis": rule.rights_basis.value if rule else "open_license",
        "license": license_id,
        "license_evidence": "https://example.org/license",
        "attribution": "Example contributors"
        if rule is None or rule.requires_attribution
        else None,
        "doc_type": None,
        "rg_section": None,
        "lang": None,
        "lang_score": None,
        "pii_redactions": [],
    }


def make_record(
    index: int, *, license_id: str = "CC-BY-SA-4.0", spam: bool = False
) -> dict[str, Any]:
    """A raw JSONL record: ``{"id", "text", "metadata"}``."""
    source_doc_id = f"doc-{index:05d}"
    text = (
        f"Bu, sentetik bir belgedir {doc_token(index)}. "
        "Ağaç, çiçek ve şehir sözcükleri Türkçe karakter içerir."
    )
    if spam:
        text += " SPAM"
    return {
        "id": document_id(SOURCE_ID, source_doc_id),
        "text": text,
        "metadata": make_metadata(source_doc_id, license_id=license_id),
    }


def mixed_records(count: int) -> list[dict[str, Any]]:
    """Records with a known mix of outcomes.

    - every 10th starting at 3 contains "SPAM" (rejected by ``toy_spam_rule``),
    - every 10th starting at 7 has a non-commercial license (rejected by validation),
    - the rest are kept: CC0 when the index is divisible by 3, CC BY-SA otherwise.
    """
    records = []
    for index in range(count):
        if index % 10 == 7:
            license_id = "CC-BY-NC-4.0"
        elif index % 3 == 0:
            license_id = "CC0-1.0"
        else:
            license_id = "CC-BY-SA-4.0"
        records.append(make_record(index, license_id=license_id, spam=index % 10 == 3))
    return records


def write_jsonl_gz(path: Path, records: Iterable[dict[str, Any]]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt", encoding="utf-8") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    return path


def read_jsonl_gz(paths: Iterable[Path]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for path in paths:
        with gzip.open(path, "rt", encoding="utf-8") as handle:
            rows.extend(json.loads(line) for line in handle)
    return rows


def toy_spam_rule(text: str) -> Decision:
    """Toy rule for tests: reject documents containing "SPAM"."""
    return reject("toy_spam", "marker found") if "SPAM" in text else KEEP


class CrashingRule:
    """Raises on the document containing ``token`` while ``flag`` exists."""

    def __init__(self, flag: Path, token: str) -> None:
        self.flag = flag
        self.token = token

    def __call__(self, text: str) -> Decision:
        if self.token in text and self.flag.exists():
            raise RuntimeError("simulated crash")
        return KEEP
