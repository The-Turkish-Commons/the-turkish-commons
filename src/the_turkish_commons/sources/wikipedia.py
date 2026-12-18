"""Turkish Wikipedia articles from a CirrusSearch index dump (``docs/wikipedia.md``).

Inputs:

- the dump files, ``trwiki_content-<YYYYMMDD>-<NNNNN>.json.bz2`` from
  https://dumps.wikimedia.org/other/cirrus_search_index/<YYYYMMDD>/index_name=trwiki_content/;
- the Wikidata humans list written by ``ttc wikidata-humans``: a TSV file and its
  ``.json`` record (query, time, SHA-256). Both are side inputs.

Options:

- ``wikidata_humans`` (required): file name of the TSV among the inputs. The
  record ``<name>.json`` must be an input too.

Each primary page in the article namespace becomes a document, or a reader
rejection (``disambiguation``, ``living_person``, ``empty_text``,
``extraction_error``). Redirects and other namespaces are not documents and are
only counted. The snapshot is the dump name (``trwiki_content-<YYYYMMDD>``) and
the fetch date is the date the dump file was last written.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import logging
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, ClassVar
from urllib.parse import urlencode

from datatrove.data import Document

from the_turkish_commons.core.ids import content_sha256, document_id
from the_turkish_commons.core.wiki_extract import extract_article, to_markdown
from the_turkish_commons.core.wikipedia import (
    WIKIDATA_HUMANS_QUERY,
    WIKIPEDIA_OPTIONS,
    clean_article_text,
    exclusion,
    parse_wikidata_humans,
    restore_superscripts,
)
from the_turkish_commons.core.wikitext import heading_key
from the_turkish_commons.download import Downloader, file_digest
from the_turkish_commons.dt.steps import READER_STEP, mark_rejected
from the_turkish_commons.sources import cirrus
from the_turkish_commons.sources.cirrus import CirrusDumpReader
from the_turkish_commons.sources.registry import LicensePage, SourceInputs, SourceSpec

logger = logging.getLogger(__name__)

SOURCE_ID = "wikipedia_tr"
WIKI = "trwiki"
ARTICLE_URL = "https://tr.wikipedia.org/wiki/"
LICENSE = "CC-BY-SA-4.0"
LICENSE_EVIDENCE = "https://dumps.wikimedia.org/legal.html"
QLEVER_ENDPOINT = "https://qlever.dev/api/wikidata"


def article_url(title: str) -> str:
    return cirrus.page_url(ARTICLE_URL, title)


def record_path(tsv_path: Path) -> Path:
    """The ``.json`` record written next to a Wikidata humans TSV."""
    return tsv_path.with_name(tsv_path.name + ".json")


def load_wikidata_humans(tsv_path: Path) -> dict[str, tuple[int, ...]]:
    """Read a Wikidata humans TSV after checking it against its record.

    Raises ``ValueError`` if the record is missing, was made with another query
    or does not match the file.
    """
    try:
        record = json.loads(record_path(tsv_path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ValueError(f"cannot read the record of {tsv_path.name}: {error}") from None
    if record.get("query") != WIKIDATA_HUMANS_QUERY:
        raise ValueError(f"{tsv_path.name} was made with another query; run ttc wikidata-humans")
    if record.get("sha256") != file_digest(tsv_path, "sha256"):
        raise ValueError(f"{tsv_path.name} does not match the SHA-256 in its record")
    with tsv_path.open(encoding="utf-8") as handle:
        humans = parse_wikidata_humans(handle)
    logger.info(
        "wikidata humans loaded",
        extra={
            "file": tsv_path.name,
            "queried_at": record.get("queried_at"),
            "humans": len(humans),
        },
    )
    return humans


def fetch_wikidata_humans(
    dest: Path, *, downloader: Downloader | None = None, endpoint: str = QLEVER_ENDPOINT
) -> dict[str, Any]:
    """Run ``WIKIDATA_HUMANS_QUERY`` on a QLever endpoint, save the TSV and its record.

    The record (``<dest>.json``) holds the endpoint, query, time and SHA-256 of
    the result. Existing files are not overwritten. Raises ``ValueError`` if the
    response is not the expected TSV (e.g. an error message).
    """
    record_file = record_path(dest)
    for path in (dest, record_file):
        if path.exists():
            raise FileExistsError(f"{path} already exists; query results are never overwritten")
    dest.parent.mkdir(parents=True, exist_ok=True)
    # A query result cannot be resumed: never continue a partial download.
    dest.with_name(dest.name + ".part").unlink(missing_ok=True)
    url = endpoint + "?" + urlencode({"query": WIKIDATA_HUMANS_QUERY, "action": "tsv_export"})
    queried_at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    (downloader or Downloader()).fetch(url, dest)
    try:
        with dest.open(encoding="utf-8") as handle:
            humans = parse_wikidata_humans(handle)
    except (UnicodeDecodeError, ValueError) as error:
        dest.unlink()
        raise ValueError(f"unexpected response from {endpoint}: {error}") from None
    record = {
        "endpoint": endpoint,
        "query": WIKIDATA_HUMANS_QUERY,
        "query_sha256": hashlib.sha256(WIKIDATA_HUMANS_QUERY.encode()).hexdigest(),
        "queried_at": queried_at,
        "sha256": file_digest(dest, "sha256"),
        "humans": len(humans),
    }
    record_file.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    return record


def dump_snapshot(filename: str) -> str:
    """``trwiki_content-20261213`` for ``trwiki_content-20261213-00000.json.bz2``."""
    return cirrus.dump_snapshot(filename, WIKI)


class CirrusWikipediaReader(CirrusDumpReader):
    """Read CirrusSearch dump files into Wikipedia article documents."""

    name = "ttc:wikipedia_cirrus"
    wiki = WIKI
    content_fields: ClassVar[cirrus.FieldTypes] = {"category": (list,)}

    def __init__(
        self,
        raw_dir: str | Path,
        paths_file: str | Path,
        humans: Mapping[str, tuple[int, ...]],
    ) -> None:
        super().__init__(raw_dir, paths_file)
        self.humans = dict(humans)

    def _document(self, record: dict[str, Any], snapshot: str, fetch_date: str) -> Document:
        title = record["title"]
        source_doc_id = str(record["page_id"])
        url = article_url(title)
        metadata: dict[str, Any] = {
            "source_id": SOURCE_ID,
            "source_doc_id": source_doc_id,
            "url": url,
            "title": title,
            "snapshot": snapshot,
            "fetch_date": fetch_date,
            "content_sha256": content_sha256(record["source_text"]),
            "rights_basis": "open_license",
            "license": LICENSE,
            "license_evidence": LICENSE_EVIDENCE,
            "attribution": f"Wikipedia contributors, {url}",
            "doc_type": None,
            "rg_section": None,
            "lang": None,
            "lang_score": None,
            "lid_score": None,
            "revision": record["version"],
            "wikidata_item": record.get("wikibase_item"),
        }
        document = Document(text="", id=document_id(SOURCE_ID, source_doc_id), metadata=metadata)
        excluded = exclusion(list(record["category"]), record.get("wikibase_item"), self.humans)
        if excluded is not None:
            self.stat_update(f"{excluded.reason}_{excluded.detail}")
            mark_rejected(document, READER_STEP, excluded.reason, excluded.detail)
            return document
        try:
            extraction = extract_article(
                record["text"],
                record["source_text"],
                WIKIPEDIA_OPTIONS,
            )
        except Exception as error:  # one unparsable page must not stop a whole dump file
            mark_rejected(document, READER_STEP, "extraction_error", type(error).__name__)
            return document
        document.text = restore_superscripts(
            clean_article_text(to_markdown(extraction.blocks)), record["source_text"]
        )
        stats = dataclasses.asdict(extraction.stats)
        metadata["extraction"] = stats
        metadata["dropped_sections"] = list(extraction.dropped_sections)
        for key, value in stats.items():
            self.stat_update(f"extraction_{key}", value=value)
        for title_dropped in extraction.dropped_sections:
            self.stat_update(f"dropped_section:{heading_key(title_dropped)}")
        if not document.text.strip():
            mark_rejected(document, READER_STEP, "empty_text", None)
        return document


def _humans_file(options: Mapping[str, Any]) -> str:
    name = options["wikidata_humans"]
    if not isinstance(name, str) or not name or "/" in name:
        raise ValueError("wikidata_humans must be the file name of an input")
    return name


def _side_inputs(options: Mapping[str, Any]) -> frozenset[str]:
    name = _humans_file(options)
    return frozenset({name, record_path(Path(name)).name})


def _build_reader(inputs: SourceInputs, options: Mapping[str, Any]) -> CirrusWikipediaReader:
    for name in inputs.files:
        dump_snapshot(name)
    humans = load_wikidata_humans(inputs.raw_dir / _humans_file(options))
    return CirrusWikipediaReader(inputs.raw_dir, inputs.paths_file, humans)


SOURCE = SourceSpec(
    name="wikipedia",
    description="Turkish Wikipedia articles from a CirrusSearch index dump",
    source_id=lambda options: SOURCE_ID,
    build_reader=_build_reader,
    required_options=frozenset({"wikidata_humans"}),
    side_inputs=_side_inputs,
    license_page=LicensePage(LICENSE_EVIDENCE),
)
