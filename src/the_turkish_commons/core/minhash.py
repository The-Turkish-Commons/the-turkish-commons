"""MinHash signatures and LSH bands for near-duplicate detection (phase 3 plan §8, F3-9).

FineWeb's settings: word 5-grams, 14 bands of 8 hashes (112 hashes). Two documents whose
signatures agree on all 8 hashes of at least one band are candidates; with these settings a pair
is very likely found at a Jaccard similarity of about 0.8 and rarely below 0.7.

Words are the lowercase runs of letters and digits (``\\w+``), so punctuation and spacing do
not matter. Each 5-gram is hashed to 32 bits with BLAKE2b; the 112 hashes are
``(a * h + b) mod p`` with ``p = 2**32 - 5`` (a prime, so every product fits in 64 bits) and fixed
``a`` and ``b`` drawn from a seeded generator, so a signature is the same in every run.
Documents shorter than ``MIN_WORDS`` words get no signature: 5-grams say little about a short
text, and exact deduplication covers them.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence

import numpy as np
import regex

NGRAM = 5
BANDS = 14
ROWS = 8
HASHES = BANDS * ROWS
MIN_WORDS = 50
SEED = 20261220

_PRIME = (1 << 32) - 5
_WORD = regex.compile(r"\w+")


def _parameters(count: int = HASHES, seed: int = SEED) -> tuple[np.ndarray, np.ndarray]:
    generator = np.random.default_rng(seed)
    a = generator.integers(1, _PRIME, size=count, dtype=np.uint64)
    b = generator.integers(0, _PRIME, size=count, dtype=np.uint64)
    return a, b


_A, _B = _parameters()


def words(text: str) -> list[str]:
    """The text's words, lowercase."""
    return _WORD.findall(text.lower())


def shingle_hashes(tokens: Sequence[str], n: int = NGRAM) -> np.ndarray:
    """32-bit hashes of the distinct word n-grams, as unsigned 64-bit integers."""
    grams = {" ".join(tokens[i : i + n]) for i in range(len(tokens) - n + 1)}
    digests = b"".join(hashlib.blake2b(g.encode("utf-8"), digest_size=4).digest() for g in grams)
    return np.frombuffer(digests, dtype="<u4").astype(np.uint64)


def signature(text: str) -> np.ndarray | None:
    """The 112-hash MinHash signature (unsigned 32-bit), or None for a text under
    ``MIN_WORDS`` words."""
    tokens = words(text)
    if len(tokens) < MIN_WORDS:
        return None
    hashes = shingle_hashes(tokens)
    values = (hashes[:, None] * _A[None, :] + _B[None, :]) % np.uint64(_PRIME)
    result: np.ndarray = values.min(axis=0).astype(np.uint32)
    return result


def band_keys(signature: np.ndarray) -> list[bytes]:
    """One key per band: the band's number and its 8 hashes."""
    rows = signature.astype("<u4").reshape(BANDS, ROWS)
    return [bytes([band]) + rows[band].tobytes() for band in range(BANDS)]


def similarity(first: np.ndarray, second: np.ndarray) -> float:
    """Share of equal hashes: an estimate of the two texts' Jaccard similarity."""
    return float(np.mean(first == second))


class UnionFind:
    """Clusters of item numbers; ``find`` gives each cluster one representative."""

    def __init__(self, size: int) -> None:
        self.parent = list(range(size))

    def find(self, item: int) -> int:
        root = item
        while self.parent[root] != root:
            root = self.parent[root]
        while self.parent[item] != root:
            self.parent[item], item = root, self.parent[item]
        return root

    def union(self, first: int, second: int) -> None:
        a, b = self.find(first), self.find(second)
        if a != b:
            self.parent[max(a, b)] = min(a, b)


def band_hashes(signature: np.ndarray) -> np.ndarray:
    """One 64-bit hash per band (of the band's number and its 8 hashes)."""
    digests = b"".join(hashlib.blake2b(key, digest_size=8).digest() for key in band_keys(signature))
    return np.frombuffer(digests, dtype="<u8").copy()


def cluster(
    bands: np.ndarray, sources: Sequence[str], exempt: frozenset[str] = frozenset()
) -> UnionFind:
    """Clusters of the rows of ``bands`` (one row of ``BANDS`` band hashes per document).

    Two documents are joined when they share a band hash, unless both come from the same
    source and that source is exempt from near-duplicate removal within itself (plan §8.1)."""
    count = bands.shape[0]
    found = UnionFind(count)
    if count < 2:
        return found
    for band in range(bands.shape[1]):
        column = bands[:, band]
        order = np.argsort(column, kind="stable")
        ordered = column[order]
        same = np.flatnonzero(ordered[1:] == ordered[:-1])
        for position in same.tolist():
            first, second = int(order[position]), int(order[position + 1])
            source = sources[first]
            if source in exempt and sources[second] == source:
                continue
            found.union(first, second)
    return found
