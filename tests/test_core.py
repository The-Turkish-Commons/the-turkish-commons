import hashlib

import pytest
from packaging.licenses import canonicalize_license_expression

from the_turkish_commons.core.decision import KEEP, Decision, is_valid_label, reject
from the_turkish_commons.core.ids import document_id
from the_turkish_commons.core.licenses import (
    ALLOWED_LICENSES,
    CC_BY_2_0_FR,
    RightsBasis,
    Subset,
    license_rule,
)


class TestDecision:
    def test_keep_has_no_reason(self) -> None:
        assert KEEP.keep
        with pytest.raises(ValueError):
            Decision(keep=True, reason="x")

    def test_reject_needs_label_reason(self) -> None:
        decision = reject("too_short", "12 chars")
        assert (decision.keep, decision.reason, decision.detail) == (False, "too_short", "12 chars")
        for bad in ["", "Too_Short", "too-short", "1st", "with space"]:
            with pytest.raises(ValueError):
                reject(bad)
        with pytest.raises(ValueError):
            Decision(keep=False)

    def test_labels(self) -> None:
        assert is_valid_label("ascii_turkish")
        assert not is_valid_label("ascii-turkish")
        assert not is_valid_label("")


class TestDocumentId:
    def test_matches_documented_construction(self) -> None:
        expected = hashlib.sha256(b"wikipedia_tr\x1f12345").hexdigest()
        assert document_id("wikipedia_tr", "12345") == expected

    def test_is_stable_and_distinguishes_parts(self) -> None:
        assert document_id("a", "b") == document_id("a", "b")
        assert document_id("ab", "c") != document_id("a", "bc")
        assert document_id("src", "İstanbul") != document_id("src", "istanbul")

    @pytest.mark.parametrize(
        ("source_id", "source_doc_id"), [("", "x"), ("x", ""), ("a\x1fb", "c")]
    )
    def test_rejects_bad_parts(self, source_id: str, source_doc_id: str) -> None:
        with pytest.raises(ValueError):
            document_id(source_id, source_doc_id)


class TestLicenses:
    def test_ids_are_canonical_spdx_or_license_refs(self) -> None:
        for license_id in ALLOWED_LICENSES:
            assert canonicalize_license_expression(license_id) == license_id

    def test_cc_by_2_0_fr_is_not_an_spdx_id(self) -> None:
        # Tatoeba's license must be recorded as a LicenseRef.
        assert CC_BY_2_0_FR.startswith("LicenseRef-")
        assert license_rule("CC-BY-2.0-FR") is None

    def test_no_restricted_licenses(self) -> None:
        for license_id in ALLOWED_LICENSES:
            assert "-NC" not in license_id
            assert "-ND" not in license_id

    def test_rules(self) -> None:
        fsek = license_rule("LicenseRef-TR-FSEK-31")
        assert fsek is not None
        assert fsek.rights_basis is RightsBasis.OFFICIAL_TEXT
        assert fsek.subset is Subset.PD_OFFICIAL
        by_sa = license_rule("CC-BY-SA-4.0")
        assert by_sa is not None
        assert by_sa.subset is Subset.CC_BY_SA
        assert by_sa.requires_attribution
        cc0 = license_rule("CC0-1.0")
        assert cc0 is not None
        assert not cc0.requires_attribution
        assert license_rule("CC-BY-NC-4.0") is None

    def test_attribution_required_exactly_for_by_licenses(self) -> None:
        for license_id, rule in ALLOWED_LICENSES.items():
            assert rule.requires_attribution == ("CC-BY" in license_id)

    def test_open_licenses_have_their_legal_text(self) -> None:
        for rule in ALLOWED_LICENSES.values():
            if rule.rights_basis is RightsBasis.OPEN_LICENSE:
                assert rule.license_url is not None
                assert rule.license_url.startswith("https://creativecommons.org/")
                assert rule.license_url.endswith("/legalcode")
            else:
                assert rule.license_url is None
        tatoeba = license_rule(CC_BY_2_0_FR)
        assert tatoeba is not None
        assert tatoeba.license_url == "https://creativecommons.org/licenses/by/2.0/fr/legalcode"
        by_sa = license_rule("CC-BY-SA-4.0")
        assert by_sa is not None
        assert by_sa.license_url == "https://creativecommons.org/licenses/by-sa/4.0/legalcode"
