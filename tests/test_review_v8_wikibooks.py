"""Wikibooks fixes from the eighth review of v0.1-dev3.

The findings are in ``docs/review-v0.1-findings.md``.
"""

from __future__ import annotations

import pytest

from the_turkish_commons.core.wikibooks import has_prose

ADVANCED_MODELLING = (
    "# Blender 3D: Noob to Pro/İleri seviye modelleme\n\n#### İleri seviye modelleme\n\n"
    "- Modeling Techniques\n- High Dynamic Range imaging (HDRi)\n"
    "- Blender 3D: Noob to Pro/Creating a Light Probe\n"
    "- Realistic Water using Fluid Sim and Yafray\n"
    "- BBB's Particles -- New 2.46 Particle System\n- Modeling Textures\n- Bump Mapping\n"
    "- Normal Mapping\n- Texture Normals\n- Color Map Normals\n- Light Mapping"
)
ADVANCED_EXAMPLES = (
    "### İleri seviye örnekler\n\n- Python Script - 6 ders\n- İleri seviye modelleme - 11 ders\n\n"
    "#### İleri Seviye Animasyon\n\n- Introduction\n- Guided tour:\n"
    + "".join(f"  - Armature Object in Mode {n}\n" for n in range(40))
)
SOUPS = "# Yemek:Çorbalar\n\n" + "".join(f"- Çorba {n}\n" for n in range(80))


@pytest.mark.parametrize(
    ("text", "title", "lesson", "prose"),
    [
        (ADVANCED_MODELLING, "Blender 3D: Noob to Pro/İleri seviye modelleme", False, False),
        (ADVANCED_EXAMPLES, "Blender 3D: Noob to Pro/İleri seviye örnekler", False, False),
        (SOUPS, "Yemek:Çorbalar", False, False),
        ("- App_Name()\n- Cast()\n- Coalesce()\n" * 30, "SQL/Other Functions", False, False),
        # A list with a sentence in it, or of long items, is text.
        (SOUPS + "- Mercimek çorbası kışın çok içilir.\n", "Yemek:Çorbalar", False, True),
        (
            "- Soğanları ince ince doğrayıp biraz yağda kavurun\n"
            "- Kıymayı ekleyip suyunu çekene kadar orta ateşte pişirin\n- Tuz",
            "Yemek:Köfte",
            False,
            True,
        ),
        # A list beside a paragraph is judged as before.
        ("Bu kitapta şunlar var:\n\n" + "- Giriş\n" * 80, "Gambas", False, True),
        # Lists of a language course are word lists: kept as before.
        (
            "## A-C\n\n" + "".join(f"- Ülke {n} - Negara {n}\n" for n in range(40)),
            "Endonezce/Ülkeler",
            True,
            True,
        ),
        # Code with a list of names is judged as before.
        ("- Örnek\n\n```\nprint(1)\n```\n\n- Açıklama satırı burada", "Python/Örnek", False, True),
    ],
)
def test_list_of_names_is_not_prose(text: str, title: str, lesson: bool, prose: bool) -> None:
    assert has_prose(text, title, lesson) is prose
