"""Read ``configs/commoncrawl_domains.toml`` and write its provenance record (``ttc cc-domains``).

The records and their rules are in ``core.domains``; this module only does the file I/O. The
export is a JSON file a Common Crawl run can list as a side input, so that the reviews behind a
release are published with its provenance records (``docs/provenance.md``).
"""

from __future__ import annotations

import tomllib
from collections import Counter
from pathlib import Path
from typing import Any

from the_turkish_commons.core.domains import (
    DomainReviewError,
    DomainReviews,
    parse_reviews,
    review_record,
)
from the_turkish_commons.provenance import write_json_atomic

DEFAULT_PATH = Path("configs/commoncrawl_domains.toml")
RECORD_FORMAT = "ttc-domain-reviews/1"


def load_domain_reviews(path: Path) -> DomainReviews:
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as error:
        raise DomainReviewError(f"cannot read {path}: {error}") from None
    try:
        return parse_reviews(data)
    except DomainReviewError as error:
        raise DomainReviewError(f"{path}: {error}") from None


def summary(reviews: DomainReviews) -> dict[str, Any]:
    decisions = Counter(r.decision for r in reviews.reviews)
    reasons = Counter(r.reason for r in reviews.reviews if r.decision == "reject")
    return {
        "domains": len(reviews.reviews),
        "decisions": {d: decisions.get(d, 0) for d in ("accept", "reject", "pending")},
        "reject_reasons": dict(sorted(reasons.items())),
        "accepted": sorted(r.domain for r in reviews.accepted()),
    }


def export_reviews(reviews: DomainReviews, output: Path) -> dict[str, Any]:
    """Write every review as JSON (``RECORD_FORMAT``); return the summary."""
    if output.exists():
        raise FileExistsError(f"{output} already exists")
    report = summary(reviews)
    record = {
        "format": RECORD_FORMAT,
        "summary": report,
        "domains": [review_record(r) for r in reviews.reviews],
    }
    write_json_atomic(output, record)
    return report
