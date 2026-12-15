"""Language identification interface and the text the models read.

The model is GlotLID (``the_turkish_commons.lid``, ``docs/language.md``). It labels
languages as ISO 639-3 code plus ISO 15924 script, e.g. ``tur_Latn``, and so does
the ``lang`` field of the TTC schema.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Protocol

TURKISH = "tur_Latn"

_LANG_CODE = re.compile(r"[a-z]{3}_[A-Z][a-z]{3}")
_TABLE_ROW = re.compile(r"^\s*\|")
_LINE_MARKUP = re.compile(r"^\s*(?:#{1,6}\s+|\d+\.\s+|[-*+]\s+)+")
_LIST_OR_HEADING = re.compile(r"^\s*(?:#{1,6}\s+|\d+\.\s+|[-*+]\s+)")
_MATH = re.compile(r"\$[^$\n]+\$")
_CODE_BLOCK = re.compile(r"^```[^\n]*\n.*?^```[ \t]*$", re.MULTILINE | re.DOTALL)
MIN_PROSE = 100
"""Paragraphs of at least this many characters are read without the list items."""


def is_valid_lang_code(code: str) -> bool:
    """True for ``<ISO 639-3>_<ISO 15924>`` labels such as ``tur_Latn``."""
    return _LANG_CODE.fullmatch(code) is not None


@dataclass(frozen=True, slots=True)
class LanguagePrediction:
    lang: str
    """The most likely language."""
    score: float
    """Its probability."""
    turkish_score: float | None = None
    """The probability of ``tur_Latn``, whatever the most likely language is.

    Defaults to ``score`` when ``tur_Latn`` is the most likely language; None if unknown.
    """

    def __post_init__(self) -> None:
        if not is_valid_lang_code(self.lang):
            raise ValueError(f"language must look like 'tur_Latn', got {self.lang!r}")
        if not 0.0 <= self.score <= 1.0:
            raise ValueError(f"score must be in [0, 1], got {self.score}")
        if self.turkish_score is not None and not 0.0 <= self.turkish_score <= 1.0:
            raise ValueError(f"turkish_score must be in [0, 1], got {self.turkish_score}")
        if self.turkish_score is None and self.lang == TURKISH:
            object.__setattr__(self, "turkish_score", self.score)


class LanguageIdentifier(Protocol):
    """Predicts the most likely language of a text."""

    def predict(self, text: str) -> LanguagePrediction: ...


def lid_text(text: str) -> str:
    """The text a language identification model reads: the prose, on one line.

    Markdown table rows (lines starting with ``|``), fenced code blocks and ``$...$``
    formulas are left out.
    When the paragraphs (lines that are not headings or list items) come to at least
    ``MIN_PROSE`` characters, headings and list items are left out too; otherwise they
    are kept without their markers. Models trained on running text misread tables and
    lists of names, titles and taxa: on a sample of 21,000 Turkish Wikipedia articles,
    the share that GlotLID scored below 0.5 for Turkish fell from 5.8% to 1.1% without
    tables, and of the 6,881 articles still flagged in v0.1-dev, 59% were no longer
    flagged without the lists (``docs/language.md``). If nothing is left, the whole
    text is used.
    """
    lines = [
        _MATH.sub(" ", line)
        for line in _CODE_BLOCK.sub("", text).splitlines()
        if not _TABLE_ROW.match(line)
    ]
    kept = (line for line in lines if not _LIST_OR_HEADING.match(line))
    paragraphs = " ".join(" ".join(kept).split())
    if len(paragraphs) >= MIN_PROSE:
        return paragraphs
    prose = " ".join(" ".join(_LINE_MARKUP.sub("", line) for line in lines).split())
    return prose or " ".join(text.split())
