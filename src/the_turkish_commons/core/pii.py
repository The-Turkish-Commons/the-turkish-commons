"""Masking of personal data: e-mail addresses, IBANs, TC identity numbers, phone numbers and
ORCID iDs.

Matches are replaced with a tag such as ``<EMAIL>``. Numbers are only masked
when they pass their check-digit algorithm (IBAN mod-97, TC identity number
checksum), and phone numbers need a country code, a trunk 0 or a fully
separated ``5XX XXX XX XX`` layout, so that ordinary numbers in the text (law
numbers, dates, amounts, tax numbers) are left alone.
"""

from __future__ import annotations

import re
from collections.abc import Callable

from the_turkish_commons.core.transform import Transformed

EMAIL_TAG = "<EMAIL>"
IBAN_TAG = "<IBAN>"
TCKN_TAG = "<TCKN>"
PHONE_TAG = "<PHONE>"
ORCID_TAG = "<ORCID>"

_EMAIL = re.compile(
    r"(?<![\w.+-])"
    r"[A-Za-z0-9][A-Za-z0-9._%+-]*"
    r"@(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,24}"
    r"(?![\w-])"
)

_IBAN = re.compile(
    r"(?<![A-Za-z0-9])[A-Z]{2}[0-9]{2}(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,3})?(?![A-Za-z0-9])"
)

_TCKN = re.compile(r"(?<!\w)[1-9][0-9]{10}(?!\w)")

_SUBSCRIBER = r"[0-9]{3}[ -]?[0-9]{2}[ -]?[0-9]{2}|[0-9]{3}[ -]?[0-9]{4}"
_PHONE = re.compile(
    rf"""
    (?<![\w+])
    (?:
        \((?:\+[ ]?90|0090)[ -]?[2-5][0-9]{{2}}\)[ -]?(?:{_SUBSCRIBER})  # (+90 312) 123 45 67
      | (?:\+[ ]?90|0090)[ -]?\(?[2-5][0-9]{{2}}\)?[ -]?(?:{_SUBSCRIBER})   # +90 532 123 45 67
      | \(0[ -]?[2-5][0-9]{{2}}\)[ -]?(?:{_SUBSCRIBER})               # (0312) 123 45 67
      | 0[ -]?\(?[2-5][0-9]{{2}}\)?[ -]?(?:{_SUBSCRIBER})             # 0532 123 45 67, 05321234567
      | \(?[2-5][0-9]{{2}}\)?[ -][0-9]{{3}}[ -][0-9]{{2}}[ -][0-9]{{2}}  # 532 123 45 67
    )
    (?!\w)
    """,
    re.VERBOSE,
)
"""Turkish landline (2XX-4XX) and mobile (5XX) numbers. Corporate (0850),
toll-free (0800) and premium (0900) numbers are not personal and not matched."""


_PHONE_MORE = re.compile(
    rf"(?<={PHONE_TAG})"
    rf"(\s*(?:/|,|-|\u2013|veya|ve)\s*)\(?(?:[2-5][0-9]{{2}}\)?[ -]?)?(?:{_SUBSCRIBER})(?!\w)"
)
"""A second number written right after a masked one, often without its area code
(``<PHONE> / 212 87 52``), and an extension (``<PHONE>-26``)."""

_PHONE_EXTENSION = re.compile(rf"(?<={PHONE_TAG})-[0-9]{{1,2}}(?![\w-])")


_ORCID = re.compile(
    r"(?:(?:https?://)?orcid\.org/)?(?<![\w-])[0-9]{4}-[0-9]{4}-[0-9]{4}-[0-9]{3}[0-9X](?![\w-])"
)


def is_valid_orcid(candidate: str) -> bool:
    """Check an ORCID iD (``0000-0002-1825-0097``, with or without its orcid.org address)
    with its ISO 7064 MOD 11-2 check character."""
    digits = candidate.rsplit("/", 1)[-1].replace("-", "")
    if len(digits) != 16 or not digits[:15].isdigit():
        return False
    total = 0
    for char in digits[:15]:
        total = (total + int(char)) * 2
    check = (12 - total % 11) % 11
    return digits[15] == ("X" if check == 10 else str(check))


def is_valid_tckn(candidate: str) -> bool:
    """Check a TC identity number: 11 digits, no leading zero, two check digits."""
    if len(candidate) != 11 or not candidate.isascii() or not candidate.isdigit():
        return False
    d = [int(char) for char in candidate]
    if d[0] == 0:
        return False
    odd = d[0] + d[2] + d[4] + d[6] + d[8]
    even = d[1] + d[3] + d[5] + d[7]
    return (odd * 7 - even) % 10 == d[9] and sum(d[:10]) % 10 == d[10]


def is_valid_iban(candidate: str) -> bool:
    """Check an IBAN (spaces allowed) with the ISO 13616 mod-97 algorithm."""
    compact = candidate.replace(" ", "")
    if not 15 <= len(compact) <= 34 or not compact.isascii() or not compact.isalnum():
        return False
    if compact.startswith("TR") and len(compact) != 26:
        return False
    rearranged = compact[4:] + compact[:4]
    return int("".join(str(int(char, 36)) for char in rearranged)) % 97 == 1


def _mask_valid(
    pattern: re.Pattern[str], is_valid: Callable[[str], bool], tag: str, text: str
) -> tuple[str, int]:
    count = 0

    def replace(match: re.Match[str]) -> str:
        nonlocal count
        if is_valid(match.group()):
            count += 1
            return tag
        return match.group()

    return pattern.sub(replace, text), count


def mask_pii(text: str) -> Transformed:
    """Replace e-mail addresses, ORCID iDs, IBANs, TC identity numbers and phone numbers with
    tags."""
    changes: dict[str, int] = {}
    text, count = _EMAIL.subn(EMAIL_TAG, text)
    if count:
        changes["email"] = count
    text, count = _mask_valid(_ORCID, is_valid_orcid, ORCID_TAG, text)
    if count:
        changes["orcid"] = count
    text, count = _mask_valid(_IBAN, is_valid_iban, IBAN_TAG, text)
    if count:
        changes["iban"] = count
    text, count = _mask_valid(_TCKN, is_valid_tckn, TCKN_TAG, text)
    if count:
        changes["tckn"] = count
    text, count = _PHONE.subn(PHONE_TAG, text)
    if count:
        text = _PHONE_EXTENSION.sub("", text)
        while True:  # a third number follows the second once that one is masked
            text, more = _PHONE_MORE.subn(rf"\1{PHONE_TAG}", text)
            if not more:
                break
            count += more
        changes["phone"] = count
    return Transformed(text, changes)
