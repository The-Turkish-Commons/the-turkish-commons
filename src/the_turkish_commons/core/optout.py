"""AI opt-outs: a site's or a page's stated wish not to be used for AI training.

TTC respects them on top of the license (content policy, web pages; license policy §9-22):

- **Page:** ``noai`` in the robots meta tag or an ``X-Robots-Tag`` header, or ``tdm-reservation:
  1`` in a meta tag or an HTTP header (W3C TDM Reservation Protocol). ``noimageai`` concerns
  images; it is recorded but does not exclude text.
- **Domain:** the site's ``robots.txt``, as the crawler saw it, closes the site or the approved path
  to a crawler on ``AI_TRAINING_CRAWLERS``; or it says ``Content-Signal: ai-train=no``
  (Cloudflare's content signals) or ``Content-Usage: train-ai=n`` (IETF AI preferences).

``robots.txt`` is read as RFC 9309 says: a crawler follows the group whose user-agent line names
its product token (case-insensitive), or else the ``*`` group; within it the longest matching
rule wins, ``Allow`` over ``Disallow`` on a tie; ``*`` and ``$`` are wildcards. Both are
reported for each crawler: whether its own group or ``*`` closes the path.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

AI_TRAINING_CRAWLERS_VERSION = "2026-12-20"
AI_TRAINING_CRAWLERS = (
    "GPTBot",
    "ClaudeBot",
    "anthropic-ai",
    "CCBot",
    "Google-Extended",
    "Applebot-Extended",
    "Bytespider",
    "meta-externalagent",
    "FacebookBot",
    "cohere-ai",
    "cohere-training-data-crawler",
    "AI2Bot",
    "Ai2Bot-Dolma",
    "Diffbot",
    "omgili",
    "PanguBot",
    "Timpibot",
    "Webzio-Extended",
)
"""Product tokens of crawlers that collect training data for AI models (versioned: a change is a
new version, recorded with every result)."""

PAGE_OPT_OUTS = frozenset(
    {"meta_noai", "header_noai", "meta_tdm_reservation", "header_tdm_reservation"}
)
"""Page signals that leave a page out; ``*_noimageai`` and ``tdm_policy`` are recorded only."""


def page_opt_outs(
    robots_meta: Iterable[str],
    tdm_reservation: str | None,
    http_headers: Sequence[tuple[str, str]],
) -> list[str]:
    """Page-level AI opt-out signals: from the robots meta tag's directives, the
    ``tdm-reservation`` meta tag and the HTTP response headers."""
    signals: set[str] = set()
    for directive in robots_meta:
        if directive.strip().lower() in ("noai", "noimageai"):
            signals.add("meta_" + directive.strip().lower())
    if (tdm_reservation or "").strip() == "1":
        signals.add("meta_tdm_reservation")
    for name, value in http_headers:
        key = name.strip().lower()
        if key == "x-robots-tag":
            # "noai, noimageai" or "<agent>: noai"
            for part in value.split(","):
                directive = part.rsplit(":", 1)[-1].strip().lower()
                if directive in ("noai", "noimageai"):
                    signals.add("header_" + directive)
        elif key == "tdm-reservation" and value.strip() == "1":
            signals.add("header_tdm_reservation")
    return sorted(signals)


def is_page_opted_out(signals: Iterable[str]) -> bool:
    return any(signal in PAGE_OPT_OUTS for signal in signals)


# -- robots.txt ------------------------------------------------------------------------------


@dataclass
class _Group:
    agents: list[str] = field(default_factory=list)
    rules: list[tuple[bool, str]] = field(default_factory=list)
    """(allow, pattern)"""


@dataclass(frozen=True)
class RobotsTxt:
    groups: tuple[tuple[tuple[str, ...], tuple[tuple[bool, str], ...]], ...]
    content_signals: tuple[str, ...]
    content_usage: tuple[str, ...]

    def group_for(self, agent: str) -> tuple[str, tuple[tuple[bool, str], ...]] | None:
        """``(matched user-agent, rules)`` of the group ``agent`` follows, or None. Rules of every
        group naming the agent are merged, as RFC 9309 asks."""
        wanted = agent.lower()
        specific = [rules for agents, rules in self.groups if wanted in agents]
        if specific:
            return agent, tuple(rule for rules in specific for rule in rules)
        generic = [rules for agents, rules in self.groups if "*" in agents]
        if generic:
            return "*", tuple(rule for rules in generic for rule in rules)
        return None


def parse_robots(text: str) -> RobotsTxt:
    """Parse ``robots.txt`` into groups (lowercase user-agents, rules in order) and the
    ``Content-Signal`` and ``Content-Usage`` lines."""
    groups: list[_Group] = []
    current: _Group | None = None
    last_was_agent = False
    signals: list[str] = []
    usage: list[str] = []
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if ":" not in line:
            continue
        key, _, value = line.partition(":")
        key = key.strip().lower()
        value = value.strip()
        if key == "user-agent":
            if current is None or not last_was_agent:
                current = _Group()
                groups.append(current)
            current.agents.append(value.lower())
            last_was_agent = True
            continue
        last_was_agent = False
        if key in ("allow", "disallow") and current is not None:
            if value or key == "allow":
                current.rules.append((key == "allow", value))
        elif key == "content-signal":
            signals.append(value)
        elif key == "content-usage":
            usage.append(value)
    return RobotsTxt(
        tuple((tuple(group.agents), tuple(group.rules)) for group in groups),
        tuple(signals),
        tuple(usage),
    )


def _pattern(rule: str) -> re.Pattern[str]:
    anchored = rule.endswith("$")
    body = rule[:-1] if anchored else rule
    regex = ".*".join(re.escape(part) for part in body.split("*"))
    return re.compile(regex + ("$" if anchored else ""))


def is_allowed(rules: Sequence[tuple[bool, str]], path: str) -> bool:
    """RFC 9309: the longest matching rule wins; ``Allow`` wins a tie; no match allows."""
    best: tuple[int, bool] | None = None
    for allow, rule in rules:
        if not rule:
            continue
        if _pattern(rule).match(path):
            candidate = (len(rule), allow)
            if best is None or candidate[0] > best[0] or (candidate[0] == best[0] and allow):
                best = candidate
    return True if best is None else best[1]


@dataclass(frozen=True, slots=True)
class CrawlerBlock:
    agent: str
    via: str
    """``own`` if a group names the crawler, ``*`` if it follows the generic group."""


def blocked_ai_crawlers(robots: RobotsTxt, path: str = "/") -> list[CrawlerBlock]:
    """The crawlers on ``AI_TRAINING_CRAWLERS`` that ``robots`` keeps out of ``path``."""
    blocked = []
    for agent in AI_TRAINING_CRAWLERS:
        group = robots.group_for(agent)
        if group is None:
            continue
        matched, rules = group
        if not is_allowed(rules, path):
            blocked.append(CrawlerBlock(agent, "*" if matched == "*" else "own"))
    return blocked


def content_signal_opt_outs(robots: RobotsTxt) -> list[str]:
    """``content_signal_ai_train_no`` and ``content_usage_train_ai_n`` if the file says so."""
    found = []
    if any(
        re.search(r"\bai-train\s*=\s*no\b", value, re.IGNORECASE)
        for value in robots.content_signals
    ):
        found.append("content_signal_ai_train_no")
    if any(
        re.search(r"\btrain-ai\s*=\s*n(?:o)?\b", value, re.IGNORECASE)
        for value in robots.content_usage
    ):
        found.append("content_usage_train_ai_n")
    return found
