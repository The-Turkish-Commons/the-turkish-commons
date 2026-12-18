"""Turkish Tatoeba sentences, one document per sentence (``docs/tatoeba.md``).

Inputs:

- the weekly per-language export ``tur_sentences_detailed.tsv.bz2`` from
  https://downloads.tatoeba.org/exports/per_language/tur/ (sentence ID,
  language, text, user name, date added, date last modified);
- the license exceptions written by ``ttc tatoeba-licenses``: a TSV of the
  sentences whose license is not CC BY 2.0 FR (``CC0 1.0`` or ``PROBLEM``, a
  licensing issue) and its ``.json`` record. Both are side inputs.

The export has no license column. Sentences are CC BY 2.0 FR unless the
exceptions say otherwise: ``CC0 1.0`` sentences get ``CC0-1.0``, and sentences
with a licensing issue are rejected (``license_issue``).

Options:

- ``licenses`` (required): file name of the license exceptions TSV among the
  inputs. The record ``<name>.json`` must be an input too.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Iterator, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from datatrove.data import Document
from datatrove.pipeline.readers.jsonl import JsonlReader

from the_turkish_commons.core.ids import content_sha256, document_id
from the_turkish_commons.download import Downloader, file_digest
from the_turkish_commons.dt.steps import READER_STEP, mark_rejected
from the_turkish_commons.sources.registry import LicensePage, SourceInputs, SourceSpec

logger = logging.getLogger(__name__)

SOURCE_ID = "tatoeba"
LANG = "tur"
API = "https://api.tatoeba.org/v1/sentences"
SENTENCE_URL = "https://tatoeba.org/sentences/show/"
LICENSE_EVIDENCE = "https://tatoeba.org/en/downloads"
CC_BY = "CC BY 2.0 FR"
CC0 = "CC0 1.0"
PROBLEM = "PROBLEM"
EXCEPTIONS = (PROBLEM, CC0)
"""Licenses listed in the exceptions file; every other sentence is CC BY 2.0 FR."""
EXCEPTIONS_HEADER = "id\tlicense"

_EXPORT_FILE = re.compile(rf"^{LANG}_sentences_detailed\.tsv(?:\.bz2)?$")
_NULL = "\\N"
_LICENSE_STATS = {CC_BY: "license_cc_by", CC0: "license_cc0", PROBLEM: "license_problem"}


def record_path(tsv_path: Path) -> Path:
    return tsv_path.with_name(tsv_path.name + ".json")


def fetch_license_exceptions(
    dest: Path, *, downloader: Downloader | None = None, api: str = API, lang: str = LANG
) -> dict[str, Any]:
    """Save the IDs of the ``lang`` sentences whose license is not CC BY 2.0 FR.

    Pages through the Tatoeba API (``license`` = ``PROBLEM``, then ``CC0 1.0``)
    and writes ``dest`` (``id``, ``license``) and its record (``<dest>.json``:
    API, language, time, totals, SHA-256). Existing files are not overwritten.
    """
    record_file = record_path(dest)
    for path in (dest, record_file):
        if path.exists():
            raise FileExistsError(f"{path} already exists; API results are never overwritten")
    dest.parent.mkdir(parents=True, exist_ok=True)
    downloader = downloader or Downloader()
    queried_at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    rows: dict[int, str] = {}
    totals: dict[str, int] = {}
    for license_name in EXCEPTIONS:
        query = {"lang": lang, "license": license_name, "sort": "created", "limit": 100}
        url: str | None = api + "?" + urlencode(query)
        pages = 0
        while url is not None:
            page = _get_json(downloader, url, dest.parent / f".{dest.name}.page")
            pages += 1
            for sentence in page.get("data", []):
                if sentence.get("license") != license_name or sentence.get("lang") != lang:
                    raise ValueError(
                        f"unexpected sentence in the {license_name} results: {sentence}"
                    )
                rows[int(sentence["id"])] = license_name
            paging = page.get("paging", {})
            totals[license_name] = int(paging.get("total", 0))
            url = paging.get("next") if paging.get("has_next") else None
            if pages > 10_000:
                raise ValueError(f"too many pages for {license_name}")
        found = sum(1 for value in rows.values() if value == license_name)
        if found != totals[license_name]:
            raise ValueError(
                f"{license_name}: the API reported {totals[license_name]}, got {found}"
            )
    lines = [EXCEPTIONS_HEADER] + [
        f"{sentence_id}\t{rows[sentence_id]}" for sentence_id in sorted(rows)
    ]
    dest.write_text("\n".join(lines) + "\n", encoding="utf-8")
    record = {
        "api": api,
        "lang": lang,
        "licenses": list(EXCEPTIONS),
        "queried_at": queried_at,
        "totals": totals,
        "sha256": file_digest(dest, "sha256"),
    }
    record_file.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    return record


def _get_json(downloader: Downloader, url: str, scratch: Path) -> dict[str, Any]:
    scratch.unlink(missing_ok=True)
    scratch.with_name(scratch.name + ".part").unlink(missing_ok=True)
    try:
        downloader.fetch(url, scratch)
        data = json.loads(scratch.read_text(encoding="utf-8"))
    finally:
        scratch.unlink(missing_ok=True)
    if not isinstance(data, dict):
        raise ValueError(f"unexpected answer from {url}")
    return data


def load_license_exceptions(tsv_path: Path) -> dict[str, str]:
    """Sentence ID -> license, after checking the file against its record."""
    try:
        record = json.loads(record_path(tsv_path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ValueError(f"cannot read the record of {tsv_path.name}: {error}") from None
    if record.get("lang") != LANG or record.get("sha256") != file_digest(tsv_path, "sha256"):
        raise ValueError(f"{tsv_path.name} does not match its record (language or SHA-256)")
    exceptions: dict[str, str] = {}
    with tsv_path.open(encoding="utf-8") as handle:
        if handle.readline().rstrip("\n") != EXCEPTIONS_HEADER:
            raise ValueError(f"{tsv_path.name}: expected the header {EXCEPTIONS_HEADER!r}")
        for number, line in enumerate(handle, start=2):
            sentence_id, _, license_name = line.rstrip("\n").partition("\t")
            if not sentence_id.isdigit() or license_name not in EXCEPTIONS:
                raise ValueError(f"{tsv_path.name}:{number}: unreadable line")
            exceptions[sentence_id] = license_name
    logger.info(
        "tatoeba license exceptions loaded",
        extra={
            "file": tsv_path.name,
            "queried_at": record.get("queried_at"),
            "count": len(exceptions),
        },
    )
    return exceptions


def _date(value: str) -> str | None:
    return None if value in (_NULL, "") else value


class TatoebaReader(JsonlReader):
    """Read a Tatoeba ``sentences_detailed`` export into one document per sentence."""

    name = "ttc:tatoeba"

    def __init__(
        self,
        raw_dir: str | Path,
        paths_file: str | Path,
        exceptions: Mapping[str, str],
        snapshot: str,
    ) -> None:
        super().__init__(
            str(raw_dir), paths_file=str(paths_file), compression="infer", add_file_path=False
        )
        self.raw_dir = Path(raw_dir)
        self.exceptions = dict(exceptions)
        self.snapshot = snapshot

    # datatrove annotates this as its DocumentsPipeline NewType, which a generator cannot return.
    def read_file(self, filepath: str) -> Iterator[Document]:  # type: ignore[override]
        modified = (self.raw_dir / filepath).stat().st_mtime
        fetch_date = datetime.fromtimestamp(modified, UTC).date().isoformat()
        with self.data_folder.open(filepath, "r", compression=self.compression) as handle:
            for line_number, line in enumerate(handle, start=1):
                with self.track_time():
                    fields = line.rstrip("\n").split("\t")
                    if len(fields) != 6 or not fields[0].isdigit():
                        raise ValueError(f"{filepath}:{line_number}: not a sentences_detailed line")
                    document = self._document(fields, fetch_date)
                if document is not None:
                    yield document

    def _document(self, fields: list[str], fetch_date: str) -> Document | None:
        sentence_id, lang, text, username, added, modified = fields
        if lang != LANG:
            self.stat_update("skipped_other_language")
            return None
        license_name = self.exceptions.get(sentence_id, CC_BY)
        owner = None if username in (_NULL, "") else username
        metadata: dict[str, Any] = {
            "source_id": SOURCE_ID,
            "source_doc_id": sentence_id,
            "url": SENTENCE_URL + sentence_id,
            "title": None,
            "snapshot": self.snapshot,
            "fetch_date": fetch_date,
            "content_sha256": content_sha256(text),
            "rights_basis": "open_license",
            "license": "CC0-1.0" if license_name == CC0 else "LicenseRef-CC-BY-2.0-FR",
            "license_evidence": LICENSE_EVIDENCE,
            "attribution": f"Tatoeba user {owner}" if owner else "Tatoeba contributors",
            "doc_type": None,
            "rg_section": None,
            "lang": None,
            "lang_score": None,
            "lid_score": None,
            "owner": owner,
            "date_added": _date(added),
            "date_modified": _date(modified),
        }
        document = Document(
            text=text.strip(), id=document_id(SOURCE_ID, sentence_id), metadata=metadata
        )
        if license_name == PROBLEM:
            document.text = ""
            mark_rejected(document, READER_STEP, "license_issue", None)
        elif not document.text:
            mark_rejected(document, READER_STEP, "empty_text", None)
        self.stat_update(_LICENSE_STATS[license_name])
        return document


def _licenses_file(options: Mapping[str, Any]) -> str:
    name = options["licenses"]
    if not isinstance(name, str) or not name or "/" in name:
        raise ValueError("licenses must be the file name of an input")
    return name


def _side_inputs(options: Mapping[str, Any]) -> frozenset[str]:
    name = _licenses_file(options)
    return frozenset({name, record_path(Path(name)).name})


def _build_reader(inputs: SourceInputs, options: Mapping[str, Any]) -> TatoebaReader:
    for name in inputs.files:
        if not _EXPORT_FILE.match(name):
            raise ValueError(f"{name!r} is not a {LANG}_sentences_detailed.tsv.bz2 export")
    exceptions = load_license_exceptions(inputs.raw_dir / _licenses_file(options))
    return TatoebaReader(inputs.raw_dir, inputs.paths_file, exceptions, inputs.snapshot)


SOURCE = SourceSpec(
    name="tatoeba",
    description="Turkish Tatoeba sentences from the weekly per-language export",
    source_id=lambda options: SOURCE_ID,
    build_reader=_build_reader,
    required_options=frozenset({"licenses"}),
    side_inputs=_side_inputs,
    license_page=LicensePage(LICENSE_EVIDENCE),
)
