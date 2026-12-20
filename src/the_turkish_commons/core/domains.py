"""Domain review records for Common Crawl pages (phase 3 plan §5.6, §6).

TTC takes a web page only from a registered domain that was reviewed and approved
(``docs/content-policy.md``, web pages). Each review is a record in
``configs/commoncrawl_domains.toml``: what was decided, why, and the crawl evidence it rests
on. This module parses and checks those records and answers, for a page, which record covers
it. It does no I/O; ``the_turkish_commons.domain_reviews`` reads the file.

Rules the checks enforce:

- a domain appears once; a record's hosts belong to its domain; path rules start with ``/``;
- ``decision = "accept"`` needs the user's approval date, an allowed open license
  (``core.licenses``), at least one license statement located in the crawl (WARC file, offset,
  length, payload SHA-256), the site's owner and attribution line, and a robots.txt result
  from the crawl with no AI opt-out (plan §7.6);
- ``decision = "reject"`` needs one of ``REJECTION_CODES``;
- ``decision = "pending"`` records Claude's file before the user decides. A record whose
  ``recommendation`` is ``"suspicious"`` is accepted only by an explicit user decision, like
  any other.

An approval covers crawls from at most 12 months before to 12 months after the review date
(plan §6). Records hold no page text and no personal data beyond the owner and attribution
line the site itself gives.
"""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

from the_turkish_commons.core.licenses import RightsBasis, license_rule

REJECTION_CODES = frozenset(
    {
        "news_publisher",
        "ugc_platform",
        "mirror",
        "covered_elsewhere",
        "license_scope",
        "license_not_allowed",
        "machine_generated",
        "ai_opt_out",
        "personal_data",
        "owner_request",
    }
)
"""Reasons a domain is left out (phase 3 plan §6). ``owner_request``: the site owner asked for
the site to be left out (``docs/takedown.md``)."""

DECISIONS = ("accept", "reject", "pending")
RECOMMENDATIONS = ("accept", "reject", "suspicious")
VALIDITY_MONTHS = 12

_DOMAIN = re.compile(r"^(?=.{1,253}$)([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9-]{2,63}$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_CRAWL = re.compile(r"^CC-MAIN-(\d{4})-(\d{2})$")
_WARC_PATH = re.compile(r"^crawl-data/[A-Za-z0-9_./-]+$")


class DomainReviewError(ValueError):
    """A record is malformed or breaks a rule; the message names the record and the field."""


@dataclass(frozen=True, slots=True)
class WarcEvidence:
    """A page in the crawl that a review rests on."""

    url: str
    warc_filename: str
    warc_record_offset: int
    warc_record_length: int
    payload_sha256: str
    position: str | None = None
    """Where on the page the statement is (``core.webpage.REGIONS``); license statements only."""


@dataclass(frozen=True, slots=True)
class RobotsResult:
    """The robots.txt the crawl fetched for a host, and what it says to AI crawlers."""

    host: str
    status: int | None
    warc_filename: str | None = None
    warc_record_offset: int | None = None
    warc_record_length: int | None = None
    payload_sha256: str | None = None
    ai_blocked: tuple[str, ...] = ()
    content_signals: tuple[str, ...] = ()

    @property
    def opts_out(self) -> bool:
        return bool(self.ai_blocked or self.content_signals)


@dataclass(frozen=True, slots=True)
class DomainReview:
    domain: str
    """Registered domain, lowercase (Common Crawl's ``url_host_registered_domain``)."""
    decision: str
    recommendation: str
    crawl: str
    """The crawl whose evidence the review read, e.g. ``CC-MAIN-2026-51``."""
    reviewed: dt.date
    """Date of Claude's file."""
    approved: dt.date | None = None
    """Date of the user's decision; required for ``accept`` and ``reject``."""
    reason: str | None = None
    license: str | None = None
    hosts: tuple[str, ...] = ()
    """Hosts covered; empty means every host of the domain."""
    include_paths: tuple[str, ...] = ()
    """Path prefixes covered; empty means every path."""
    exclude_paths: tuple[str, ...] = ()
    owner: str | None = None
    attribution: str | None = None
    license_evidence: tuple[WarcEvidence, ...] = ()
    owner_evidence: tuple[WarcEvidence, ...] = ()
    robots: tuple[RobotsResult, ...] = ()
    note: str | None = None

    def covers(self, url: str) -> bool:
        """Whether the record's scope (hosts and path rules) includes ``url``."""
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
        if not _in_domain(host, self.domain):
            return False
        if self.hosts and host not in self.hosts:
            return False
        path = parts.path or "/"
        if self.include_paths and not any(path.startswith(p) for p in self.include_paths):
            return False
        return not any(path.startswith(p) for p in self.exclude_paths)

    def valid_for(self, crawl: str) -> bool:
        """Whether an approval of this review applies to pages of ``crawl`` (plan §6)."""
        when = crawl_date(crawl)
        return (
            _add_months(self.reviewed, -VALIDITY_MONTHS)
            <= when
            <= _add_months(self.reviewed, VALIDITY_MONTHS)
        )


@dataclass(frozen=True)
class DomainReviews:
    reviews: tuple[DomainReview, ...]
    _by_domain: Mapping[str, DomainReview] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "_by_domain", {r.domain: r for r in self.reviews})

    def get(self, domain: str) -> DomainReview | None:
        return self._by_domain.get(domain.lower())

    def accepted(self) -> list[DomainReview]:
        return [r for r in self.reviews if r.decision == "accept"]

    def for_url(self, url: str) -> DomainReview | None:
        """The record whose domain the URL's host belongs to (the longest match), or None."""
        host = (urlsplit(url).hostname or "").lower()
        labels = host.split(".")
        for start in range(len(labels) - 1):
            review = self._by_domain.get(".".join(labels[start:]))
            if review is not None:
                return review
        return None

    def allows(self, url: str, crawl: str) -> DomainReview | None:
        """The accepted record that lets TTC take ``url`` from ``crawl``, or None."""
        review = self.for_url(url)
        if review is None or review.decision != "accept":
            return None
        if not review.covers(url) or not review.valid_for(crawl):
            return None
        return review


def crawl_date(crawl: str) -> dt.date:
    """Monday of the ISO week a crawl ID names (``CC-MAIN-2026-51`` -> 2026-12-14)."""
    match = _CRAWL.match(crawl)
    if match is None:
        raise DomainReviewError(f"not a Common Crawl ID: {crawl!r}")
    year, week = int(match.group(1)), int(match.group(2))
    try:
        return dt.date.fromisocalendar(year, week, 1)
    except ValueError:
        raise DomainReviewError(f"not a Common Crawl ID: {crawl!r}") from None


def parse_reviews(data: Mapping[str, Any]) -> DomainReviews:
    """Parse and check the content of ``configs/commoncrawl_domains.toml``."""
    unknown = set(data) - {"domains"}
    if unknown:
        raise DomainReviewError(f"unknown top-level keys: {', '.join(sorted(unknown))}")
    items = data.get("domains", [])
    if not isinstance(items, list):
        raise DomainReviewError("'domains' must be an array of tables ([[domains]])")
    reviews = [_review(item, number) for number, item in enumerate(items, start=1)]
    seen: set[str] = set()
    for review in reviews:
        if review.domain in seen:
            raise DomainReviewError(f"{review.domain}: reviewed more than once")
        seen.add(review.domain)
    return DomainReviews(tuple(reviews))


def review_record(review: DomainReview) -> dict[str, Any]:
    """A JSON-ready record of one review, for provenance files."""
    return {
        "domain": review.domain,
        "decision": review.decision,
        "recommendation": review.recommendation,
        "reason": review.reason,
        "license": review.license,
        "hosts": list(review.hosts),
        "include_paths": list(review.include_paths),
        "exclude_paths": list(review.exclude_paths),
        "owner": review.owner,
        "attribution": review.attribution,
        "crawl": review.crawl,
        "reviewed": review.reviewed.isoformat(),
        "approved": review.approved.isoformat() if review.approved else None,
        "license_evidence": [_evidence_record(e) for e in review.license_evidence],
        "owner_evidence": [_evidence_record(e) for e in review.owner_evidence],
        "robots": [
            {
                "host": r.host,
                "status": r.status,
                "warc_filename": r.warc_filename,
                "warc_record_offset": r.warc_record_offset,
                "warc_record_length": r.warc_record_length,
                "payload_sha256": r.payload_sha256,
                "ai_blocked": list(r.ai_blocked),
                "content_signals": list(r.content_signals),
            }
            for r in review.robots
        ],
        "note": review.note,
    }


# -- parsing -------------------------------------------------------------------------------

_REVIEW_KEYS = frozenset(
    {
        "domain",
        "decision",
        "recommendation",
        "reason",
        "license",
        "hosts",
        "include_paths",
        "exclude_paths",
        "owner",
        "attribution",
        "crawl",
        "reviewed",
        "approved",
        "license_evidence",
        "owner_evidence",
        "robots",
        "note",
    }
)
_EVIDENCE_KEYS = frozenset(
    {
        "url",
        "warc_filename",
        "warc_record_offset",
        "warc_record_length",
        "payload_sha256",
        "position",
    }
)
_ROBOTS_KEYS = frozenset(
    {
        "host",
        "status",
        "warc_filename",
        "warc_record_offset",
        "warc_record_length",
        "payload_sha256",
        "ai_blocked",
        "content_signals",
    }
)


def _review(item: Any, number: int) -> DomainReview:
    if not isinstance(item, Mapping):
        raise DomainReviewError(f"domains[{number}] is not a table")
    name = item.get("domain")
    where = f"domains[{number}] ({name})" if isinstance(name, str) else f"domains[{number}]"
    unknown = set(item) - _REVIEW_KEYS
    if unknown:
        raise DomainReviewError(f"{where}: unknown keys {', '.join(sorted(unknown))}")
    domain = _text(item, "domain", where, required=True)
    assert domain is not None
    if domain != domain.lower() or not _DOMAIN.match(domain):
        raise DomainReviewError(f"{where}: 'domain' must be a lowercase registered domain")
    decision = _choice(item, "decision", DECISIONS, where)
    recommendation = _choice(item, "recommendation", RECOMMENDATIONS, where)
    crawl = _text(item, "crawl", where, required=True)
    assert crawl is not None
    try:
        crawl_date(crawl)
    except DomainReviewError as error:
        raise DomainReviewError(f"{where}: {error}") from None
    reviewed = _date(item, "reviewed", where, required=True)
    assert reviewed is not None
    approved = _date(item, "approved", where)
    hosts = _strings(item, "hosts", where)
    for host in hosts:
        if host != host.lower() or not _in_domain(host, domain):
            raise DomainReviewError(f"{where}: host {host!r} is not a lowercase host of {domain}")
    include = _strings(item, "include_paths", where)
    exclude = _strings(item, "exclude_paths", where)
    for path in (*include, *exclude):
        if not path.startswith("/"):
            raise DomainReviewError(f"{where}: path rule {path!r} must start with '/'")
    review = DomainReview(
        domain=domain,
        decision=decision,
        recommendation=recommendation,
        crawl=crawl,
        reviewed=reviewed,
        approved=approved,
        reason=_text(item, "reason", where),
        license=_text(item, "license", where),
        hosts=hosts,
        include_paths=include,
        exclude_paths=exclude,
        owner=_text(item, "owner", where),
        attribution=_text(item, "attribution", where),
        license_evidence=_evidence_list(item, "license_evidence", domain, where),
        owner_evidence=_evidence_list(item, "owner_evidence", domain, where),
        robots=_robots_list(item, domain, where),
        note=_text(item, "note", where),
    )
    _check_decision(review, where)
    return review


def _check_decision(review: DomainReview, where: str) -> None:
    if review.reason is not None and review.reason not in REJECTION_CODES:
        raise DomainReviewError(f"{where}: unknown reason {review.reason!r}")
    if review.recommendation == "reject" and review.reason is None:
        raise DomainReviewError(f"{where}: a 'reject' recommendation needs a 'reason'")
    if review.approved is not None and review.approved < review.reviewed:
        raise DomainReviewError(f"{where}: 'approved' is earlier than 'reviewed'")
    if review.decision == "pending":
        if review.approved is not None:
            raise DomainReviewError(f"{where}: a pending review has no 'approved' date")
        return
    if review.approved is None:
        raise DomainReviewError(f"{where}: decision {review.decision!r} needs the 'approved' date")
    if review.decision == "reject":
        if review.reason is None:
            raise DomainReviewError(f"{where}: decision 'reject' needs a 'reason'")
        return
    # accept
    if review.reason is not None:
        raise DomainReviewError(f"{where}: an accepted domain has no rejection 'reason'")
    rule = license_rule(review.license) if review.license else None
    if rule is None or rule.rights_basis is not RightsBasis.OPEN_LICENSE:
        raise DomainReviewError(
            f"{where}: license {review.license!r} is not an allowed open license (core.licenses)"
        )
    if not review.license_evidence:
        raise DomainReviewError(f"{where}: an accepted domain needs 'license_evidence'")
    if not review.owner or not review.attribution:
        raise DomainReviewError(f"{where}: an accepted domain needs 'owner' and 'attribution'")
    if not review.robots:
        raise DomainReviewError(f"{where}: an accepted domain needs the crawl's robots.txt result")
    blocked = sorted(r.host for r in review.robots if r.opts_out)
    if blocked:
        raise DomainReviewError(
            f"{where}: robots.txt opts out of AI training on {', '.join(blocked)} (plan §7.6)"
        )


def _evidence_list(
    item: Mapping[str, Any], key: str, domain: str, where: str
) -> tuple[WarcEvidence, ...]:
    values = item.get(key, [])
    if not isinstance(values, list):
        raise DomainReviewError(f"{where}: '{key}' must be an array of tables")
    out = []
    for index, value in enumerate(values, start=1):
        at = f"{where}.{key}[{index}]"
        if not isinstance(value, Mapping):
            raise DomainReviewError(f"{at}: not a table")
        unknown = set(value) - _EVIDENCE_KEYS
        if unknown:
            raise DomainReviewError(f"{at}: unknown keys {', '.join(sorted(unknown))}")
        url = _text(value, "url", at, required=True)
        assert url is not None
        host = (urlsplit(url).hostname or "").lower()
        if urlsplit(url).scheme not in ("http", "https") or not _in_domain(host, domain):
            raise DomainReviewError(f"{at}: url {url!r} is not a page of {domain}")
        filename, offset, length = _location(value, at, required=True)
        assert filename is not None and offset is not None and length is not None
        out.append(
            WarcEvidence(
                url=url,
                warc_filename=filename,
                warc_record_offset=offset,
                warc_record_length=length,
                payload_sha256=_sha256(value, at, required=True) or "",
                position=_text(value, "position", at),
            )
        )
    return tuple(out)


def _robots_list(item: Mapping[str, Any], domain: str, where: str) -> tuple[RobotsResult, ...]:
    values = item.get("robots", [])
    if not isinstance(values, list):
        raise DomainReviewError(f"{where}: 'robots' must be an array of tables")
    out = []
    for index, value in enumerate(values, start=1):
        at = f"{where}.robots[{index}]"
        if not isinstance(value, Mapping):
            raise DomainReviewError(f"{at}: not a table")
        unknown = set(value) - _ROBOTS_KEYS
        if unknown:
            raise DomainReviewError(f"{at}: unknown keys {', '.join(sorted(unknown))}")
        host = _text(value, "host", at, required=True)
        assert host is not None
        if not _in_domain(host, domain):
            raise DomainReviewError(f"{at}: host {host!r} is not a host of {domain}")
        status = value.get("status")
        if status is not None and (isinstance(status, bool) or not isinstance(status, int)):
            raise DomainReviewError(f"{at}: 'status' must be an integer")
        filename, offset, length = _location(value, at, required=False)
        out.append(
            RobotsResult(
                host=host,
                status=status,
                warc_filename=filename,
                warc_record_offset=offset,
                warc_record_length=length,
                payload_sha256=_sha256(value, at, required=False),
                ai_blocked=_strings(value, "ai_blocked", at),
                content_signals=_strings(value, "content_signals", at),
            )
        )
    return tuple(out)


def _location(
    value: Mapping[str, Any], at: str, *, required: bool
) -> tuple[str | None, int | None, int | None]:
    filename = _text(value, "warc_filename", at, required=required)
    offset, length = value.get("warc_record_offset"), value.get("warc_record_length")
    if filename is None:
        if offset is not None or length is not None:
            raise DomainReviewError(f"{at}: a WARC offset or length without 'warc_filename'")
        return None, None, None
    if not _WARC_PATH.match(filename) or ".." in filename:
        raise DomainReviewError(f"{at}: 'warc_filename' must be a path in the archive")
    for key, number in (("warc_record_offset", offset), ("warc_record_length", length)):
        if isinstance(number, bool) or not isinstance(number, int) or number < 0:
            raise DomainReviewError(f"{at}: '{key}' must be a non-negative integer")
    assert isinstance(offset, int) and isinstance(length, int)
    if length == 0:
        raise DomainReviewError(f"{at}: 'warc_record_length' must be positive")
    return filename, offset, length


def _sha256(value: Mapping[str, Any], at: str, *, required: bool) -> str | None:
    digest = _text(value, "payload_sha256", at, required=required)
    if digest is not None and not _SHA256.match(digest):
        raise DomainReviewError(f"{at}: 'payload_sha256' must be 64 lowercase hex digits")
    return digest


def _text(value: Mapping[str, Any], key: str, at: str, *, required: bool = False) -> str | None:
    text = value.get(key)
    if text is None:
        if required:
            raise DomainReviewError(f"{at}: '{key}' is required")
        return None
    if not isinstance(text, str) or not text.strip():
        raise DomainReviewError(f"{at}: '{key}' must be a non-empty string")
    return text


def _choice(value: Mapping[str, Any], key: str, choices: Sequence[str], at: str) -> str:
    text = _text(value, key, at, required=True)
    if text not in choices:
        raise DomainReviewError(f"{at}: '{key}' must be one of {', '.join(choices)}")
    assert text is not None
    return text


def _strings(value: Mapping[str, Any], key: str, at: str) -> tuple[str, ...]:
    items = value.get(key, [])
    if not isinstance(items, list) or not all(isinstance(s, str) and s for s in items):
        raise DomainReviewError(f"{at}: '{key}' must be a list of non-empty strings")
    return tuple(dict.fromkeys(items))


def _date(value: Mapping[str, Any], key: str, at: str, *, required: bool = False) -> dt.date | None:
    raw = value.get(key)
    if raw is None:
        if required:
            raise DomainReviewError(f"{at}: '{key}' is required")
        return None
    if isinstance(raw, dt.datetime) or not isinstance(raw, dt.date):
        raise DomainReviewError(f"{at}: '{key}' must be a date (YYYY-MM-DD, unquoted)")
    return raw


def _in_domain(host: str, domain: str) -> bool:
    return host == domain or host.endswith("." + domain)


def _add_months(day: dt.date, months: int) -> dt.date:
    month0 = day.month - 1 + months
    year, month = day.year + month0 // 12, month0 % 12 + 1
    for last in (31, 30, 29, 28):
        try:
            return dt.date(year, month, min(day.day, last))
        except ValueError:
            continue
    raise AssertionError("unreachable")


def _evidence_record(evidence: WarcEvidence) -> dict[str, Any]:
    return {
        "url": evidence.url,
        "warc_filename": evidence.warc_filename,
        "warc_record_offset": evidence.warc_record_offset,
        "warc_record_length": evidence.warc_record_length,
        "payload_sha256": evidence.payload_sha256,
        "position": evidence.position,
    }


def accepted_domains(reviews: Iterable[DomainReview]) -> list[str]:
    """Domains with decision ``accept``, sorted."""
    return sorted(r.domain for r in reviews if r.decision == "accept")
