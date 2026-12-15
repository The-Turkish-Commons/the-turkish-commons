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

    Markdown table rows (lines starting with ``|``) are left out, and heading and list
    markers are removed. Models trained on running text misread them: on a sample of
    21,000 Turkish Wikipedia articles, the share that GlotLID scored below 0.5 for
    Turkish fell from 5.8% to 1.1% without them (``docs/language.md``). If nothing is
    left, the whole text is used.
    """
    lines = (_LINE_MARKUP.sub("", line) for line in text.splitlines() if not _TABLE_ROW.match(line))
    prose = " ".join(" ".join(lines).split())
    return prose or " ".join(text.split())
