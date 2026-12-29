"""Scan a release's new documents for participant data, for the review before publication.

    uv run --locked python scripts/scan-participants.py RELEASE_DIR OUTPUT.json

Reads the data files that an additive release adds (``incremental.added_outputs`` in its
``release.json``; every data file for a full release) and writes a report with no document text
but short passages around each finding:

- ``named_informant``: an informant named as such ("Kaynak kişi:", "Anlatıcı:", "Görüşülen
  kişi:"), as folklore and oral-history studies list them;
- ``name_with_age``: a full name followed by an age or a birth year ("Ayşe Yılmaz, 65
  yaşında", "Ali Kaya (d. 1948)");
- ``case_report``: a patient described by age ("45 yaşında kadın hasta");
- ``interview_study`` and ``coded_participants``: interviews, focus groups or participants, and
  coded participants (K1, G-3, P12), which are usually anonymous;
- ``masked``: the personal data tags the pipeline already put in place (``core.pii``).

Each document with a ``named_informant`` or ``name_with_age`` finding is listed with up to three
passages; the totals count documents. The report is for a person to read: a finding is not a
decision.
"""

from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq

UPPER = "A-ZÇĞİÖŞÜÂÎÛ"
LOWER = "a-zçğıöşüâîû"
NAME = rf"[{UPPER}][{LOWER}]+(?:\s+[{UPPER}][{LOWER}]+){{1,2}}"
PATTERNS: dict[str, re.Pattern[str]] = {
    "named_informant": re.compile(
        r"\b(?:kaynak\s+kişi(?:ler)?|derlenen\s+kişi|anlatıcı|görüşülen\s+kişi|bilgi\s+veren|"
        r"informant)\s*(?:\d+\s*)?[:\-\u2013]",
        re.I,
    ),
    "name_with_age": re.compile(
        rf"\b{NAME}\s*[,(]\s*(?:\d{{1,3}}\s*yaş|d\.\s*\d{{4}}|doğum\s+(?:yılı|tarihi)?\s*:?\s*\d{{4}})"
    ),
    "case_report": re.compile(
        r"\b\d{1,3}\s+yaşında(?:ki)?\s+(?:(?:kadın|erkek|bayan|kız|çocuk)\s+)?hasta", re.I
    ),
    "interview_study": re.compile(
        r"\b(?:yarı\s+yapılandırılmış|görüşme\s+formu|mülakat|odak\s+grup|katılımcı(?:lar)?)\b",
        re.I,
    ),
    "coded_participants": re.compile(r"\b(?:K|G|P|Ö|KK|AA)\s?-?\d{1,3}\b"),
    "masked": re.compile(r"<(?:EMAIL|PHONE|TCKN|IBAN|ORCID)>"),
}
LISTED = ("named_informant", "name_with_age")
PASSAGES = 3
WIDTH = 100
MAX_LISTED = 400


def passage(text: str, match: re.Match[str]) -> str:
    start, end = max(0, match.start() - WIDTH), min(len(text), match.end() + WIDTH)
    return " ".join(text[start:end].split())


def data_files(release: Path) -> list[Path]:
    manifest = json.loads((release / "release.json").read_text(encoding="utf-8"))
    incremental = manifest.get("incremental")
    outputs = incremental["added_outputs"] if incremental else manifest["outputs"]
    return [release / item["path"] for item in outputs]


def scan(release: Path) -> dict[str, Any]:
    totals: Counter[str] = Counter()
    licenses: Counter[str] = Counter()
    doc_types: Counter[str] = Counter()
    listed: list[dict[str, Any]] = []
    documents = 0
    columns = ["id", "source_id", "source_doc_id", "title", "text", "license", "doc_type"]
    for path in data_files(release):
        for batch in pq.ParquetFile(path).iter_batches(batch_size=64, columns=columns):
            for row in batch.to_pylist():
                documents += 1
                licenses[row["license"]] += 1
                doc_types[row["doc_type"] or ""] += 1
                text = row["text"]
                found = {name: list(pattern.finditer(text)) for name, pattern in PATTERNS.items()}
                coded = len(found["coded_participants"]) >= 3 and bool(found["interview_study"])
                for name, matches in found.items():
                    if name == "coded_participants" and not coded:
                        continue
                    if matches:
                        totals[name] += 1
                if any(found[name] for name in LISTED):
                    listed.append(
                        {
                            "id": row["id"],
                            "source_id": row["source_id"],
                            "record": row["source_doc_id"],
                            "title": row["title"],
                            "counts": {name: len(found[name]) for name in PATTERNS if found[name]},
                            "passages": [
                                passage(text, match)
                                for name in LISTED
                                for match in found[name][:PASSAGES]
                            ][:PASSAGES],
                        }
                    )
    listed.sort(key=lambda item: -sum(item["counts"].get(name, 0) for name in LISTED))
    return {
        "release": str(release),
        "totals": {"documents": documents, **dict(totals.most_common())},
        "licenses": dict(licenses.most_common()),
        "doc_types": dict(doc_types.most_common()),
        "listed": listed[:MAX_LISTED],
        "listed_total": len(listed),
    }


def main() -> None:
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    release, output = Path(sys.argv[1]), Path(sys.argv[2])
    report = scan(release)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print("PARTICIPANTS", json.dumps(report["totals"], ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
