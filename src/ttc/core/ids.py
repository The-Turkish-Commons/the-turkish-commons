"""Stable document identifiers."""

from __future__ import annotations

import hashlib

ID_SEPARATOR = "\x1f"
"""ASCII unit separator placed between the two parts of the ID key."""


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
