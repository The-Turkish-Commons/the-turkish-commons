"""Web pages of approved domains from Common Crawl (phase 3 plan §7; ``docs/commoncrawl.md``).

Inputs of a run, all made by ``ttc cc-inputs`` and ``ttc cc-fetch`` and checked by SHA-256:

- ``records.warc.gz``: the listed WARC records, each the gzip member Common Crawl stores;
- ``fetched.parquet`` (side input): one row per record, with its place in the crawl and in
  ``records.warc.gz``;
- the domain review records (side input, ``configs/commoncrawl_domains.toml``).

Options: ``crawl`` (the crawl the records come from, e.g. ``CC-MAIN-2026-51``),
``fetched_file`` and ``reviews_file`` (the names of the two side inputs).

The reader rejects a record, in this order (plan §7.2): ``digest_mismatch`` (a WARC digest does
not match), ``truncated`` (Common Crawl cut the page), ``not_approved`` (no accepted review
covers the URL for this crawl; the input list should hold none), ``ai_opt_out`` (the domain's
robots.txt in the review, or the page: ``noai``, ``tdm-reservation``), ``license_mismatch`` /
``license_signal_missing`` (the page's own copy does not carry the reviewed license; another
license, or none), ``news`` (a page-level news signal, ``core.news``) and ``empty_text``.

The text is trafilatura's main text with its blocks separated by blank lines
(``commoncrawl.extract``). Filters (plan §7.3, F3-8): FineWeb-2's GopherRepetition drops;
FineWebQuality and GopherQuality only flag. Language identification is the run's
``[language]`` section (GlotLID, ``drop`` at 0.875).
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
from datatrove.data import Document
from datatrove.pipeline.filters.fineweb_quality_filter import FineWebQualityFilter
from datatrove.pipeline.filters.gopher_quality_filter import GopherQualityFilter
from datatrove.pipeline.filters.gopher_repetition_filter import GopherRepetitionFilter
from datatrove.pipeline.readers.jsonl import JsonlReader

from the_turkish_commons.commoncrawl.extract import extract_text
from the_turkish_commons.core.decision import KEEP, Decision, TextRule, reject
from the_turkish_commons.core.domains import DomainReview, DomainReviews
from the_turkish_commons.core.ids import content_sha256, document_id
from the_turkish_commons.core.license_marks import LicenseName
from the_turkish_commons.core.news import news_signals
from the_turkish_commons.core.optout import is_page_opted_out, page_opt_outs
from the_turkish_commons.core.warc import (
    WarcFormatError,
    digest_problems,
    parse_http_response,
    read_gzip_record,
)
from the_turkish_commons.core.webpage import PageScan, decode_html, scan_page
from the_turkish_commons.domain_reviews import load_domain_reviews
from the_turkish_commons.dt.steps import READER_STEP, mark_rejected
from the_turkish_commons.sources.registry import SourceInputs, SourceSpec

SOURCE_ID = "commoncrawl"
DOC_TYPE = "web_page"
LANGUAGE = "tur_Latn"

# FineWeb-2's tur_Latn filter configuration (the pilot's copy, fineweb2-tur_Latn.yml), used with
# the arguments of FineWeb-2's pipeline. The pilot measured the filters with these values.
FINEWEB2_TUR: dict[str, Any] = {
    "dup_line_frac": 0.272,
    "line_punct_thr": 0.091,
    "new_line_ratio": 0.222,
    "min_avg_word_length": 3,
    "max_avg_word_length": 21,
    "max_non_alpha_words_ratio": 0.773,
    "top_n_grams": ((2, 0.214), (3, 0.168), (4, 0.147)),
    "dup_n_grams": ((5, 0.154), (6, 0.144), (7, 0.134), (8, 0.124), (9, 0.113), (10, 0.103)),
    "stopwords": (
        "ve", "bir", "olarak", "bu", "ile", "için", "olan", "da", "de", "tarafından",
        "yılında", "sonra", "en", "daha", "ilk", "the",
    ),
}  # fmt: skip


def _approved(review: DomainReview, marks: Sequence[LicenseName]) -> list[LicenseName]:
    """The marks that name the reviewed license: the same label, or the same family with no
    version or port given (the review's license page gives the version)."""
    wanted = review.license
    found = []
    for mark in marks:
        if mark.label == wanted or (
            mark.version is None
            and mark.jurisdiction is None
            and wanted is not None
            and wanted.startswith(mark.label + "-")
        ):
            found.append(mark)
    return found


def license_gate(review: DomainReview, scan: PageScan) -> Decision:
    """Whether the page's own copy carries the reviewed license (plan §7.2, gate 3)."""
    marks = [mark.license for mark in scan.marks]
    if _approved(review, marks):
        return KEEP
    others = sorted({mark.label for mark in marks})
    if others:
        return reject("license_mismatch", ", ".join(others)[:500])
    return reject("license_signal_missing")


def page_gates(
    review: DomainReview | None, url: str, scan: PageScan, headers: Sequence[tuple[str, str]]
) -> Decision:
    """Gates 3 to 6 of plan §7.2 that read the page (not the record itself)."""
    if review is None:
        return reject("not_approved")
    domain_opt_out = sorted({block for robots in review.robots for block in robots.ai_blocked})
    domain_opt_out += sorted({s for robots in review.robots for s in robots.content_signals})
    if domain_opt_out:
        return reject("ai_opt_out", "robots.txt: " + ", ".join(domain_opt_out))
    signals = page_opt_outs(scan.robots, scan.tdm_reservation, headers)
    if is_page_opted_out(signals):
        return reject("ai_opt_out", ", ".join(signals))
    decision = license_gate(review, scan)
    if not decision.keep:
        return decision
    lead = scan.texts.get("main", "") or scan.texts.get("body", "")
    news = news_signals(url, scan.schema_types, lead)
    if news:
        return reject("news", ", ".join(news))
    return KEEP


class CommonCrawlReader(JsonlReader):
    """Read fetched WARC records into web documents (module docstring)."""

    name = "ttc:commoncrawl"

    def __init__(
        self,
        raw_dir: str | Path,
        paths_file: str | Path,
        options: Mapping[str, Any],
        reviews: DomainReviews,
    ) -> None:
        super().__init__(
            str(raw_dir), paths_file=str(paths_file), compression=None, add_file_path=False
        )
        self.raw_dir = Path(raw_dir)
        self.options = dict(options)
        self.reviews = reviews

    def read_file(self, filepath: str) -> Iterator[Document]:  # type: ignore[override]
        rows = pq.read_table(self.raw_dir / self.options["fetched_file"]).to_pylist()
        with self.data_folder.open(filepath, "rb") as handle:
            for row in rows:
                handle.seek(row["local_offset"])
                member = handle.read(row["local_length"])
                if hashlib.sha256(member).hexdigest() != row["member_sha256"]:
                    raise ValueError(
                        f"{filepath}: record of {row['url']} does not match fetched.parquet"
                    )
                yield self._document(row, member)

    def _document(self, row: Mapping[str, Any], member: bytes) -> Document:
        options = self.options
        crawl = options["crawl"]
        url = row["url"]
        review = self.reviews.allows(url, crawl)
        warc_record = {
            "filename": row["warc_filename"],
            "offset": row["warc_record_offset"],
            "length": row["warc_record_length"],
            "record_id": None,
        }
        metadata: dict[str, Any] = {
            "source_id": SOURCE_ID,
            "source_doc_id": row["url_surtkey"],
            "url": url,
            "title": None,
            "snapshot": crawl,
            "fetch_date": None,
            "content_sha256": hashlib.sha256(member).hexdigest(),
            "warc_record": warc_record,
            "rights_basis": "open_license",
            "license": None if review is None else review.license,
            "license_evidence": None,
            "license_snapshot_sha256": None,
            "attribution": None,
            "doc_type": DOC_TYPE,
            "is_translation": None,
            "rg_section": None,
            "lang": None,
            "lang_score": None,
            "lid_score": None,
        }
        document = Document(
            text="", id=document_id(SOURCE_ID, row["url_surtkey"]), metadata=metadata
        )
        if review is not None and review.license_evidence:
            evidence = review.license_evidence[0]
            metadata["license_evidence"] = evidence.url
            metadata["license_snapshot_sha256"] = evidence.payload_sha256
            metadata["attribution"] = f"{review.attribution or review.domain}; {url}"
        try:
            record = read_gzip_record(member)
            warc_record["record_id"] = record.record_id
            metadata["fetch_date"] = (record.date or "")[:10] or None
            problems = digest_problems(record)
            response = parse_http_response(record.block)
        except WarcFormatError as error:
            mark_rejected(document, READER_STEP, "digest_mismatch", f"malformed: {error}"[:200])
            return document
        metadata["content_sha256"] = content_sha256(response.payload)
        if problems:
            mark_rejected(document, READER_STEP, "digest_mismatch", ", ".join(problems))
            return document
        if row.get("content_truncated"):
            mark_rejected(document, READER_STEP, "truncated", row["content_truncated"])
            return document
        html, _ = decode_html(response.payload, response.header("Content-Type"))
        scan = scan_page(html)
        metadata["title"] = scan.title
        decision = page_gates(review, url, scan, response.headers)
        if not decision.keep:
            assert decision.reason is not None
            mark_rejected(document, READER_STEP, decision.reason, decision.detail)
            return document
        document.text = extract_text(html)
        if not document.text.strip():
            mark_rejected(document, READER_STEP, "empty_text", None)
        return document


# -- filters (plan §7.3, F3-8) -------------------------------------------------------------


def _datatrove_rule(step: Any) -> TextRule:
    def rule(text: str) -> Decision:
        result = step.filter(Document(text=text, id="filter"))
        if result is True or (isinstance(result, tuple) and result[0]):
            return KEEP
        reason = result[1] if isinstance(result, tuple) else "failed"
        return reject(str(reason))

    return rule


def _filters(options: Mapping[str, Any]) -> Sequence[tuple[str, TextRule]]:
    config = FINEWEB2_TUR
    return (
        (
            "gopher_repetition",
            _datatrove_rule(
                GopherRepetitionFilter(
                    language=LANGUAGE,
                    dup_para_frac=0,
                    dup_line_char_frac=0,
                    dup_para_char_frac=0,
                    dup_line_frac=config["dup_line_frac"],
                    top_n_grams=config["top_n_grams"],
                    dup_n_grams=config["dup_n_grams"],
                )
            ),
        ),
        (
            "fineweb_quality",
            _datatrove_rule(
                FineWebQualityFilter(
                    language=LANGUAGE,
                    short_line_thr=999,
                    char_duplicates_ratio=0.1,
                    line_punct_thr=config["line_punct_thr"],
                    new_line_ratio=config["new_line_ratio"],
                )
            ),
        ),
        (
            "gopher_quality",
            _datatrove_rule(
                GopherQualityFilter(
                    language=LANGUAGE,
                    min_avg_word_length=config["min_avg_word_length"],
                    max_avg_word_length=config["max_avg_word_length"],
                    stop_words=list(config["stopwords"]),
                    max_non_alpha_words_ratio=config["max_non_alpha_words_ratio"],
                    min_stop_words=2,
                )
            ),
        ),
    )


def _build_reader(inputs: SourceInputs, options: Mapping[str, Any]) -> CommonCrawlReader:
    reviews = load_domain_reviews(inputs.raw_dir / options["reviews_file"])
    if not any(review.valid_for(options["crawl"]) for review in reviews.accepted()):
        raise ValueError(f"no accepted domain review is valid for {options['crawl']}")
    return CommonCrawlReader(inputs.raw_dir, inputs.paths_file, options, reviews)


def _side_inputs(options: Mapping[str, Any]) -> frozenset[str]:
    return frozenset({options["fetched_file"], options["reviews_file"]})


SOURCE = SourceSpec(
    name="commoncrawl",
    description="Turkish web pages of approved domains, from Common Crawl (plan §7)",
    source_id=lambda options: SOURCE_ID,
    build_reader=_build_reader,
    filters=_filters,
    flag_steps=frozenset({"fineweb_quality", "gopher_quality"}),
    side_inputs=_side_inputs,
    required_options=frozenset({"crawl", "fetched_file", "reviews_file"}),
)
