"""Foreign-script measurement. Nothing is deleted or masked here; documents are only marked.

Policy (decision of 2026-12-14): text in other writing systems is kept and
marked. Short foreign spans inside a sentence are left alone. A paragraph whose
letters are mostly in non-Latin scripts is flagged; the threshold is provisional
(30 % of the paragraph's letters to start with) and will be tuned on a sample.
Every document records the share of its letters that are not in the Latin script
(``non_latin_ratio``).

Letters are Unicode letters with a specific script. Characters of the Common
and Inherited scripts (e.g. the IPA length mark U+02D0) are not counted, so
transcriptions and symbols do not make Turkish text look foreign. Turkish letters
(``ç ğ ı İ ö ş ü``) are Latin script.
"""

from __future__ import annotations

from dataclasses import dataclass

import regex

NON_LATIN_PARAGRAPH = "non_latin_paragraph"
"""Quality flag for a document with at least one mostly non-Latin paragraph."""

# Runs of letters rather than single letters: far fewer matches, same counts.
_LETTERS = regex.compile(r"[\p{L}--\p{Script=Common}--\p{Script=Inherited}]+", flags=regex.V1)
_NON_LATIN_LETTERS = regex.compile(
    r"[\p{L}--\p{Script=Latin}--\p{Script=Common}--\p{Script=Inherited}]+", flags=regex.V1
)


@dataclass(frozen=True, slots=True)
class ScriptRule:
    """When a paragraph counts as mostly non-Latin. Provisional thresholds."""

    paragraph_threshold: float = 0.30
    """Flag a paragraph whose non-Latin share of letters is above this."""
    min_paragraph_letters: int = 20
    """Ignore paragraphs with fewer letters (headings, list labels, captions)."""

    def __post_init__(self) -> None:
        if not 0.0 <= self.paragraph_threshold < 1.0:
            raise ValueError(
                f"paragraph_threshold must be in [0, 1), got {self.paragraph_threshold}"
            )
        if self.min_paragraph_letters < 1:
            raise ValueError("min_paragraph_letters must be at least 1")


@dataclass(frozen=True, slots=True)
class ScriptStats:
    letters: int
    non_latin_letters: int
    paragraphs: int
    """Paragraphs with at least one letter."""
    flagged_paragraphs: int

    @property
    def non_latin_ratio(self) -> float:
        return self.non_latin_letters / self.letters if self.letters else 0.0


def count_letters(text: str) -> tuple[int, int]:
    """Return ``(letters, non-Latin letters)`` of ``text``."""
    letters = sum(map(len, _LETTERS.findall(text)))
    return letters, sum(map(len, _NON_LATIN_LETTERS.findall(text)))


def script_stats(text: str, rule: ScriptRule = ScriptRule()) -> ScriptStats:
    """Measure ``text``; paragraphs are separated by blank lines (as after ``normalize``)."""
    letters = non_latin = paragraphs = flagged = 0
    for paragraph in text.split("\n\n"):
        count, foreign = count_letters(paragraph)
        if count == 0:
            continue
        paragraphs += 1
        letters += count
        non_latin += foreign
        if count >= rule.min_paragraph_letters and foreign / count > rule.paragraph_threshold:
            flagged += 1
    return ScriptStats(letters, non_latin, paragraphs, flagged)
