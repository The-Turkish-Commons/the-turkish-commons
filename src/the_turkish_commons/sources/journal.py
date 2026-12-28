"""Open-access journals on OJS: research articles read from their PDF galleys.

``ttc journal-capture JOURNAL ROBOTS OUTPUT_DIR --fetch-date DATE`` harvests the journal's
OAI-PMH records (``oai_dc``), keeps those in scope (``core.journal.oai_rejection``), and for each
fetches the article landing page and, when the page passes its gates, the article's own PDF
galley (never a whole-issue file). Requests go one at a time, at least the journal's interval
apart (the larger of 1 s and robots.txt's ``Crawl-delay``), only to paths that the pinned
robots.txt allows for TTC and for every AI-training crawler. A 401, 403 or 429 answer, or a bot
check page, stops the journal: nothing is retried around it (``JournalBlocked``).

The capture directory holds ``oai/`` (the responses as served), ``candidates.jsonl`` (every
record with its scope decision) and ``articles.jsonl.gz``, one gzip member per article::

    {"source_doc_id": "506", "oai_identifier": "oai:…:article/506", "url": "https://…",
     "fetch_date": "2026-12-23", "http_status": 200, "headers": [[…]], "html_base64": "…",
     "pdf_url": "https://…/article/download/506/476", "pdf_status": 200,
     "pdf_headers": [[…]], "pdf_base64": "…"}

The PDF fields are null when the page failed a gate at capture. ``--resume`` continues an
interrupted capture. ``JournalReader`` re-applies every gate and reads the PDF with ``core.pdf``.
"""

from __future__ import annotations

import base64
import binascii
import gzip
import hashlib
import json
import re
import time
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen

import orjson
from datatrove.data import Document
from datatrove.pipeline.readers.jsonl import JsonlReader

from the_turkish_commons.core.ids import document_id
from the_turkish_commons.core.journal import (
    OaiRecord,
    Scope,
    article_page,
    oai_rejection,
    page_rejection,
    parse_oai_page,
    turkish_galley,
)
from the_turkish_commons.core.license_marks import LicenseName
from the_turkish_commons.core.optout import (
    RobotsTxt,
    blocked_ai_crawlers,
    content_signal_opt_outs,
    is_allowed,
    parse_robots,
)
from the_turkish_commons.core.pdf import (
    GARBLED_MAX,
    PdfRejected,
    ai_generation_statement,
    article_text,
    clean_text,
    full_text,
    garbled_ratio,
    pdf_license_conflicts,
    read_pdf,
    strip_apparatus,
)
from the_turkish_commons.core.webpage import decode_html
from the_turkish_commons.download import default_user_agent, file_digest
from the_turkish_commons.dt.steps import READER_STEP, mark_rejected
from the_turkish_commons.sources.registry import LicensePage, SourceInputs, SourceSpec

_MAX_PAGE_BYTES = 8 * 1024 * 1024
_MAX_PDF_BYTES = 50 * 1024 * 1024
_RETRIES = 3
_RETRYABLE = frozenset({500, 502, 503, 504})
_BLOCKING = frozenset({401, 403, 429})
_CHALLENGE = re.compile(
    rb"Just a moment\.\.\.|cf-chl|challenge-platform|captcha|Attention Required|ddos-guard|"
    rb"verify you are human",
    re.I,
)
_CHALLENGE_MAX_BYTES = 60_000
"""Bot-check pages are small HTML pages; larger pages are articles that may mention a CAPTCHA."""
MIN_BODY_CHARS = 1500
"""An article body shorter than this after cleanup is not a research article (``too_short``)."""


@dataclass(frozen=True, slots=True)
class JournalProfile:
    key: str
    source_id: str
    name: str
    host: str
    oai_base: str
    evidence: str
    robots_sha256: str
    minimum_interval: float = 1.0
    scope: Scope = field(default_factory=Scope)
    archive: str | None = None
    """For a journal without OAI-PMH: its issue archive page, whose volume pages list the
    articles (TEAD). ``oai_base`` is then unused."""

    @property
    def source(self) -> str:
        return f"journal_{self.key}"

    @property
    def license_name(self) -> LicenseName:
        return _license_name(self.scope.license)

    def pdf_conflicts(self, text: str) -> list[str]:
        """License statements in a PDF that fit none of the journal's licenses."""
        conflicts, _supporting = pdf_license_conflicts(text, self.license_name)
        if self.scope.stricter_license:
            stricter, _ = pdf_license_conflicts(text, _license_name(self.scope.stricter_license))
            conflicts = sorted(set(conflicts) & set(stricter))
        return conflicts


def _license_name(license_id: str) -> LicenseName:
    family, version = license_id.removeprefix("CC-").lower().rsplit("-", 1)
    return LicenseName(family, version)


_CACHE_ONLY = "6cfef1df93bdfdf0c17b735d2bfe6344136e0936c9014eb12efd7bacb80a72bf"
"""robots.txt that only closes ``/cache/`` (standard OJS), served by most of the journals."""


def _ojs(
    key: str, name: str, host: str, root: str, evidence: str, robots: str = _CACHE_ONLY, **kw: Any
) -> JournalProfile:
    return JournalProfile(
        key=key,
        source_id=f"journal_{key}",
        name=name,
        host=host,
        oai_base=f"https://{host}{root}/oai",
        evidence=evidence,
        robots_sha256=robots,
        **kw,
    )


PROFILES: Mapping[str, JournalProfile] = {
    profile.key: profile
    for profile in (
        # Zemin's full text is prepared and reviewed for the next full release (v0.3); the
        # v0.2.1 source "zemin" (abstracts and references) is not changed by an additive release.
        JournalProfile(
            key="zemin",
            source_id="zemin",
            name="Zemin: Edebiyat, Dil ve Kültür Araştırmaları",
            host="zemindergi.com",
            oai_base="https://zemindergi.com/index.php/pub/oai",
            evidence="https://zemindergi.com/index.php/pub/openaccesspolicy",
            robots_sha256=_CACHE_ONLY,
            scope=Scope(min_year=2021, excluded_sections=("Belgeler",)),
        ),
        _ojs(
            "dede_korkut",
            "Dede Korkut Türk Dili ve Edebiyatı Araştırmaları Dergisi",
            "dedekorkutdergisi.com.tr",
            "/index.php/pub",
            "https://dedekorkutdergisi.com.tr/index.php/pub/openaccesspolicy",
            robots="f58c1799f9835fda5cae08a0c00ea1bfe2993ec3fc1f434467f8ca1716f39db4",
        ),
        _ojs(
            "nesir",
            "Nesir: Journal of Literary Studies",
            "nesirdergisi.com",
            "/index.php/nesir",
            "https://nesirdergisi.com/index.php/nesir/open-access-policy2",
            robots="555802fe2b1250c9df6952bb1ec1d1ada6b5f241140f76b0adb7ec1e0530edfb",
        ),
        _ojs(
            "language_and_awareness",
            "International Journal of Language and Awareness",
            "journals.gen.tr",
            "/index.php/ijla",
            "https://journals.gen.tr/index.php/ijla/openaccesspolicy",
        ),
        _ojs(
            "turk_dunyasi_ve_turkce_ogretimi",
            "Türk Dünyası ve Türkçe Öğretimi",
            "tdtodergisi.com",
            "/index.php/tdto",
            "https://www.tdtodergisi.com/index.php/tdto/about",
        ),
        _ojs(
            "ijesos",
            "International Journal of Educational and Social Sciences",
            "ijesos.com",
            "/index.php/pub",
            "https://ijesos.com/index.php/pub/licensing",
        ),
        _ojs(
            "turkad",
            "Türkiye Araştırmaları Dergisi",
            "turkad.org",
            "/index.php/pub",
            "https://turkad.org/index.php/pub/licensing",
        ),
        _ojs(
            "sosyal_gelisim",
            "Sosyal Gelişim Dergisi",
            "sosyalgelisimdergisi.com",
            "/index.php/pub",
            "https://sosyalgelisimdergisi.com/index.php/pub/openaccesspolicy",
        ),
        _ojs(
            "dil_ve_kultur_calismalari",
            "Disiplinlerarası Dil ve Kültür Çalışmaları",
            "dilkulturcalismalari.com",
            "/index.php/pub",
            "https://dilkulturcalismalari.com/index.php/pub/licensing",
        ),
        _ojs(
            "tdei",
            "Türk Dili ve Edebiyatı İncelemeleri Dergisi",
            "tdeidergisi.com",
            "/index.php/pub",
            "https://tdeidergisi.com/index.php/pub/licensing",
        ),
        _ojs(
            "burana",
            "BURANA - Türkoloji Araştırmaları Dergisi",
            "buranadergisi.com",
            "/index.php/pub",
            "https://buranadergisi.com/index.php/pub/licensing",
        ),
        _ojs(
            "tamga",
            "TAMGA - Türkiye Göstergebilim Araştırmaları Dergisi",
            "e-tamga.com",
            "/index.php/pub",
            "https://e-tamga.com/index.php/pub/licensing",
        ),
        _ojs(
            "jomra",
            "Journal of the Music Research Association",
            "jomra.org",
            "/index.php/journal/tr",
            "https://www.jomra.org/index.php/journal/tr/about",
        ),
        _ojs(
            "ulakdil",
            "UlakDil",
            "ulakdil.com",
            "/index.php/pub",
            "https://ulakdil.com/index.php/pub/openaccesspolicy",
        ),
        _ojs(
            "sublime_porte",
            "Sublime Porte: Journal of Studies in the Transmissions of Thought",
            "sublimeporte.org",
            "/index.php/pub",
            "https://www.sublimeporte.org/index.php/pub/openaccesspolicy",
        ),
        _ojs(
            "turkeri",
            "Türkeri Dil ve Edebiyat Dergisi",
            "turkeridergisi.com",
            "/index.php/pub",
            "https://turkeridergisi.com/index.php/pub/openaccesspolicy",
        ),
        _ojs(
            "balkan_spectrum",
            "Balkan Spectrum Journal",
            "balkansj.com",
            "/index.php/pub",
            "https://balkansj.com/index.php/pub/about/submissions",
        ),
        _ojs(
            "ulakbilge",
            "Ulakbilge Sosyal Bilimler Dergisi",
            "ulakbilge.com",
            "/tr",
            "https://ulakbilge.com/tr/telif-hakki-ve-lisans",
            robots="5c0ac80d0f6c2abf337ddc94d17bf9c705e489dbc93c018e83e989a8c93b85de",
            minimum_interval=2.0,
            scope=Scope(min_issue=98),
        ),
        _ojs(
            "idil",
            "idil Sanat ve Dil Dergisi",
            "idildergisi.com",
            "/tr",
            "https://idildergisi.com/tr/telif-hakki",
            robots="8d606e102fb03195023b87061f303136a4537b01af226c1965d9c88b022a960b",
            minimum_interval=2.0,
            scope=Scope(min_issue=123),
        ),
        JournalProfile(
            key="tead",
            source_id="journal_tead",
            name="Türk Edebiyatları Araştırma Dergisi (TEAD)",
            host="tea-der.com",
            oai_base="",
            evidence="https://tea-der.com/home/copyright-and-access",
            robots_sha256="7cbf612660178f39eff4911ec0d991d6fffd1c389180171b81dfb32ab1f245df",
            scope=Scope(page_language=False),
            archive="https://tea-der.com/archive",
        ),
        # v0.2.3 (source-audit-v0.2.3.md).
        _ojs(
            "tarih_tetkikleri",
            "Tarih Tetkikleri Dergisi",
            "tarihtetkikleri.com",
            "/index.php/pub",
            "https://tarihtetkikleri.com/index.php/pub/licensing",
        ),
        _ojs(
            "sportif_bakis",
            "Sportif Bakış: Spor ve Eğitim Bilimleri Dergisi",
            "sportifbakis.com",
            "/index.php/pub",
            "https://sportifbakis.com/index.php/pub/licensing",
        ),
        _ojs(
            "nortis",
            "Nortis Journal of Sports Sciences",
            "nortisjournal.com",
            "/index.php/pub",
            "https://nortisjournal.com/index.php/pub/licensing",
        ),
        # CC BY-SA 4.0 from 2021 (its policy page: CC BY 4.0 before, but those records carry no
        # license); the documents go to the cc_by_sa subset. Its research sections are named by
        # field; editorials stay out.
        _ojs(
            "ated",
            "Araştırma Temelli Etkinlik Dergisi (ATED)",
            "www.ated.info.tr",
            "/index.php/ated",
            "https://www.ated.info.tr/index.php/ated/policies",
            scope=Scope(
                license="CC-BY-SA-4.0",
                min_year=2021,
                research_sections=(
                    "Science Education Research Articles",
                    "Mathematics Education Research Articles",
                    "Special Education Research Articles",
                    "Early Childhood Education Research Articles",
                    "Social Sciences Education Research Articles",
                    "Turkish Language Teaching Research Articles",
                ),
            ),
        ),
        # v0.2.4 (source-audit-v0.2.4.md): journals from the ttc-1000 source list.
        _ojs(
            "aharde",
            "Uluslararası Ahıska Araştırmaları Dergisi (AHARDE)",
            "aharde.com",
            "/index.php/pub",
            "https://aharde.com/index.php/pub/licensing",
        ),
        _ojs(
            "atlantis",
            "ATLANTİS Uluslararası Tarih Dergisi",
            "atlantistarih.com",
            "/index.php/pub",
            "https://atlantistarih.com/index.php/pub/licensing",
        ),
        _ojs(
            "turmr",
            "Turkish Management Review",
            "turmr.com",
            "/index.php/turmr",
            "https://turmr.com/index.php/turmr/licensing",
        ),
        # The article records and pages say CC BY 4.0; the site's license block links CC BY-SA
        # 4.0 (with a CC BY badge). By the conflicting-signals rule the documents carry CC BY-SA
        # 4.0 and go to the cc_by_sa subset. Its research section is "Araştırmalar ve
        # İncelemeler"; the license block is on every page, the about page included.
        _ojs(
            "fsm",
            "FSM İlmî Araştırmalar İnsan ve Toplum Bilimleri Dergisi",
            "dergi.fsm.edu.tr",
            "/index.php/ia/tr",
            "https://dergi.fsm.edu.tr/index.php/ia/tr/about",
            robots="994d2ec745ec4910894b1d6ea92a28b71f44d5929619a2bc4b6df4a18d8a4cd7",
            scope=Scope(
                stricter_license="CC-BY-SA-4.0",
                research_sections=("Araştırmalar ve İncelemeler",),
            ),
        ),
        # A4 of the v0.2.2 audit, left out then: its copyright notice gives a CC BY 4.0 badge
        # and adds a "same license" (ShareAlike) condition. By the conflicting-signals rule the
        # documents carry CC BY-SA 4.0 (cc_by_sa subset).
        _ojs(
            "ibn_haldun",
            "İbn Haldun Çalışmaları",
            "journal.ihu.edu.tr",
            "/index.php/ihu1",
            "https://journal.ihu.edu.tr/index.php/ihu1/copyrightNotice",
            robots="96daae1f3b789bdca9f3ee27b8d31e947a5e40537d7cd69821e69c6b28de8c03",
            scope=Scope(stricter_license="CC-BY-SA-4.0"),
            # The site answers slowly (about 1.5 minutes for a page on 2026-12-28): one request at
            # least every 5 s, with a long timeout (scripts/prepare-v024.py, TIMEOUTS).
            minimum_interval=5.0,
        ),
    )
}
"""Journals that passed the v0.2.2, v0.2.3 and v0.2.4 source audits (``source-audit-v0.2.2.md``,
``source-audit-v0.2.3.md``, ``source-audit-v0.2.4.md``). Bilgi Dünyası answers article PDF
requests with a bot check and is left out; Folklor/Edebiyat and Ankara Araştırmaları (no
article-level license mark) failed the audit. İbn Haldun Çalışmaları failed the v0.2.2 audit
(conflicting license signals) and returns in v0.2.4 under CC BY-SA 4.0. TEAD has no OAI-PMH: its
articles come from its volume pages, and its robots.txt address serves an HTML page with no rules
(pinned as served)."""


class JournalBlocked(RuntimeError):
    """The journal answered with a block or a bot check: its capture stops."""


# -- capture ----------------------------------------------------------------------------------


@dataclass
class _Fetcher:
    profile: JournalProfile
    robots: RobotsTxt
    interval: float
    timeout: float
    last: float = 0.0

    def allowed(self, url: str) -> bool:
        parts = urlsplit(url)
        if parts.scheme != "https" or parts.hostname != self.profile.host:
            return False
        path = (parts.path or "/") + ("?" + parts.query if parts.query else "")
        group = self.robots.group_for("TTC")
        if group is not None and not is_allowed(group[1], path):
            return False
        return not blocked_ai_crawlers(self.robots, path)

    def get(self, url: str, limit: int) -> tuple[int, str, list[list[str]], bytes]:
        if not self.allowed(url):
            raise ValueError(f"{url}: outside {self.profile.host} or closed by robots.txt")
        for attempt in range(_RETRIES + 1):
            wait = self.interval - (time.monotonic() - self.last)
            if wait > 0:
                time.sleep(wait)
            request = Request(url, headers={"User-Agent": default_user_agent()})
            try:
                with urlopen(request, timeout=self.timeout) as response:
                    status, final = response.status, response.geturl()
                    headers = [[str(k), str(v)] for k, v in response.headers.items()]
                    body = response.read(limit + 1)
            except HTTPError as error:
                self.last = time.monotonic()
                status, final = error.code, error.geturl() or url
                headers = [[str(k), str(v)] for k, v in error.headers.items()]
                body = error.read(limit + 1)
                error.close()
                if status in _RETRYABLE and attempt < _RETRIES:
                    time.sleep(max(self.interval, min(30.0, 2.0**attempt)))
                    continue
            except (URLError, TimeoutError) as error:
                self.last = time.monotonic()
                if attempt == _RETRIES:
                    raise ValueError(f"{url}: request failed: {error}") from error
                time.sleep(max(self.interval, min(30.0, 2.0**attempt)))
                continue
            self.last = time.monotonic()
            content_type = next((v for k, v in headers if k.lower() == "content-type"), "")
            challenge = (
                "html" in content_type.lower()
                and len(body) < _CHALLENGE_MAX_BYTES
                and _CHALLENGE.search(body) is not None
            )
            if status in _BLOCKING or challenge:
                raise JournalBlocked(f"{url}: HTTP {status}, block or bot check")
            if not self.allowed(final):
                raise ValueError(f"{url}: redirected to {final}, outside the allowed paths")
            if len(body) > limit:
                raise ValueError(f"{url}: response larger than {limit} bytes")
            return status, final, headers, body
        raise ValueError(f"{url}: request failed")


def _crawl_delay(text: str) -> float:
    delays = [
        float(found.group(1))
        for found in re.finditer(r"(?im)^\s*crawl-delay\s*:\s*([0-9.]+)\s*$", text)
    ]
    return max(delays, default=0.0)


def _download_url(galley: str) -> str:
    found = re.search(r"/article/view/(\d+)/(\d+)$", galley)
    if found is None:
        raise ValueError(f"not a galley URL: {galley}")
    return galley[: found.start()] + f"/article/download/{found.group(1)}/{found.group(2)}"


def _done_ids(path: Path) -> set[str]:
    """IDs of the articles already captured. A last member cut short by an interruption is
    dropped (the file is rewritten with the whole rows) and its article captured again."""
    if not path.exists():
        return set()
    rows: list[bytes] = []
    whole = True
    with gzip.open(path, "rb") as handle:
        try:
            for line in handle:
                rows.append(line)
        except (EOFError, OSError):
            whole = False
    complete = [row for row in rows if row.endswith(b"\n")]
    if not whole or len(complete) != len(rows):
        repaired = path.with_name(path.name + ".repair")
        with repaired.open("wb") as raw:
            for row in complete:
                with gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as member:
                    member.write(row)
        repaired.replace(path)
    return {orjson.loads(row)["source_doc_id"] for row in complete}


def capture_journal(
    key: str,
    robots_path: Path,
    output: Path,
    *,
    fetch_date: str,
    resume: bool = False,
    timeout: float = 60.0,
    limit: int | None = None,
) -> dict[str, Any]:
    """Harvest and capture one journal (see the module description); returns a summary."""
    profile = PROFILES[key]
    date.fromisoformat(fetch_date)
    if not robots_path.is_file() or file_digest(robots_path, "sha256") != profile.robots_sha256:
        raise ValueError(f"{robots_path}: not the reviewed robots.txt of {key}")
    robots_text = robots_path.read_text(encoding="utf-8")
    robots = parse_robots(robots_text)
    if content_signal_opt_outs(robots):
        raise ValueError(f"{key}: robots.txt has an AI training opt-out")
    state_path = output / "capture.json"
    identity = {
        "format": "ttc-journal-capture/1",
        "journal": key,
        "fetch_date": fetch_date,
        "robots_sha256": profile.robots_sha256,
    }
    if output.exists() and any(output.iterdir()):
        if not resume:
            raise FileExistsError(f"{output} is not empty; pass --resume to continue it")
        if json.loads(state_path.read_text(encoding="utf-8")) != identity:
            raise ValueError("capture identity changed; use a new output directory")
    elif resume:
        raise FileNotFoundError(f"nothing to resume in {output}")
    output.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps(identity, indent=2) + "\n", encoding="utf-8")
    fetcher = _Fetcher(
        profile, robots, max(profile.minimum_interval, _crawl_delay(robots_text)), timeout
    )
    try:
        candidates = (
            _harvest_archive(profile, fetcher, output / "archive")
            if profile.archive
            else _harvest(profile, fetcher, output / "oai")
        )
        articles = output / "articles.jsonl.gz"
        done = _done_ids(articles)
        counts: dict[str, int] = {}
        captured = 0
        with (output / "candidates.jsonl").open("w", encoding="utf-8") as listing:
            for record, reason in candidates:
                listing.write(
                    json.dumps({"identifier": record.identifier, "reason": reason}) + "\n"
                )
                counts[reason or "in_scope"] = counts.get(reason or "in_scope", 0) + 1
        for record, reason in candidates:
            if reason is not None:
                continue
            doc_id = re.search(r"(\d+)$", record.landing_urls[0])
            source_doc_id = doc_id.group(1) if doc_id else record.identifier
            if source_doc_id in done:
                continue
            if limit is not None and captured >= limit:
                break
            row = _capture_article(
                fetcher,
                profile,
                record.identifier,
                source_doc_id,
                record.landing_urls[0],
                record.galley_urls,
                fetch_date,
            )
            with (
                articles.open("ab") as raw,
                gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as member,
            ):
                member.write(orjson.dumps(row) + b"\n")
            done.add(source_doc_id)
            captured += 1
    except JournalBlocked as blocked:
        (output / "blocked.json").write_text(
            json.dumps({"journal": key, "reason": str(blocked)}, indent=2) + "\n", encoding="utf-8"
        )
        raise
    return {"journal": key, "records": len(candidates), "scope": counts, "articles": len(done)}


def _harvest(
    profile: JournalProfile, fetcher: _Fetcher, folder: Path
) -> list[tuple[Any, str | None]]:
    """All OAI records with their scope decision. A complete earlier harvest is reused."""
    complete = folder / "complete"
    if not complete.exists():
        if folder.exists():
            for old in folder.glob("page-*.xml"):
                old.unlink()
        folder.mkdir(parents=True, exist_ok=True)
        url: str | None = f"{profile.oai_base}?verb=ListRecords&metadataPrefix=oai_dc"
        number = 0
        while url is not None:
            status, _final, _headers, body = fetcher.get(url, 64 * 1024 * 1024)
            if status != 200:
                raise ValueError(f"{url}: HTTP {status}")
            number += 1
            (folder / f"page-{number:04d}.xml").write_bytes(body)
            _records, token = parse_oai_page(body)
            url = (
                f"{profile.oai_base}?verb=ListRecords&resumptionToken={quote(token, safe='')}"
                if token
                else None
            )
        complete.write_text(f"{number}\n", encoding="utf-8")
    records = []
    for page in sorted(folder.glob("page-*.xml")):
        records.extend(parse_oai_page(page.read_bytes())[0])
    seen: set[str] = set()
    out = []
    for record in sorted(records, key=lambda item: item.identifier):
        if record.identifier in seen:
            continue
        seen.add(record.identifier)
        out.append((record, oai_rejection(record, profile.scope)))
    return out


_TEAD_ARTICLE = re.compile(r'href="(/article/[a-z0-9-]+-\d+)"')
_TEAD_VOLUME = re.compile(r'href="(/volume-\d+/issue-\d+)"')
_TEAD_PDF = re.compile(r'href="(/download_alt/\d+/[a-z0-9-]+\(tr\)\.pdf)"')


def _harvest_archive(
    profile: JournalProfile, fetcher: _Fetcher, folder: Path
) -> list[tuple[Any, str | None]]:
    """Articles listed on the volume pages of a journal's archive (TEAD), all in scope; the
    pages are saved as served. A complete earlier harvest is reused."""
    assert profile.archive is not None
    root = f"https://{profile.host}"
    complete = folder / "complete"
    if not complete.exists():
        folder.mkdir(parents=True, exist_ok=True)
        status, _final, _headers, body = fetcher.get(profile.archive, _MAX_PAGE_BYTES)
        if status != 200:
            raise ValueError(f"{profile.archive}: HTTP {status}")
        (folder / "archive.html").write_bytes(body)
        volumes = sorted(set(_TEAD_VOLUME.findall(body.decode("utf-8", "replace"))))
        for number, volume in enumerate(volumes, start=1):
            status, _final, _headers, page = fetcher.get(root + volume, _MAX_PAGE_BYTES)
            if status != 200:
                raise ValueError(f"{volume}: HTTP {status}")
            (folder / f"volume-{number:03d}.html").write_bytes(page)
        complete.write_text(f"{len(volumes)}\n", encoding="utf-8")
    links: set[str] = set()
    for page_file in sorted(folder.glob("volume-*.html")):
        links.update(_TEAD_ARTICLE.findall(page_file.read_text("utf-8", "replace")))
    return [
        (OaiRecord(identifier=root + link, deleted=False, landing_urls=(root + link,)), None)
        for link in sorted(links)
    ]


def _capture_article(
    fetcher: _Fetcher,
    profile: JournalProfile,
    identifier: str,
    source_doc_id: str,
    landing: str,
    galleys: Sequence[str],
    fetch_date: str,
) -> dict[str, Any]:
    status, final, headers, body = fetcher.get(landing, _MAX_PAGE_BYTES)
    row: dict[str, Any] = {
        "source_doc_id": source_doc_id,
        "oai_identifier": identifier,
        "url": final,
        "fetch_date": fetch_date,
        "http_status": status,
        "headers": headers,
        "html_base64": base64.b64encode(body).decode("ascii"),
        "pdf_url": None,
        "pdf_status": None,
        "pdf_headers": None,
        "pdf_base64": None,
    }
    if status != 200:
        return row
    content_type = next((v for k, v in headers if k.lower() == "content-type"), "")
    html, _ = decode_html(body, content_type)
    if page_rejection(article_page(html, [(k, v) for k, v in headers]), profile.scope):
        return row
    if galleys:
        pdf_url = _download_url(turkish_galley(html, galleys) or galleys[0])
    else:
        found = _TEAD_PDF.search(html)
        if found is None:
            return row
        pdf_url = f"https://{profile.host}{found.group(1)}"
    pdf_status, pdf_final, pdf_headers, pdf = fetcher.get(pdf_url, _MAX_PDF_BYTES)
    row.update(
        pdf_url=pdf_final,
        pdf_status=pdf_status,
        pdf_headers=pdf_headers,
        pdf_base64=base64.b64encode(pdf).decode("ascii"),
    )
    return row


# -- reader -----------------------------------------------------------------------------------

_FIELDS = frozenset(
    {
        "source_doc_id",
        "oai_identifier",
        "url",
        "fetch_date",
        "http_status",
        "headers",
        "html_base64",
        "pdf_url",
        "pdf_status",
        "pdf_headers",
        "pdf_base64",
    }
)


class JournalReader(JsonlReader):
    """Turn captured articles into documents when every page and PDF gate passes."""

    name = "ttc:journal"

    def __init__(
        self,
        raw_dir: str | Path,
        paths_file: str | Path,
        profile: JournalProfile,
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
        if file_digest(robots_path, "sha256") != profile.robots_sha256:
            raise ValueError(f"{robots_file}: robots.txt changed for {profile.key}")
        self.robots = parse_robots(robots_path.read_text(encoding="utf-8"))

    def read_file(self, filepath: str) -> Iterator[Document]:  # type: ignore[override]
        with self.data_folder.open(filepath, "r", compression=self.compression) as handle:
            for line_number, line in enumerate(handle, start=1):
                try:
                    row = orjson.loads(line)
                except orjson.JSONDecodeError as error:
                    raise ValueError(f"{filepath}:{line_number}: invalid JSON") from error
                if not isinstance(row, dict) or set(row) != _FIELDS:
                    raise ValueError(f"{filepath}:{line_number}: fields must be {sorted(_FIELDS)}")
                yield self._document(row)

    def _allowed(self, url: str) -> bool:
        parts = urlsplit(url)
        if parts.scheme != "https" or parts.hostname != self.profile.host:
            return False
        path = (parts.path or "/") + ("?" + parts.query if parts.query else "")
        group = self.robots.group_for("TTC")
        if group is not None and not is_allowed(group[1], path):
            return False
        return not blocked_ai_crawlers(self.robots, path)

    def _document(self, row: Mapping[str, Any]) -> Document:
        profile = self.profile
        source_doc_id = str(row["source_doc_id"])
        try:
            date.fromisoformat(str(row["fetch_date"]))
            page = base64.b64decode(str(row["html_base64"]), validate=True)
            pdf = (
                base64.b64decode(str(row["pdf_base64"]), validate=True)
                if row["pdf_base64"]
                else b""
            )
        except (ValueError, binascii.Error) as error:
            raise ValueError(f"{source_doc_id}: malformed capture row") from error
        metadata: dict[str, Any] = {
            "source_id": profile.source_id,
            "source_doc_id": source_doc_id,
            "url": row["url"],
            "title": None,
            "snapshot": self.snapshot,
            "fetch_date": row["fetch_date"],
            "content_sha256": hashlib.sha256(pdf or page).hexdigest(),
            "rights_basis": "open_license",
            "license": profile.scope.document_license,
            "license_evidence": profile.evidence,
            "attribution": None,
            "doc_type": "research_article",
            "is_translation": None,
            "lang": None,
            "lang_score": None,
            "lid_score": None,
        }
        document = Document(
            text="", id=document_id(profile.source_id, source_doc_id), metadata=metadata
        )
        self.stat_update("articles_seen")

        def reject(reason: str, detail: str | None = None) -> Document:
            mark_rejected(document, READER_STEP, reason, detail[:300] if detail else None)
            return document

        if not self._allowed(str(row["url"])):
            return reject("source_url_mismatch")
        if row["http_status"] != 200:
            return reject("http_status", str(row["http_status"]))
        headers = [(str(k), str(v)) for k, v in row["headers"]]
        content_type = next((v for k, v in headers if k.lower() == "content-type"), "")
        html, _ = decode_html(page, content_type)
        facts = article_page(html, headers)
        metadata["title"] = facts.title
        gate = page_rejection(facts, profile.scope)
        if gate is not None:
            return reject(*gate)
        if not row["pdf_url"] or not self._allowed(str(row["pdf_url"])):
            return reject("pdf_missing")
        if row["pdf_status"] != 200:
            return reject("pdf_http_status", str(row["pdf_status"]))
        try:
            pages = read_pdf(pdf)
        except PdfRejected as error:
            return reject(error.reason, error.detail)
        whole = full_text(pages)
        conflicts = profile.pdf_conflicts(whole)
        if conflicts:
            return reject("pdf_license_conflict", ", ".join(conflicts))
        statement = ai_generation_statement(whole)
        if statement:
            return reject("ai_generated", statement)
        body, _removed = strip_apparatus(article_text(pages).text)
        body = clean_text(body)
        ratio = garbled_ratio(body)
        if ratio > GARBLED_MAX:
            return reject("garbled_text", f"{ratio:.4f}")
        if len(body) < MIN_BODY_CHARS:
            return reject("too_short", str(len(body)))
        credit = "; ".join(facts.authors)
        where = f"https://doi.org/{facts.doi}" if facts.doi else str(row["url"])
        metadata["attribution"] = f"{credit}; {profile.name}, {where}"
        document.text = body
        return document


def _robots_file(options: Mapping[str, Any]) -> str:
    value = options["robots_file"]
    if not isinstance(value, str) or not value or Path(value).name != value:
        raise ValueError("robots_file must name a file among the run inputs")
    return value


def source_spec(key: str) -> SourceSpec:
    """The registry entry of one journal."""
    profile = PROFILES[key]

    def build_reader(inputs: SourceInputs, options: Mapping[str, Any]) -> JournalReader:
        return JournalReader(
            inputs.raw_dir, inputs.paths_file, profile, _robots_file(options), inputs.snapshot
        )

    from the_turkish_commons.sources.commoncrawl import _filters

    return SourceSpec(
        name=profile.source,
        description=f"Research articles (PDF full text) from {profile.name}",
        source_id=lambda _options: profile.source_id,
        build_reader=build_reader,
        filters=_filters,
        flag_steps=frozenset({"fineweb_quality", "gopher_quality"}),
        side_inputs=lambda options: frozenset({_robots_file(options)}),
        required_options=frozenset({"robots_file"}),
        license_page=LicensePage(profile.evidence),
    )


SOURCES: Mapping[str, SourceSpec] = {
    profile.source: source_spec(key) for key, profile in PROFILES.items()
}
