"""License allow-list.

This module is the single place that decides which licenses TTC accepts, which
rights basis each one implies, which published subset it belongs to and whether
it requires attribution. Anything not listed here is rejected. Adding a license
is a policy change: it needs a pull request that cites
``docs/content-policy.md``.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType


class RightsBasis(StrEnum):
    """Why TTC may redistribute a document."""

    PUBLIC_DOMAIN = "public_domain"
    OFFICIAL_TEXT = "official_text"
    OPEN_LICENSE = "open_license"


class Subset(StrEnum):
    """Published dataset configurations, split by license terms."""

    PD_OFFICIAL = "pd_official"
    CC0 = "cc0"
    CC_BY = "cc_by"
    CC_BY_SA = "cc_by_sa"


@dataclass(frozen=True, slots=True)
class LicenseRule:
    rights_basis: RightsBasis
    subset: Subset
    requires_attribution: bool


FSEK_31 = "LicenseRef-TR-FSEK-31"
"""Officially published texts named in Article 31 of the Turkish Copyright Law."""

PUBLIC_DOMAIN = "LicenseRef-Public-Domain"
"""Works whose copyright term has expired."""

CC_BY_2_0_FR = "LicenseRef-CC-BY-2.0-FR"
"""CC BY 2.0 France (used by Tatoeba). Not on the SPDX License List, hence a LicenseRef."""

ALLOWED_LICENSES: Mapping[str, LicenseRule] = MappingProxyType(
    {
        FSEK_31: LicenseRule(RightsBasis.OFFICIAL_TEXT, Subset.PD_OFFICIAL, False),
        PUBLIC_DOMAIN: LicenseRule(RightsBasis.PUBLIC_DOMAIN, Subset.PD_OFFICIAL, False),
        "CC0-1.0": LicenseRule(RightsBasis.OPEN_LICENSE, Subset.CC0, False),
        "CC-BY-3.0": LicenseRule(RightsBasis.OPEN_LICENSE, Subset.CC_BY, True),
        "CC-BY-4.0": LicenseRule(RightsBasis.OPEN_LICENSE, Subset.CC_BY, True),
        CC_BY_2_0_FR: LicenseRule(RightsBasis.OPEN_LICENSE, Subset.CC_BY, True),
        "CC-BY-SA-3.0": LicenseRule(RightsBasis.OPEN_LICENSE, Subset.CC_BY_SA, True),
        "CC-BY-SA-4.0": LicenseRule(RightsBasis.OPEN_LICENSE, Subset.CC_BY_SA, True),
    }
)
"""License ID (SPDX identifier or LicenseRef) -> rule."""


def license_rule(license_id: str) -> LicenseRule | None:
    """Return the rule for an allowed license, or None if the license is not allowed."""
    return ALLOWED_LICENSES.get(license_id)
