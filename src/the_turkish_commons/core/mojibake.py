"""Repair of text decoded with the wrong character encoding.

Two kinds are handled:

- UTF-8 decoded as a single-byte code page ("ÅŸehir" for "şehir"), via
  ftfy's encoding fixer, which changes nothing else (quotes, ligatures and
  widths are left alone).
- Turkish ISO-8859-9 / Windows-1254 text decoded as ISO-8859-1 / Windows-1252.
  The two code pages differ only in six letters, so "ş ğ ı Ş Ğ İ" show up as
  "þ ð ý Þ Ð Ý" while "ç ö ü" look right. ftfy cannot detect this because
  the result is valid text.
"""

from __future__ import annotations

import re

import ftfy

from the_turkish_commons.core.transform import Transformed

_LATIN5_AS_LATIN1 = str.maketrans("ýþðÝÞÐ", "ışğİŞĞ")
_CONFUSED = re.compile("[ýþðÝÞÐ]")

_BLOCKERS = re.compile("[ışğİŞĞæÆøØåÅáÁéÉíÍóÓúÚ]")
"""If any of these occur, the text is not Latin-5 read as Latin-1: either the
genuine Turkish letters are present, or the text uses letters Turkish does not
(as Icelandic or Faroese text with real þ/ð/ý would)."""

MIN_CONFUSED_LETTERS = 2


def fix_latin5_confusion(text: str) -> tuple[str, int]:
    """Map þ ð ý Þ Ð Ý back to ş ğ ı Ş Ğ İ when the text looks like misdecoded Turkish.

    Returns the text and the number of letters replaced. Conservative: does
    nothing unless at least ``MIN_CONFUSED_LETTERS`` confused letters occur and
    none of the blocking letters do.
    """
    confused = len(_CONFUSED.findall(text))
    if confused < MIN_CONFUSED_LETTERS or _BLOCKERS.search(text):
        return text, 0
    return text.translate(_LATIN5_AS_LATIN1), confused


def fix_mojibake(text: str) -> Transformed:
    """Repair UTF-8 mojibake, then Latin-5/Latin-1 confusion."""
    changes: dict[str, int] = {}
    fixed = ftfy.fix_encoding(text)
    if fixed != text:
        changes["utf8_mojibake"] = 1
    fixed, replaced = fix_latin5_confusion(fixed)
    if replaced:
        changes["latin5_as_latin1"] = replaced
    return Transformed(fixed, changes)
