"""Rules of the release step: the title heading, exact and near-duplicate removal
(``docs/release.md``)."""

from __future__ import annotations

import hashlib
import re

from the_turkish_commons.core.licenses import RightsBasis

RIGHTS_PRIORITY: dict[str, int] = {
    RightsBasis.OFFICIAL_TEXT: 0,
    RightsBasis.PUBLIC_DOMAIN: 1,
    RightsBasis.OPEN_LICENSE: 2,
}
"""Which copy of a duplicated text is kept: the strongest rights basis first."""


def titled_text(title: str | None, text: str) -> str:
    """The text with ``# <title>`` and a blank line before it.

    A text whose first line or lines are the title (legislation opens with its title,
    sometimes over several lines) gets no heading, so that the title is not repeated.
    The title's whitespace is normalized.
    """
    if title is None:
        return text
    words = title.split()
    if not words:
        return text
    opening = r"\A\s*" + r"\s+".join(map(re.escape, words)) + r"[ \t]*(?:\r?\n|\Z)"
    if re.match(opening, text):
        return text
    return f"# {' '.join(words)}\n\n{text}"


def text_key(text: str) -> bytes:
    """A 16-byte digest of the text: equal texts, and in practice only they, share it."""
    return hashlib.blake2b(text.encode("utf-8"), digest_size=16).digest()


def keep_order(rights_basis: str, doc_id: str) -> tuple[int, str]:
    """Sort key of the copies of a text: the smallest is kept (decision F2-4).

    The strongest rights basis (official text, then public domain, then open
    license) comes first, then the smallest document ID.
    """
    return RIGHTS_PRIORITY.get(rights_basis, len(RIGHTS_PRIORITY)), doc_id


WEB_SOURCES = frozenset({"commoncrawl"})
"""Sources of web pages: their copies give way to other sources' (plan §8.1), and only they are
checked against the negative index (plan §8.3)."""


def near_duplicate_order(rights_basis: str, source_id: str, doc_id: str) -> tuple[int, int, str]:
    """Sort key of the members of a near-duplicate cluster: the smallest is kept (plan §8.1).

    The strongest rights basis first, then documents from outside the web (a dump or a
    repository is a stronger origin), then the smallest document ID."""
    return (
        RIGHTS_PRIORITY.get(rights_basis, len(RIGHTS_PRIORITY)),
        int(source_id in WEB_SOURCES),
        doc_id,
    )
