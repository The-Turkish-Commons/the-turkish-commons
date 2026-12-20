"""Creative Commons license marks: what a link, a badge or a sentence on a web page names.

``license_from_url`` reads a license deed or badge address (``creativecommons.org/licenses/by-sa/
4.0/``, ``i.creativecommons.org/l/by/3.0/de/88x31.png``, ``licensebuttons.net/p/zero/1.0/...``);
``licenses_in_text`` finds license statements in text, in Turkish and English ("Creative Commons
Atıf-AynıLisanslaPaylaş 4.0 Uluslararası Lisansı", "CC BY-SA 4.0", "licensed under a Creative
Commons Attribution 4.0 International License").

A mark is only what the page says. Whether it covers the page's text, and whether the license is
one TTC accepts, is decided later: in the domain review and by the license allow-list
(``core.licenses``, ``docs/content-policy.md``).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

FAMILIES = ("by", "by-sa", "by-nc", "by-nc-sa", "by-nd", "by-nc-nd", "zero", "mark")
"""Families of marks this module names. Anything else seen (1.0-era ``nc-sa``, ``sampling``, the
retired ``publicdomain`` dedication) is reported as ``other``."""


@dataclass(frozen=True, slots=True)
class LicenseName:
    """A Creative Commons license or tool as a page names it."""

    family: str
    """``by``, ``by-sa``, ``by-nc``, ``by-nc-sa``, ``by-nd``, ``by-nc-nd``, ``zero`` (CC0),
    ``mark`` (the Public Domain Mark) or ``other``."""
    version: str | None = None
    """``4.0``, ``3.0``, ...; None when the page does not say."""
    jurisdiction: str | None = None
    """The port of a ported license (``de``, ``tr``, ...), lowercase; None for international or
    unported ones."""

    @property
    def label(self) -> str:
        """``CC-BY-SA-4.0``, ``CC-BY-3.0-DE``, ``CC0-1.0``, ``PDM-1.0``; ``CC-BY-SA`` without a
        version; ``CC-OTHER`` for families outside ``FAMILIES``."""
        if self.family == "zero":
            base = "CC0"
        elif self.family == "mark":
            base = "PDM"
        elif self.family == "other":
            base = "CC-OTHER"
        else:
            base = "CC-" + self.family.upper()
        parts = [base]
        if self.version:
            parts.append(self.version)
        if self.jurisdiction:
            parts.append(self.jurisdiction.upper())
        return "-".join(parts)

    @property
    def non_commercial(self) -> bool:
        return "nc" in self.family.split("-")

    @property
    def no_derivatives(self) -> bool:
        return "nd" in self.family.split("-")


_LICENSE_URL = re.compile(
    r"""(?:https?:)?//(?:www\.)?creativecommons\.org/
        (?P<kind>licenses|publicdomain)/
        (?P<family>[a-z][a-z+-]*)
        (?:/(?P<version>\d\.\d))?
        (?:/(?P<port>[a-z]{2}(?:-[a-z]{2})?)(?=[/?#"'\s]|$))?""",
    re.IGNORECASE | re.VERBOSE,
)
_BADGE_URL = re.compile(
    r"""(?:https?:)?//
        (?:i\.creativecommons\.org|licensebuttons\.net|(?:www\.)?creativecommons\.org/images)/
        (?P<kind>l|p)/
        (?P<family>[a-z][a-z+-]*)/
        (?P<version>\d\.\d)
        (?:/(?P<port>[a-z]{2}(?:-[a-z]{2})?)(?=/))?""",
    re.IGNORECASE | re.VERBOSE,
)


def _family(kind: str, family: str) -> str:
    family = family.lower()
    if kind.lower() in ("publicdomain", "p"):
        return family if family in ("zero", "mark") else "other"
    return family if family in FAMILIES else "other"


def _name(match: re.Match[str]) -> LicenseName:
    port = match.group("port")
    return LicenseName(
        _family(match.group("kind"), match.group("family")),
        match.group("version"),
        port.lower() if port and port.lower() not in ("deed", "legalcode") else None,
    )


def license_from_url(url: str) -> LicenseName | None:
    """The license a CC deed, legal code or badge address names, or None."""
    match = _BADGE_URL.search(url) or _LICENSE_URL.search(url)
    return _name(match) if match else None


def is_badge(url: str) -> bool:
    """True for a CC license button image address."""
    return _BADGE_URL.search(url) is not None


def license_urls_in(text: str) -> list[LicenseName]:
    """Every CC deed or badge address in ``text`` (an attribute or a script)."""
    names = [_name(match) for match in _BADGE_URL.finditer(text)]
    names += [_name(match) for match in _LICENSE_URL.finditer(text)]
    return names


# -- sentences -------------------------------------------------------------------------------

_VERSION = r"(?P<version>[1-4][.,][05])"
_SHORT = re.compile(
    r"(?<![\w-])CC[\s-](?P<parts>BY(?:[\s-]+(?:NC|ND|SA)){0,2})(?:[\s-]+"
    + _VERSION
    + r")?(?![\w-])",
)
_CC0 = re.compile(r"(?<![\w-])CC[\s-]?(?:0|ZERO|Zero)(?:[\s-]+1[.,]0)?(?![\w-])")
_CREATIVE_COMMONS = re.compile(r"creative[\s-]*commons", re.IGNORECASE)
_WINDOW = 160

_ELEMENTS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("by", re.compile(r"\bat[ıi]f|attribution|namensnennung", re.IGNORECASE)),
    (
        "nc",
        re.compile(
            r"gayr[ıi][\s-]*ticari|ticari[\s-]*olmayan|non[\s-]*commercial|nicht[\s-]*kommerziell",
            re.IGNORECASE,
        ),
    ),
    (
        "nd",
        re.compile(
            r"t[üu]retilemez|t[üu]retilmemi[şs]|t[üu]retme(?:k)?[\s-]*yok|no[\s-]*deriv|keine[\s-]*bearbeitung",
            re.IGNORECASE,
        ),
    ),
    (
        "sa",
        re.compile(
            r"ayn[ıi][\s-]*lisansla[\s-]*payla[şs]|share[\s-]*alike|weitergabe",
            re.IGNORECASE,
        ),
    ),
    ("zero", re.compile(r"\bcc0\b|\bzero\b|s[ıi]f[ıi]r\b", re.IGNORECASE)),
)
_LICENSE_WORD = re.compile(r"lisans|licen[cs]e|lizenz", re.IGNORECASE)
_SENTENCE_VERSION = re.compile(r"(?<![\d.,])" + _VERSION + r"(?![\d])")


def _family_from_parts(parts: set[str]) -> str | None:
    if "zero" in parts:
        return "zero"
    if "by" not in parts:
        return None
    family = "by"
    if "nc" in parts:
        family += "-nc"
    if "nd" in parts:
        family += "-nd"
    elif "sa" in parts:
        family += "-sa"
    return family


def licenses_in_text(text: str) -> list[LicenseName]:
    """License statements in ``text``: "Creative Commons" followed within a short span by the
    license's elements (Atıf/Attribution, GayriTicari/NonCommercial, Türetilemez/NoDerivatives,
    AynıLisanslaPaylaş/ShareAlike) and a word for license; and the short forms "CC BY-SA 4.0" and
    "CC0". One entry per statement found."""
    found: list[LicenseName] = []
    covered: list[tuple[int, int]] = []
    for match in _CREATIVE_COMMONS.finditer(text):
        window = text[match.end() : match.end() + _WINDOW]
        before = text[max(0, match.start() - 60) : match.start()]
        if not (_LICENSE_WORD.search(window) or _LICENSE_WORD.search(before)):
            continue
        parts = {name for name, pattern in _ELEMENTS if pattern.search(window)}
        family = _family_from_parts(parts)
        if family is None:
            continue
        version = _SENTENCE_VERSION.search(window)
        found.append(
            LicenseName(family, version.group("version").replace(",", ".") if version else None)
        )
        covered.append((match.start(), match.end() + _WINDOW))
    for match in _SHORT.finditer(text):
        if any(start <= match.start() < end for start, end in covered):
            continue
        parts = {part.lower() for part in re.split(r"[\s-]+", match.group("parts"))}
        family = _family_from_parts(parts)
        if family is not None:
            short_version = match.group("version")
            found.append(
                LicenseName(family, short_version.replace(",", ".") if short_version else None)
            )
    for match in _CC0.finditer(text):
        if not any(start <= match.start() < end for start, end in covered):
            found.append(LicenseName("zero", "1.0"))
    return found


_BROAD_TERMS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("lisans", re.compile(r"lisans", re.IGNORECASE)),
    ("license", re.compile(r"licen[cs]e", re.IGNORECASE)),
    ("creative_commons", _CREATIVE_COMMONS),
    ("cc_by", re.compile(r"(?<![\w-])CC[\s-]?BY(?![\w])", re.IGNORECASE)),
    ("kamu_mali", re.compile(r"kamu[\s-]*mal[ıi]", re.IGNORECASE)),
    ("public_domain", re.compile(r"public[\s-]*domain", re.IGNORECASE)),
    ("copyleft", re.compile(r"copyleft", re.IGNORECASE)),
)


def broad_license_terms(text: str) -> list[str]:
    """Which of a broad set of license words occur in ``text`` (lisans, license, creative commons,
    CC BY, kamu malı, public domain, copyleft): for estimating the marks the detectors miss
    (phase 3 plan §5.8)."""
    return [name for name, pattern in _BROAD_TERMS if pattern.search(text)]
