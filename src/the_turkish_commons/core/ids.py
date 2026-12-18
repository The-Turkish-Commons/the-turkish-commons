"""Stable document identifiers and content digests."""

from __future__ import annotations

import hashlib

ID_SEPARATOR = "\x1f"
"""ASCII unit separator placed between the two parts of the ID key."""

_HEX = frozenset("0123456789abcdef")


def document_id(source_id: str, source_doc_id: str) -> str:
    """Return the stable ID of a document.

    The ID is the hex SHA-256 digest of ``source_id``, U+001F and
    ``source_doc_id``, encoded as UTF-8. The same source document gets the same
    ID in every run, so IDs can be used for deduplication across versions,
    takedown block lists and diffs between releases.

    No normalization is applied: readers must pass the source's canonical
    document ID (page ID, sentence ID, legislation number).
    """
    for name, value in (("source_id", source_id), ("source_doc_id", source_doc_id)):
        if not value:
            raise ValueError(f"{name} must be a non-empty string")
        if ID_SEPARATOR in value:
            raise ValueError(f"{name} must not contain U+001F")
    key = f"{source_id}{ID_SEPARATOR}{source_doc_id}"
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def content_sha256(content: str | bytes) -> str:
    """Hex SHA-256 of source content as it was taken, before any transformation.

    Text is encoded as UTF-8. Readers record it as ``content_sha256``, so that a later
    copy of the same address can be told apart from the content a license was given
    for (``docs/schema.md``).
    """
    data = content.encode("utf-8") if isinstance(content, str) else content
    return hashlib.sha256(data).hexdigest()


def is_sha256(value: object) -> bool:
    """True for a lowercase hex SHA-256 digest."""
    return isinstance(value, str) and len(value) == 64 and set(value) <= _HEX
