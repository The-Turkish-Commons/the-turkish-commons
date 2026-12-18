"""Dated copies of the pages that sources' licenses rest on (``docs/provenance.md``).

``ttc license-snapshot SOURCE OUTPUT`` saves the page that the source's
``license_evidence`` names (``SourceSpec.license_page``) exactly as it is served, and
writes a record next to it, ``OUTPUT.json``: the evidence address, the address copied,
the final address after redirects, the HTTP status, the content type, the time, the size
and the SHA-256 of the copy.

A run of such a source names the copy with ``license_snapshot`` in its configuration.
The copy and its record are side inputs: they are placed in the raw directory and
recorded in the manifest like the other inputs. The runner checks the copy against its
record and the source's page, and every document of the run gets the copy's SHA-256 as
``license_snapshot_sha256``. One copy can serve several runs and sources that rest on
the same page (the Wikimedia dumps' legal page serves Wikipedia, Wiktionary and
Wikibooks).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from the_turkish_commons.download import Downloader, file_digest
from the_turkish_commons.sources.registry import LicensePage


@dataclass(frozen=True, slots=True)
class LicenseSnapshot:
    """A checked copy of a license page, as a run uses it."""

    file: str
    evidence: str
    sha256: str
    retrieved_at: str


def record_path(path: Path) -> Path:
    """The ``.json`` record written next to a copy."""
    return path.with_name(path.name + ".json")


def snapshot_files(name: str) -> frozenset[str]:
    """The copy named ``name`` and its record: both are side inputs of a run."""
    return frozenset({name, record_path(Path(name)).name})


def fetch_license_snapshot(
    page: LicensePage, dest: Path, *, downloader: Downloader | None = None
) -> dict[str, Any]:
    """Copy ``page`` to ``dest`` as served and write its record; return the record.

    Existing files are never overwritten, and a partial copy is never continued: a copy
    must come from one response.
    """
    record_file = record_path(dest)
    for path in (dest, record_file):
        if path.exists():
            raise FileExistsError(f"{path} already exists; copies are never overwritten")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.with_name(dest.name + ".part").unlink(missing_ok=True)
    retrieved_at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    result = (downloader or Downloader()).fetch(page.url, dest)
    record: dict[str, Any] = {
        "evidence": page.evidence,
        "url": page.url,
        "final_url": result.final_url,
        "status": result.status,
        "content_type": result.content_type,
        "retrieved_at": retrieved_at,
        "size": result.size,
        "sha256": result.sha256,
    }
    record_file.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    return record


def load_license_snapshot(path: Path, page: LicensePage) -> LicenseSnapshot:
    """Check a copy against its record and against the page the source rests on.

    Raises ``ValueError`` if the record is missing or unreadable, is the record of a
    copy of another page or of an unsuccessful response, or does not match the file.
    """
    try:
        record = json.loads(record_path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ValueError(f"cannot read the record of {path.name}: {error}") from None
    if not isinstance(record, dict):
        raise ValueError(f"the record of {path.name} is not a JSON object")
    if record.get("evidence") != page.evidence or record.get("url") != page.url:
        raise ValueError(
            f"{path.name} is a copy of {record.get('url')!r}, not of {page.url!r}, "
            "the page this source's license rests on"
        )
    if record.get("status") != 200:
        raise ValueError(f"{path.name} is a copy of a response with HTTP {record.get('status')}")
    sha256 = file_digest(path, "sha256")
    if record.get("sha256") != sha256:
        raise ValueError(f"{path.name} does not match the SHA-256 in its record")
    retrieved_at = record.get("retrieved_at")
    if not isinstance(retrieved_at, str) or not retrieved_at:
        raise ValueError(f"the record of {path.name} has no retrieval time")
    return LicenseSnapshot(path.name, page.evidence, sha256, retrieved_at)
