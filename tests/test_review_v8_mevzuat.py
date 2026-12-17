"""Mevzuat fixes from the eighth review of v0.1-dev3.

The findings are in ``docs/review-v0.1-findings.md``.
"""

from __future__ import annotations

import pytest

from the_turkish_commons.core.mevzuat import html_to_text, tidy_text


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("| 1301 - 1600 cm³ e kadar | 524,00 |", "| 1301 - 1600 cm³e kadar | 524,00 |"),
        ("100 m² den büyük işyerleri", "100 m²den büyük işyerleri"),
        ("5 km² lik alan", "5 km²lik alan"),
        ("tek m² yi geçmeyen", "tek m²yi geçmeyen"),
        ("50 mg/m³ ten fazla ise,", "50 mg/m³ten fazla ise,"),
        ("toplam 6m² si,", "toplam 6m²si,"),
        # Words keep their space: "ve", "veya", "de" (also), "olan", "dahil".
        ("10 m² ve 20 m² veya daha fazla", "10 m² ve 20 m² veya daha fazla"),
        ("100 m² de olsa", "100 m² de olsa"),
        ("40 m³ olan depo, 5 m² dahil", "40 m³ olan depo, 5 m² dahil"),
        ("50 m² den", "50 m²den"),
        # A footnote mark is not a unit.
        ("Madde 3[2] e göre", "Madde 3[2] e göre"),
        ("Kapsam² e", "Kapsam² e"),
    ],
)
def test_unit_case_suffix_is_glued(text: str, expected: str) -> None:
    assert tidy_text(text) == expected


def test_unit_superscript_with_a_space_inside() -> None:
    # The page writes "cm<sup>3 </sup>e kadar"; the space is kept by the parser
    # ("cm<sup>3 </sup>ve") and dropped before a case suffix by tidy_text.
    text = html_to_text("<p>1301 - 1600 cm<sup>3 </sup>e kadar</p>")
    assert text == "1301 - 1600 cm³ e kadar"
    assert tidy_text(text) == "1301 - 1600 cm³e kadar"
    text = html_to_text("<p>1300 cm<sup>3 </sup>ve aşağısı</p>")
    assert tidy_text(text) == "1300 cm³ ve aşağısı"
