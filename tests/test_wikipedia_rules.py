"""Which Wikipedia pages are left out: disambiguation and living-person rules."""

from __future__ import annotations

import pytest

from the_turkish_commons.core.wikipedia import (
    DISAMBIGUATION_CATEGORY,
    LIVING_PEOPLE_CATEGORY,
    WIKIDATA_HUMANS_HEADER,
    WIKIDATA_HUMANS_QUERY,
    Exclusion,
    exclusion,
    is_death_category,
    parse_wikidata_humans,
)

# Synthetic QIDs; no real people.
TSV = [
    WIKIDATA_HUMANS_HEADER + "\n",
    "<http://www.wikidata.org/entity/Q101>\t1957\n",
    "<http://www.wikidata.org/entity/Q102>\t\n",
    "<http://www.wikidata.org/entity/Q103>\t1850\n",
    "<http://www.wikidata.org/entity/Q104>\t1850\n",
    "<http://www.wikidata.org/entity/Q104>\t1902\n",
    "<http://www.wikidata.org/entity/Q105>\t-450\n",
    "<http://www.wikidata.org/entity/Q106>\t\n",  # an unknown date of birth has no year
    '<http://www.wikidata.org/entity/Q107>\t"1888"^^<http://www.w3.org/2001/XMLSchema#int>\n',
    "\n",
]
HUMANS = parse_wikidata_humans(TSV)


def test_parse() -> None:
    assert HUMANS == {
        "Q101": (1957,),
        "Q102": (),
        "Q103": (1850,),
        "Q104": (1850, 1902),
        "Q105": (-450,),
        "Q106": (),
        "Q107": (1888,),
    }


def test_the_query_asks_for_years_only() -> None:
    assert "BIND(YEAR(?date) AS ?birth)" in WIKIDATA_HUMANS_QUERY


@pytest.mark.parametrize(
    "lines",
    [
        [],
        ["item\tbirth\n"],
        [WIKIDATA_HUMANS_HEADER, "<http://www.wikidata.org/entity/P31>\t\n"],
        [WIKIDATA_HUMANS_HEADER, "Q0\t\n"],
        # A full date is what the query asked for before it asked for years only.
        [WIKIDATA_HUMANS_HEADER, "<http://www.wikidata.org/entity/Q1>\t1957-03-01T00:00:00Z\n"],
        [WIKIDATA_HUMANS_HEADER, "<http://www.wikidata.org/entity/Q1>\tunknown\n"],
    ],
)
def test_parse_errors(lines: list[str]) -> None:
    with pytest.raises(ValueError):
        parse_wikidata_humans(lines)


@pytest.mark.parametrize(
    ("categories", "item", "expected"),
    [
        ([DISAMBIGUATION_CATEGORY], None, Exclusion("disambiguation", "category")),
        ([LIVING_PEOPLE_CATEGORY], None, Exclusion("living_person", "category")),
        # The category applies in every case, even with a death category.
        (
            [LIVING_PEOPLE_CATEGORY, "1990'da ölenler"],
            "Q103",
            Exclusion("living_person", "category"),
        ),
        ([], "Q101", Exclusion("living_person", "wikidata_born_1900_or_later")),
        ([], "Q102", Exclusion("living_person", "wikidata_no_birth_date")),
        ([], "Q106", Exclusion("living_person", "wikidata_no_birth_date")),
        # Conflicting birth dates: the latest one decides.
        ([], "Q104", Exclusion("living_person", "wikidata_born_1900_or_later")),
        ([], "Q103", None),
        ([], "Q105", None),
        # A death category keeps the page although Wikidata has no date of death.
        (["1985'te ölenler"], "Q101", None),
        (["Örnekşehir ilinde ölenler"], "Q102", None),
        # Not a human without a date of death, or no Wikidata item.
        (["1957 doğumlular"], "Q999", None),
        ([], None, None),
    ],
)
def test_exclusion(categories: list[str], item: str | None, expected: Exclusion | None) -> None:
    assert exclusion(categories, item, HUMANS) == expected


def test_death_categories() -> None:
    assert is_death_category("1950'de ölenler")
    assert is_death_category("Kalp krizinden ölenler")
    assert not is_death_category("ölenler")
    assert not is_death_category("Ölen kişiler listesi")
