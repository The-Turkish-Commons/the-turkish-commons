"""Domain review records (core.domains, domain_reviews, ttc cc-domains; phase 3 plan §6)."""

from __future__ import annotations

import datetime as dt
import json
import tomllib
from pathlib import Path
from typing import Any

import pytest

from the_turkish_commons.cli import main
from the_turkish_commons.core.domains import (
    DomainReviewError,
    crawl_date,
    parse_reviews,
)
from the_turkish_commons.domain_reviews import load_domain_reviews

REPO = Path(__file__).resolve().parents[1]
SHA = "a" * 64
WARC = "crawl-data/CC-MAIN-2026-51/segments/1/warc/CC-MAIN-1-00001.warc.gz"
ROBOTS = "crawl-data/CC-MAIN-2026-51/segments/1/robotstxt/CC-MAIN-1-00001.warc.gz"


def accepted(**changes: Any) -> dict[str, Any]:
    review: dict[str, Any] = {
        "domain": "ornek.org",
        "decision": "accept",
        "recommendation": "accept",
        "license": "CC-BY-4.0",
        "owner": "Örnek Derneği",
        "attribution": "Örnek Derneği, ornek.org, CC BY 4.0",
        "crawl": "CC-MAIN-2026-51",
        "reviewed": dt.date(2026, 12, 20),
        "approved": dt.date(2026, 12, 21),
        "license_evidence": [
            {
                "url": "https://www.ornek.org/lisans",
                "warc_filename": WARC,
                "warc_record_offset": 10,
                "warc_record_length": 200,
                "payload_sha256": SHA,
                "position": "footer",
            }
        ],
        "robots": [
            {
                "host": "www.ornek.org",
                "status": 200,
                "warc_filename": ROBOTS,
                "warc_record_offset": 0,
                "warc_record_length": 50,
                "payload_sha256": SHA,
                "ai_blocked": [],
                "content_signals": [],
            }
        ],
    }
    review.update(changes)
    return {key: value for key, value in review.items() if value is not None}


def rejected(domain: str = "haber.example.com", **changes: Any) -> dict[str, Any]:
    review: dict[str, Any] = {
        "domain": domain,
        "decision": "reject",
        "recommendation": "reject",
        "reason": "news_publisher",
        "crawl": "CC-MAIN-2026-51",
        "reviewed": dt.date(2026, 12, 20),
        "approved": dt.date(2026, 12, 21),
    }
    review.update(changes)
    return {key: value for key, value in review.items() if value is not None}


def test_repository_file_parses() -> None:
    reviews = load_domain_reviews(REPO / "configs" / "commoncrawl_domains.toml")
    for review in reviews.accepted():
        assert review.approved is not None


def test_accepted_review_allows_its_pages() -> None:
    reviews = parse_reviews({"domains": [accepted(exclude_paths=["/forum/"]), rejected()]})
    assert reviews.allows("https://www.ornek.org/yazi/1", "CC-MAIN-2026-51") is not None
    assert reviews.allows("https://ornek.org/", "CC-MAIN-2026-51") is not None
    assert reviews.allows("https://www.ornek.org/forum/2", "CC-MAIN-2026-51") is None
    assert reviews.allows("https://kotuornek.org/", "CC-MAIN-2026-51") is None
    assert reviews.allows("https://haber.example.com/a", "CC-MAIN-2026-51") is None
    assert reviews.for_url("https://a.haber.example.com/x") is reviews.get("haber.example.com")


def test_scope_hosts_and_include_paths() -> None:
    reviews = parse_reviews(
        {"domains": [accepted(hosts=["blog.ornek.org"], include_paths=["/yazilar/"])]}
    )
    assert reviews.allows("https://blog.ornek.org/yazilar/x", "CC-MAIN-2026-51")
    assert not reviews.allows("https://blog.ornek.org/urun/x", "CC-MAIN-2026-51")
    assert not reviews.allows("https://www.ornek.org/yazilar/x", "CC-MAIN-2026-51")


def test_validity_is_twelve_months_each_way() -> None:
    reviews = parse_reviews({"domains": [accepted()]})
    url = "https://ornek.org/"
    assert crawl_date("CC-MAIN-2026-51") == dt.date(2026, 12, 14)
    assert reviews.allows(url, "CC-MAIN-2027-51")  # 2027-12-13 <= 2027-12-20
    assert not reviews.allows(url, "CC-MAIN-2028-01")
    assert reviews.allows(url, "CC-MAIN-2026-01")  # 2025-12-29 >= 2025-12-20
    assert not reviews.allows(url, "CC-MAIN-2025-50")


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"approved": None}, "needs the 'approved' date"),
        ({"license": "CC-BY-NC-4.0"}, "not an allowed open license"),
        ({"license": "LicenseRef-TR-FSEK-31"}, "not an allowed open license"),
        ({"license_evidence": []}, "needs 'license_evidence'"),
        ({"owner": None}, "needs 'owner' and 'attribution'"),
        ({"robots": []}, "robots.txt result"),
        ({"reason": "mirror"}, "no rejection 'reason'"),
        ({"approved": dt.date(2026, 12, 1)}, "earlier than 'reviewed'"),
        ({"domain": "Ornek.org"}, "lowercase registered domain"),
        ({"hosts": ["baska.org"]}, "is not a lowercase host"),
        ({"include_paths": ["yazilar/"]}, "must start with '/'"),
        ({"crawl": "2026-51"}, "not a Common Crawl ID"),
        ({"reviewed": "2026-12-20"}, "must be a date"),
        ({"extra": 1}, "unknown keys extra"),
    ],
)
def test_accept_rules(changes: dict[str, Any], message: str) -> None:
    with pytest.raises(DomainReviewError, match=message):
        parse_reviews({"domains": [accepted(**changes)]})


def test_ai_opt_out_blocks_acceptance() -> None:
    robots = accepted()["robots"]
    robots[0]["ai_blocked"] = ["GPTBot"]
    with pytest.raises(DomainReviewError, match="opts out of AI training"):
        parse_reviews({"domains": [accepted(robots=robots)]})
    robots[0]["ai_blocked"] = []
    robots[0]["content_signals"] = ["content_signal_ai_train_no"]
    with pytest.raises(DomainReviewError, match="opts out of AI training"):
        parse_reviews({"domains": [accepted(robots=robots)]})


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("url", "https://baska.org/x", "is not a page of ornek.org"),
        ("warc_filename", "https://data.commoncrawl.org/x.warc.gz", "path in the archive"),
        ("warc_filename", "crawl-data/../x", "path in the archive"),
        ("warc_record_length", 0, "must be positive"),
        ("warc_record_offset", -1, "non-negative integer"),
        ("payload_sha256", "ABC", "64 lowercase hex"),
    ],
)
def test_evidence_rules(field: str, value: Any, message: str) -> None:
    evidence = accepted()["license_evidence"]
    evidence[0][field] = value
    with pytest.raises(DomainReviewError, match=message):
        parse_reviews({"domains": [accepted(license_evidence=evidence)]})


def test_reject_and_pending_rules() -> None:
    with pytest.raises(DomainReviewError, match="needs a 'reason'"):
        parse_reviews({"domains": [rejected(reason=None, recommendation="suspicious")]})
    with pytest.raises(DomainReviewError, match="unknown reason"):
        parse_reviews({"domains": [rejected(reason="spam")]})
    with pytest.raises(DomainReviewError, match="pending review has no 'approved'"):
        parse_reviews({"domains": [rejected(decision="pending")]})
    pending = rejected(decision="pending", approved=None, recommendation="suspicious", reason=None)
    reviews = parse_reviews({"domains": [pending]})
    assert reviews.allows("https://haber.example.com/", "CC-MAIN-2026-51") is None
    with pytest.raises(DomainReviewError, match="reviewed more than once"):
        parse_reviews({"domains": [rejected(), rejected()]})


def test_cli_checks_and_exports(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "domains.toml"
    path.write_text(
        '[[domains]]\ndomain = "haber.example.com"\ndecision = "reject"\n'
        'recommendation = "reject"\nreason = "news_publisher"\ncrawl = "CC-MAIN-2026-51"\n'
        "reviewed = 2026-12-20\napproved = 2026-12-21\n",
        encoding="utf-8",
    )
    assert tomllib.loads(path.read_text(encoding="utf-8"))
    assert main(["cc-domains", str(path)]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["decisions"] == {"accept": 0, "reject": 1, "pending": 0}
    output = tmp_path / "domains.json"
    assert main(["cc-domains", str(path), "--export", str(output)]) == 0
    record = json.loads(output.read_text(encoding="utf-8"))
    assert record["format"] == "ttc-domain-reviews/1"
    assert record["domains"][0]["reason"] == "news_publisher"
    assert main(["cc-domains", str(path), "--export", str(output)]) == 1
    path.write_text('[[domains]]\ndomain = "x.org"\n', encoding="utf-8")
    assert main(["cc-domains", str(path)]) == 2


def test_robots_record_without_payload_hash() -> None:
    robots = accepted()["robots"]
    del robots[0]["payload_sha256"]
    robots[0]["status"] = 404
    reviews = parse_reviews({"domains": [accepted(robots=robots)]})
    assert reviews.get("ornek.org") is not None
