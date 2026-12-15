"""Synthetic test documents. No real data and no real personal data."""

from __future__ import annotations

import gzip
import json
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from the_turkish_commons.core.decision import KEEP, Decision, reject
from the_turkish_commons.core.ids import document_id
from the_turkish_commons.core.language import LanguagePrediction
from the_turkish_commons.core.licenses import license_rule

SOURCE_ID = "fixture_src"


def doc_token(index: int) -> str:
    """Unique marker contained in the text of synthetic document ``index``."""
    return f"[doc-{index:05d}]"


def make_metadata(
    source_doc_id: str, *, license_id: str = "CC-BY-SA-4.0", pii_checked: bool = False
) -> dict[str, Any]:
    """Metadata as a reader would produce it.

    ``pii_redactions``, ``non_latin_ratio`` and ``quality_flags`` are set by the
    standard steps, so they are only included with ``pii_checked=True`` (for
    tests of steps that come after them).
    """
    rule = license_rule(license_id)
    metadata: dict[str, Any] = {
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
        "lid_score": None,
    }
    if pii_checked:
        metadata["pii_redactions"] = []
        metadata["non_latin_ratio"] = 0.0
        metadata["quality_flags"] = []
    return metadata


def clean_text(index: int, *, email: bool = False, spam: bool = False) -> str:
    text = (
        f"Bu, sentetik bir belgedir {doc_token(index)}. "
        "Ağaç, çiçek ve şehir sözcükleri Türkçe karakter içerir."
    )
    if email:
        text += f" İletişim: ornek{index}@example.org"
    if spam:
        text += " SPAM"
    return text


def make_record(
    index: int,
    *,
    license_id: str = "CC-BY-SA-4.0",
    spam: bool = False,
    email: bool = False,
    mojibake: bool = False,
    messy: bool = False,
    pii_checked: bool = False,
) -> dict[str, Any]:
    """A raw JSONL record: ``{"id", "text", "metadata"}``.

    ``mojibake`` stores the text as UTF-8 misread as Windows-1252; ``messy``
    adds a byte order mark, no-break spaces, CRLF line breaks and extra blank
    lines.
    """
    text = clean_text(index, email=email, spam=spam)
    if messy:
        body = text.replace(". ", ".\N{NO-BREAK SPACE}\r\n\r\n\r\n")
        text = "\N{ZERO WIDTH NO-BREAK SPACE}  " + body + "  \n"
    if mojibake:
        text = text.encode("utf-8").decode("cp1252")
    source_doc_id = f"doc-{index:05d}"
    return {
        "id": document_id(SOURCE_ID, source_doc_id),
        "text": text,
        "metadata": make_metadata(source_doc_id, license_id=license_id, pii_checked=pii_checked),
    }


@dataclass(frozen=True)
class Case:
    """What synthetic document ``index`` of ``mixed_records`` contains."""

    index: int

    @property
    def spam(self) -> bool:
        """Rejected by ``toy_spam_rule``."""
        return self.index % 10 == 3

    @property
    def email(self) -> bool:
        """Masked by the PII step."""
        return self.index % 11 == 5

    @property
    def mojibake(self) -> bool:
        """Repaired by the mojibake step."""
        return self.index % 13 == 9

    @property
    def messy(self) -> bool:
        """Cleaned by the normalization step."""
        return self.index % 17 == 2

    @property
    def license_id(self) -> str:
        if self.index % 10 == 7:
            return "CC-BY-NC-4.0"  # rejected by validation
        return "CC0-1.0" if self.index % 3 == 0 else "CC-BY-SA-4.0"

    def record(self) -> dict[str, Any]:
        return make_record(
            self.index,
            license_id=self.license_id,
            spam=self.spam,
            email=self.email,
            mojibake=self.mojibake,
            messy=self.messy,
        )

    def expected_text(self) -> str:
        """The text after the standard transforms."""
        text = clean_text(self.index, email=self.email, spam=self.spam)
        if self.email:
            text = text.replace(f"ornek{self.index}@example.org", "<EMAIL>")
        if self.messy:
            text = text.replace(". ", ".\n\n")
        return text


def mixed_records(count: int) -> list[dict[str, Any]]:
    return [Case(index).record() for index in range(count)]


def write_jsonl_gz(path: Path, records: Iterable[dict[str, Any]]) -> Path:
    """Write ``records`` as gzipped JSON lines with byte-identical output for identical records.

    The gzip header is written with ``mtime=0`` and no file name, so rewriting the same records
    gives the same checksum even when the clock ticks over a second in between.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    text = "".join(json.dumps(record, ensure_ascii=False) + "\n" for record in records)
    path.write_bytes(gzip.compress(text.encode("utf-8"), mtime=0))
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


@dataclass(frozen=True)
class FakeLanguageIdentifier:
    """Calls a text Turkish if it contains "ğ", otherwise English, with a fixed score."""

    score: float = 0.9

    def predict(self, text: str) -> LanguagePrediction:
        lang = "tur_Latn" if "ğ" in text else "eng_Latn"
        turkish = self.score if lang == "tur_Latn" else round(1.0 - self.score, 4)
        return LanguagePrediction(lang, self.score, turkish_score=turkish)
