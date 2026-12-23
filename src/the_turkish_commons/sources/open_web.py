"""Licensed, source-specific HTML pages captured into a JSONL bundle.

Each line in the raw bundle has this shape::

    {"url": "https://…", "source_doc_id": "…", "fetch_date": "2026-12-22",
     "http_status": 200, "headers": [["Content-Type", "text/html; charset=utf-8"]],
     "html_base64": "…"}

The reader decodes and scans each page itself. It requires the page to carry the
exact source license mark, checks the pinned robots.txt snapshot against both TTC
and AI-training crawlers, rejects page-level AI/TDM opt-outs, and records the
SHA-256 of the original response bytes. The acquisition step must use the
source-specific minimum request interval documented in ``docs/open-web.md``.
"""

from __future__ import annotations

import base64
import binascii
import gzip
import hashlib
import json
import re
import time
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import date
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

import orjson
from datatrove.data import Document
from datatrove.pipeline.readers.jsonl import JsonlReader
from lxml import html as lxml_html  # type: ignore[import-untyped]
from lxml.etree import ParserError  # type: ignore[import-untyped]

from the_turkish_commons.commoncrawl.extract import extract_text
from the_turkish_commons.core.ids import document_id
from the_turkish_commons.core.license_marks import license_urls_in, licenses_in_text
from the_turkish_commons.core.news import news_signals
from the_turkish_commons.core.optout import (
    RobotsTxt,
    blocked_ai_crawlers,
    content_signal_opt_outs,
    is_allowed,
    is_page_opted_out,
    page_opt_outs,
    parse_robots,
)
from the_turkish_commons.core.webpage import decode_html, scan_page
from the_turkish_commons.download import default_user_agent, file_digest
from the_turkish_commons.dt.steps import READER_STEP, mark_rejected
from the_turkish_commons.provenance import write_json_atomic
from the_turkish_commons.sources.registry import LicensePage, SourceInputs, SourceSpec

_MAX_HTML_BYTES = 24 * 1024 * 1024
_CAPTURE_RETRIES = 3
_RETRYABLE_HTTP_STATUSES = frozenset({429, 500, 502, 503, 504})
_SHA256 = re.compile(r"[0-9a-f]{64}")
_CODE_XPATH = "//pre | //code | //kbd | //samp"


# Observed browser-title suffixes, scoped to the source and end of the title.
_TITLE_SUFFIXES = {
    "opendata_konya": re.compile(
        r"(?:\s+-\s+Veri Seti)?\s+-\s+Konya Büyükşehir Belediyesi Açık Veri Platformu\s*$",
        re.IGNORECASE,
    ),
    "opendata_kadikoy": re.compile(
        r"(?:\s+-\s+Veri Seti)?\s+-\s+Kad[iı]köy Açık Veri Portalı\s*$",
        re.IGNORECASE,
    ),
    "kilavuzlar": re.compile(r"\s+·\s+Kılavuzlar\s*$"),
    "zemin": re.compile(r"\s+\|\s+Zemin\s*$"),
}


def _clean_page_title(source_id: str, title: str | None) -> str | None:
    """Remove a verified site-brand suffix, retaining the original document title."""
    if title is None or (pattern := _TITLE_SUFFIXES.get(source_id)) is None:
        return title
    return pattern.sub("", title).strip() or title


def _without_code_markup(html: str) -> str:
    """Remove code and dependent prose blocks rather than leaving broken sentences."""
    try:
        root = lxml_html.fromstring(html)
    except (ValueError, TypeError, ParserError):
        return ""
    blocks = frozenset({"p", "li", "td", "th", "dd", "dt", "h1", "h2", "h3", "h4", "h5", "h6"})
    # Standalone inline code also occurs in layout containers (for example, labels
    # in a navigation/footer div). Drop the complete nearest bounded container,
    # not the entire page. Never remove html/body/main/article as a fallback.
    containers = frozenset(
        {
            "div",
            "section",
            "header",
            "footer",
            "nav",
            "aside",
            "blockquote",
            "figcaption",
            "figure",
            "summary",
            "button",
        }
    )
    remove = set()
    for node in root.xpath(_CODE_XPATH):
        pre = next((parent for parent in node.iterancestors() if parent.tag == "pre"), None)
        if pre is not None:
            continue
        if node.tag == "pre":
            remove.add(node)
            previous = node.getprevious()
            if (
                previous is not None
                and previous.tag == "p"
                and previous.text_content().rstrip().endswith(":")
            ):
                remove.add(previous)
            continue
        block = next(
            (parent for parent in node.iterancestors() if parent.tag in blocks | containers), None
        )
        if block is None:
            # Unknown inline structure: fail closed rather than leave a broken sentence.
            return ""
        remove.add(block)
    for node in remove:
        if not any(parent in remove for parent in node.iterancestors()):
            node.drop_tree()
    # Defensive invariant: no code markup may reach the licensed prose extractor.
    if root.tag in {"pre", "code", "kbd", "samp"} or root.xpath(_CODE_XPATH):
        return ""
    return str(lxml_html.tostring(root, encoding="unicode", method="html"))


def _dataset_description(html: str, field_class: str) -> str:
    """Extract a unique catalog description, never its preview or UI."""
    try:
        root = lxml_html.fromstring(html)
    except (ValueError, TypeError, ParserError):
        return ""
    nodes = root.xpath(
        f'//*[contains(concat(" ", normalize-space(@class), " "), " {field_class} ")'
        ' and not(ancestor-or-self::*[@id="onizleme" or @id="dataset-resources"])]'
    )
    if len(nodes) != 1:
        return ""
    description = nodes[0]
    for node in description.xpath(
        './/*[@id="onizleme"] | .//table | .//script | .//style | .//iframe | .//noscript'
    ):
        node.drop_tree()
    for node in description.xpath(".//p | .//li | .//br | .//div"):
        node.tail = "\n" + (node.tail or "")
    lines = (" ".join(line.split()) for line in description.text_content().splitlines())
    return "\n\n".join(line for line in lines if line)


def _konya_dataset_description(html: str) -> str:
    return _dataset_description(html, "kv-detail-head__d")


def _kadikoy_dataset_description(html: str, title: str | None) -> str:
    """Read CKAN notes when present; do not substitute headings or catalog tables."""
    description = _dataset_description(html, "notes")
    if title and " ".join(description.split()).casefold() == " ".join(title.split()).casefold():
        return ""
    return description


@dataclass(frozen=True, slots=True)
class OpenWebProfile:
    source: str
    source_id: str
    name: str
    home: str
    host: str
    license: str
    evidence: str
    attribution: str
    robots_sha256: str
    minimum_interval: float
    path_prefixes: tuple[str, ...]
    allowed_content_kinds: frozenset[str]
    excluded_paths: tuple[str, ...] = ()
    require_author_attribution: bool = False

    def allows_path(self, path: str) -> bool:
        lowered = path.lower()
        return any(lowered.startswith(prefix) for prefix in self.path_prefixes) and not any(
            blocked in lowered for blocked in self.excluded_paths
        )


PROFILES: Mapping[str, OpenWebProfile] = {
    "zemin": OpenWebProfile(
        source="open_web_zemin",
        source_id="zemin",
        name="Zemin: Edebiyat, Dil ve Kültür Araştırmaları",
        home="https://zemindergi.com",
        host="zemindergi.com",
        license="CC-BY-4.0",
        evidence="https://zemindergi.com/index.php/pub/openaccesspolicy",
        attribution="Zemin: Edebiyat, Dil ve Kültür Araştırmaları",
        robots_sha256="6cfef1df93bdfdf0c17b735d2bfe6344136e0936c9014eb12efd7bacb80a72bf",
        minimum_interval=1.0,
        path_prefixes=("/index.php/pub/article/view/",),
        allowed_content_kinds=frozenset({"research_article", "research_note"}),
        excluded_paths=("/announcement/",),
        require_author_attribution=True,
    ),
    "kilavuzlar": OpenWebProfile(
        source="open_web_kilavuzlar",
        source_id="kilavuzlar",
        name="Kılavuzlar by Süleyman Poyraz",
        home="https://zaryob.github.io/kilavuzlar/",
        host="zaryob.github.io",
        license="CC-BY-SA-4.0",
        evidence="https://zaryob.github.io/kilavuzlar/about/?lang=tr",
        attribution="Süleyman Poyraz",
        robots_sha256="2144364f9ea10bba86b67275fa46545713f0711f57c4a4d9b854281307c3174d",
        minimum_interval=1.0,
        path_prefixes=("/kilavuzlar/",),
        allowed_content_kinds=frozenset({"guide", "overview"}),
        excluded_paths=("/kilavuzlar/arsiv/",),
    ),
    "kadikoy": OpenWebProfile(
        source="open_web_kadikoy",
        source_id="opendata_kadikoy",
        name="Kadıköy Open Data Portal",
        home="https://acikveri.kadikoy.bel.tr",
        host="acikveri.kadikoy.bel.tr",
        license="CC-BY-4.0",
        evidence="https://acikveri.kadikoy.bel.tr/tr/license",
        attribution="Kadıköy Belediyesi Açık Veri Portalı",
        robots_sha256="16ceb5ee3e0dc13aa9adf31a3ebbe45a1d965b8c2b9f72eaf84e5911e140ed95",
        minimum_interval=1.0,
        path_prefixes=(
            "/tr/dataset/",
            "/tr/showcase/",
            "/tr/pages/",
            "/tr/faq",
            "/tr/user-guide",
        ),
        allowed_content_kinds=frozenset({"dataset_description", "portal_guide"}),
        excluded_paths=("/api/", "/revision/", "/history", "/dataset/rate/"),
    ),
    "konya": OpenWebProfile(
        source="open_web_konya",
        source_id="opendata_konya",
        name="Konya Metropolitan Municipality Open Data Portal",
        home="https://acikveri.konya.bel.tr",
        host="acikveri.konya.bel.tr",
        license="CC-BY-4.0",
        evidence="https://acikveri.konya.bel.tr/license",
        attribution="Konya Büyükşehir Belediyesi Açık Veri Portalı",
        robots_sha256="303131eb2304dd489a86493199d7a46b22fad2c98b796bcb2c92968222b891c2",
        minimum_interval=10.0,
        # The current portal sitemap serves its localized catalog under /tr/.
        # Retain the root routes as well for pages that do not redirect.
        path_prefixes=(
            "/dataset/",
            "/pages/",
            "/tr/dataset/",
            "/tr/pages/",
            "/tr/faq",
            "/tr/user-guide",
        ),
        allowed_content_kinds=frozenset({"dataset_description", "portal_guide"}),
        excluded_paths=("/api/", "/revision/", "/history", "/dataset/rate/"),
    ),
    "tuzla": OpenWebProfile(
        source="open_web_tuzla",
        source_id="opendata_tuzla",
        name="Tuzla Municipality Open Data Portal",
        home="https://veri.tuzla.bel.tr",
        host="veri.tuzla.bel.tr",
        license="CC-BY-4.0",
        evidence="https://veri.tuzla.bel.tr/pages/license",
        attribution="T.C. Tuzla Belediyesi Açık Veri Portalı",
        robots_sha256="6d6055b3c1aec1be2dc478f18250a0d805ba39e2c256b8f63f34a9042fc46533",
        minimum_interval=10.0,
        path_prefixes=("/dataset/", "/pages/", "/showcase/"),
        allowed_content_kinds=frozenset({"dataset_description", "portal_guide"}),
        excluded_paths=("/api/", "/revision/", "/history", "/dataset/rate/"),
    ),
}


class LicensedWebReader(JsonlReader):
    """Turn captured pages into documents only when all source and page gates pass."""

    name = "ttc:licensed_web"

    def __init__(
        self,
        raw_dir: str | Path,
        paths_file: str | Path,
        profile: OpenWebProfile,
        robots_file: str,
        snapshot: str,
    ) -> None:
        super().__init__(
            str(raw_dir), paths_file=str(paths_file), compression="infer", add_file_path=False
        )
        self.profile = profile
        self.snapshot = snapshot
        robots_path = Path(raw_dir) / robots_file
        if robots_path.is_symlink() or not robots_path.is_file():
            raise ValueError(f"{robots_file}: expected a regular robots.txt snapshot")
        actual = file_digest(robots_path, "sha256")
        if actual != profile.robots_sha256:
            raise ValueError(
                f"{robots_file}: robots.txt SHA-256 changed for {profile.source_id}: {actual}"
            )
        self.robots = parse_robots(robots_path.read_text(encoding="utf-8"))

    def read_file(self, filepath: str) -> Iterator[Document]:  # type: ignore[override]
        with self.data_folder.open(filepath, "r", compression=self.compression) as handle:
            for line_number, line in enumerate(handle, start=1):
                try:
                    row = orjson.loads(line)
                except orjson.JSONDecodeError as error:
                    raise ValueError(f"{filepath}:{line_number}: invalid JSON") from error
                if not isinstance(row, dict):
                    raise ValueError(f"{filepath}:{line_number}: expected an object")
                yield self._document(row, filepath, line_number)

    def _document(self, row: Mapping[str, Any], filepath: str, line_number: int) -> Document:
        required = {
            "url",
            "source_doc_id",
            "content_kind",
            "fetch_date",
            "http_status",
            "headers",
            "html_base64",
        }
        if set(row) != required:
            raise ValueError(f"{filepath}:{line_number}: fields must be exactly {sorted(required)}")
        url = row["url"]
        source_doc_id = row["source_doc_id"]
        content_kind = row["content_kind"]
        fetched = row["fetch_date"]
        headers = row["headers"]
        if (
            not isinstance(url, str)
            or not isinstance(source_doc_id, str)
            or not source_doc_id
            or not isinstance(content_kind, str)
        ):
            raise ValueError(f"{filepath}:{line_number}: URL and source_doc_id are required")
        if not isinstance(fetched, str):
            raise ValueError(f"{filepath}:{line_number}: fetch_date must be an ISO date")
        try:
            date.fromisoformat(fetched)
        except ValueError as error:
            raise ValueError(f"{filepath}:{line_number}: invalid fetch_date {fetched!r}") from error
        if not isinstance(headers, list) or not all(
            isinstance(pair, list)
            and len(pair) == 2
            and all(isinstance(value, str) for value in pair)
            for pair in headers
        ):
            raise ValueError(f"{filepath}:{line_number}: headers must be string pairs")
        encoded = row["html_base64"]
        if not isinstance(encoded, str):
            raise ValueError(f"{filepath}:{line_number}: html_base64 must be a string")
        try:
            payload = base64.b64decode(encoded, validate=True)
        except (ValueError, binascii.Error) as error:
            raise ValueError(f"{filepath}:{line_number}: invalid html_base64") from error
        if not payload or len(payload) > _MAX_HTML_BYTES:
            raise ValueError(f"{filepath}:{line_number}: HTML size is out of bounds")

        profile = self.profile
        metadata: dict[str, Any] = {
            "source_id": profile.source_id,
            "source_doc_id": source_doc_id,
            "url": url,
            "title": None,
            "snapshot": self.snapshot,
            "fetch_date": fetched,
            "content_sha256": hashlib.sha256(payload).hexdigest(),
            "rights_basis": "open_license",
            "license": profile.license,
            "license_evidence": profile.evidence,
            "attribution": None,
            "doc_type": "web_page",
            "is_translation": None,
            "lang": None,
            "lang_score": None,
            "lid_score": None,
        }
        document = Document(
            text="", id=document_id(profile.source_id, source_doc_id), metadata=metadata
        )
        self.stat_update("pages_seen")

        parts = urlsplit(url)
        path = parts.path or "/"
        request_path = path + ("?" + parts.query if parts.query else "")
        if parts.scheme != "https" or parts.hostname != profile.host:
            mark_rejected(document, READER_STEP, "source_url_mismatch", None)
            return document
        if not profile.allows_path(path):
            mark_rejected(document, READER_STEP, "source_path_excluded", None)
            return document
        if content_kind not in profile.allowed_content_kinds:
            mark_rejected(document, READER_STEP, "content_kind_excluded", content_kind[:100])
            return document
        if row["http_status"] != 200:
            mark_rejected(document, READER_STEP, "http_status", str(row["http_status"])[:100])
            return document

        generic = self.robots.group_for("TTC")
        if generic is not None and not is_allowed(generic[1], request_path):
            mark_rejected(document, READER_STEP, "robots_disallowed", None)
            return document
        blocks = blocked_ai_crawlers(self.robots, request_path)
        signals = content_signal_opt_outs(self.robots)
        if blocks or signals:
            detail = ", ".join([*(f"{block.agent}:{block.via}" for block in blocks), *signals])
            mark_rejected(document, READER_STEP, "ai_opt_out", detail[:300])
            return document

        content_type = next(
            (value for name, value in headers if name.lower() == "content-type"), ""
        )
        if "html" not in content_type.lower():
            mark_rejected(document, READER_STEP, "not_html", content_type[:120] or None)
            return document
        html, _encoding = decode_html(payload, content_type)
        scan = scan_page(html)
        metadata["title"] = _clean_page_title(profile.source_id, scan.title)
        page_signals = page_opt_outs(scan.robots, scan.tdm_reservation, headers)
        if is_page_opted_out(page_signals):
            mark_rejected(document, READER_STEP, "ai_opt_out", ", ".join(page_signals))
            return document
        marks = set(scan.licenses())
        marks.update(name.label for name in license_urls_in(html))
        marks.update(name.label for name in licenses_in_text(scan.text))
        if profile.license not in marks:
            reason = "license_mismatch" if marks else "license_signal_missing"
            mark_rejected(document, READER_STEP, reason, ", ".join(sorted(marks))[:200] or None)
            return document
        authors = _page_authors(html)
        if profile.require_author_attribution and not authors:
            mark_rejected(document, READER_STEP, "author_attribution_missing", None)
            return document
        news = news_signals(url, scan.schema_types, scan.texts.get("main", ""))
        if news:
            mark_rejected(document, READER_STEP, "news", ", ".join(news)[:200])
            return document
        author_credit = ", ".join(authors)
        metadata["attribution"] = (
            f"{author_credit}; {profile.attribution}, {url}"
            if author_credit
            else f"{profile.attribution}, {url}"
        )
        metadata["doc_type"] = content_kind
        if profile.source_id == "kilavuzlar":
            html = _without_code_markup(html)
            if not html:
                mark_rejected(document, READER_STEP, "unsafe_code_context", None)
                return document
        if profile.source_id == "opendata_konya" and content_kind == "dataset_description":
            document.text = _konya_dataset_description(html)
        elif profile.source_id == "opendata_kadikoy" and content_kind == "dataset_description":
            document.text = _kadikoy_dataset_description(html, metadata["title"])
        else:
            document.text = extract_text(html)
        if not document.text.strip():
            mark_rejected(document, READER_STEP, "empty_text", None)
        return document


class _AuthorMetadataParser(HTMLParser):
    """Read high-confidence author names from citation and Dublin Core meta tags."""

    _AUTHOR_NAMES = frozenset(
        {
            "author",
            "citation_author",
            "dc.creator",
            "dc:creator",
            "dcterms.creator",
            "article:author",
        }
    )

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.authors: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() != "meta":
            return
        values = {name.lower(): (value or "").strip() for name, value in attrs}
        key = values.get("name", "") or values.get("property", "") or values.get("itemprop", "")
        author = values.get("content", "")
        if (
            key.lower() in self._AUTHOR_NAMES
            and author
            and author not in self.authors
            and len(author) <= 250
            and len(self.authors) < 20
        ):
            self.authors.append(author)


def _page_authors(html: str) -> tuple[str, ...]:
    parser = _AuthorMetadataParser()
    parser.feed(html)
    parser.close()
    return tuple(parser.authors)


def _robots_file(options: Mapping[str, Any]) -> str:
    value = options["robots_file"]
    if not isinstance(value, str) or not value or Path(value).name != value:
        raise ValueError("robots_file must name a file among the run inputs")
    return value


def source_spec(profile_name: str) -> SourceSpec:
    """Build a registry entry that pins a source's license and robots policy."""
    profile = PROFILES[profile_name]

    def source_id(_options: Mapping[str, Any]) -> str:
        return profile.source_id

    def build_reader(inputs: SourceInputs, options: Mapping[str, Any]) -> LicensedWebReader:
        return LicensedWebReader(
            inputs.raw_dir, inputs.paths_file, profile, _robots_file(options), inputs.snapshot
        )

    def side_inputs(options: Mapping[str, Any]) -> frozenset[str]:
        return frozenset({_robots_file(options)})

    # FineWeb/Gopher repetition, quality and boilerplate checks are shared with the Common Crawl
    # reader; the two quality-only filters remain flags in the output metadata.
    from the_turkish_commons.sources.commoncrawl import _filters

    return SourceSpec(
        name=profile.source,
        description=f"Licensed HTML pages from {profile.name}",
        source_id=source_id,
        build_reader=build_reader,
        filters=_filters,
        flag_steps=frozenset({"fineweb_quality", "gopher_quality"}),
        side_inputs=side_inputs,
        required_options=frozenset({"robots_file"}),
        license_page=LicensePage(profile.evidence),
    )


def capture_pages(
    profile_name: str,
    url_list: Path,
    robots_path: Path,
    output: Path,
    *,
    fetch_date: str,
    timeout: float = 30.0,
    resume: bool = False,
) -> dict[str, Any]:
    """Capture an approved URL list as a checkpointed, compressed raw input.

    The URL list is JSONL with exactly ``url``, ``source_doc_id`` and
    ``content_kind``. Every completed response is closed as its own gzip member.
    On resume the URL list, robots snapshot, profile and date must match, and each
    saved member is checked against the corresponding URL-list entry.
    """
    profile = PROFILES[profile_name]
    partial = output.with_name(output.name + ".partial")
    state_path = partial.with_name(partial.name + ".state.json")
    if output.exists():
        raise FileExistsError(f"refusing to overwrite {output}")
    if timeout <= 0:
        raise ValueError("timeout must be positive")
    try:
        date.fromisoformat(fetch_date)
    except ValueError as error:
        raise ValueError(f"fetch_date must be YYYY-MM-DD, got {fetch_date!r}") from error
    if not robots_path.is_file() or file_digest(robots_path, "sha256") != profile.robots_sha256:
        raise ValueError(f"robots.txt snapshot does not match the reviewed {profile_name} file")
    robots = parse_robots(robots_path.read_text(encoding="utf-8"))
    if content_signal_opt_outs(robots):
        raise ValueError(f"{profile_name}: robots.txt has an AI training opt-out")
    identity = {
        "format": "ttc-open-web-capture/1",
        "profile": profile_name,
        "source": profile.source_id,
        "fetch_date": fetch_date,
        "url_list_sha256": file_digest(url_list, "sha256"),
        "robots_sha256": profile.robots_sha256,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    if partial.exists() or state_path.exists():
        if not resume:
            raise FileExistsError(f"{partial} exists; pass --resume to continue it")
        if not partial.is_file() or not state_path.is_file():
            raise ValueError(
                "capture checkpoint is incomplete; preserve or remove both checkpoint files"
            )
        try:
            previous = json.loads(state_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as error:
            raise ValueError(f"invalid capture checkpoint {state_path}") from error
        if previous != identity:
            raise ValueError("capture checkpoint identity changed; use a new output path")
        count, total_bytes = _completed_capture_pages(
            partial, url_list, profile, fetch_date, robots
        )
    else:
        if resume:
            raise FileNotFoundError(f"no capture checkpoint exists for {output}")
        with (
            partial.open("wb") as raw_output,
            gzip.GzipFile(filename="", mode="wb", fileobj=raw_output, mtime=0),
        ):
            pass
        write_json_atomic(state_path, identity)
        count, total_bytes = 0, 0

    last_request = 0.0
    seen_ids: set[str] = set()
    with url_list.open(encoding="utf-8") as source:
        for line_number, line in enumerate(source, start=1):
            url, source_doc_id, kind = _capture_entry(line, url_list, line_number, profile, robots)
            if source_doc_id in seen_ids:
                raise ValueError(
                    f"{url_list}:{line_number}: duplicate source_doc_id {source_doc_id}"
                )
            seen_ids.add(source_doc_id)
            if line_number <= count:
                continue
            delay = profile.minimum_interval - (time.monotonic() - last_request)
            if count and delay > 0:
                time.sleep(delay)
            request = Request(url, headers={"User-Agent": default_user_agent()})
            for attempt in range(_CAPTURE_RETRIES + 1):
                try:
                    with urlopen(request, timeout=timeout) as response:
                        status = response.status
                        final_url = response.geturl()
                        headers = [
                            [str(name), str(value)] for name, value in response.headers.items()
                        ]
                        payload = response.read(_MAX_HTML_BYTES + 1)
                except HTTPError as error:
                    last_request = time.monotonic()
                    if error.code not in _RETRYABLE_HTTP_STATUSES or attempt == _CAPTURE_RETRIES:
                        raise ValueError(
                            f"{url_list}:{line_number}: request failed: {error}"
                        ) from error
                    error.close()
                    retry_delay = max(profile.minimum_interval, min(30.0, 2.0**attempt))
                    time.sleep(retry_delay)
                except (URLError, TimeoutError) as error:
                    last_request = time.monotonic()
                    if attempt == _CAPTURE_RETRIES:
                        raise ValueError(
                            f"{url_list}:{line_number}: request failed: {error}"
                        ) from error
                    retry_delay = max(profile.minimum_interval, min(30.0, 2.0**attempt))
                    time.sleep(retry_delay)
                except OSError as error:
                    raise ValueError(
                        f"{url_list}:{line_number}: request failed: {error}"
                    ) from error
                else:
                    last_request = time.monotonic()
                    break
            final = urlsplit(final_url)
            if (
                status != 200
                or final.scheme != "https"
                or final.hostname != profile.host
                or not profile.allows_path(final.path or "/")
                or len(payload) > _MAX_HTML_BYTES
            ):
                raise ValueError(
                    f"{url_list}:{line_number}: unexpected response {status} or redirect"
                )
            record = {
                "url": final_url,
                "source_doc_id": source_doc_id,
                "content_kind": kind,
                "fetch_date": fetch_date,
                "http_status": status,
                "headers": headers,
                "html_base64": base64.b64encode(payload).decode("ascii"),
            }
            with (
                partial.open("ab") as raw_output,
                gzip.GzipFile(filename="", mode="wb", fileobj=raw_output, mtime=0) as compressed,
            ):
                compressed.write(orjson.dumps(record) + b"\n")
            count += 1
            total_bytes += len(payload)
    partial.replace(output)
    state_path.unlink(missing_ok=True)
    return {
        "source": profile.source_id,
        "pages": count,
        "html_bytes": total_bytes,
        "bundle_bytes": output.stat().st_size,
        "sha256": file_digest(output, "sha256"),
        "minimum_interval_seconds": profile.minimum_interval,
        "robots_sha256": profile.robots_sha256,
    }


def _capture_entry(
    line: str,
    url_list: Path,
    line_number: int,
    profile: OpenWebProfile,
    robots: RobotsTxt,
) -> tuple[str, str, str]:
    try:
        entry = json.loads(line)
    except json.JSONDecodeError as error:
        raise ValueError(f"{url_list}:{line_number}: invalid JSON") from error
    expected = {"url", "source_doc_id", "content_kind"}
    if not isinstance(entry, dict) or set(entry) != expected:
        raise ValueError(f"{url_list}:{line_number}: expected fields {sorted(expected)}")
    url, source_doc_id, kind = entry["url"], entry["source_doc_id"], entry["content_kind"]
    if not all(isinstance(value, str) and value for value in (url, source_doc_id)):
        raise ValueError(f"{url_list}:{line_number}: URL and source_doc_id required")
    if not isinstance(kind, str) or kind not in profile.allowed_content_kinds:
        raise ValueError(f"{url_list}:{line_number}: content kind is not allowed")
    parts = urlsplit(url)
    path = parts.path or "/"
    request_path = path + ("?" + parts.query if parts.query else "")
    if parts.scheme != "https" or parts.hostname != profile.host:
        raise ValueError(f"{url_list}:{line_number}: URL is outside {profile.host}")
    if not profile.allows_path(path):
        raise ValueError(f"{url_list}:{line_number}: source path is excluded")
    generic = robots.group_for("TTC")
    if generic is not None and not is_allowed(generic[1], request_path):
        raise ValueError(f"{url_list}:{line_number}: robots.txt disallows this URL")
    if blocked_ai_crawlers(robots, request_path):
        raise ValueError(f"{url_list}:{line_number}: AI-training crawler opt-out on this path")
    return url, source_doc_id, kind


def _completed_capture_pages(
    partial: Path,
    url_list: Path,
    profile: OpenWebProfile,
    fetch_date: str,
    robots: RobotsTxt,
) -> tuple[int, int]:
    count = 0
    total_bytes = 0
    seen_ids: set[str] = set()
    with (
        url_list.open(encoding="utf-8") as source,
        gzip.open(partial, "rt", encoding="utf-8") as saved,
    ):
        for count, line in enumerate(saved, start=1):
            expected_line = source.readline()
            if not expected_line:
                raise ValueError("capture checkpoint contains more pages than the URL list")
            expected_url, expected_id, expected_kind = _capture_entry(
                expected_line, url_list, count, profile, robots
            )
            if expected_id in seen_ids:
                raise ValueError(f"{url_list}:{count}: duplicate source_doc_id {expected_id}")
            seen_ids.add(expected_id)
            try:
                record = json.loads(line)
                payload = base64.b64decode(record["html_base64"], validate=True)
            except (json.JSONDecodeError, KeyError, TypeError, ValueError, binascii.Error) as error:
                raise ValueError(
                    f"invalid completed response {count} in capture checkpoint"
                ) from error
            final = urlsplit(record.get("url", "")) if isinstance(record, dict) else urlsplit("")
            if (
                not isinstance(record, dict)
                or set(record)
                != {
                    "url",
                    "source_doc_id",
                    "content_kind",
                    "fetch_date",
                    "http_status",
                    "headers",
                    "html_base64",
                }
                or record["source_doc_id"] != expected_id
                or record["content_kind"] != expected_kind
                or record["fetch_date"] != fetch_date
                or record["http_status"] != 200
                or final.scheme != "https"
                or final.hostname != profile.host
                or not profile.allows_path(final.path or "/")
                or len(payload) > _MAX_HTML_BYTES
            ):
                raise ValueError(f"capture checkpoint entry {count} does not match its URL list")
            original = urlsplit(expected_url)
            if (final.path or "/", final.query) != (original.path or "/", original.query):
                raise ValueError(f"capture checkpoint entry {count} changed its source path/query")
            total_bytes += len(payload)
    return count, total_bytes
