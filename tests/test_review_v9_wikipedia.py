"""Wikipedia text cleaning after the ninth review (own sample round 1)."""

from __future__ import annotations

from the_turkish_commons.core.wikipedia import clean_article_text


def test_maintenance_tags_are_removed() -> None:
    assert clean_article_text("Köy 1923'te kuruldu.[kaynak belirtilmeli]") == (
        "Köy 1923'te kuruldu."
    )
    assert clean_article_text("Bunu [kim?] söyledi ve [ne zaman?] gitti.") == (
        "Bunu söyledi ve gitti."
    )
    assert clean_article_text("ortaya çıktı.[kaynak belirtilmeli]Bunun sonucu") == (
        "ortaya çıktı. Bunun sonucu"
    )
    assert clean_article_text("Nüfus 1990.[sayfa belirt]Sonra arttı.") == (
        "Nüfus 1990. Sonra arttı."
    )


def test_editorial_brackets_in_quotes_stay() -> None:
    text = 'Mektupta "bu kitab [sic] okundu" ve "[bir] gün" yazar.'
    assert clean_article_text(text) == text


def test_rendered_errors_are_removed() -> None:
    text = (
        "Gelir arttı.Kaynak hatası: <ref> etiketi için </ref> kapanışı eksik "
        "(Bkz: Kaynak gösterme) Sonra azaldı."
    )
    assert clean_article_text(text) == "Gelir arttı. Sonra azaldı."
    assert clean_article_text("Müze Lua hatası: too many expensive function calls. var.") == (
        "Müze var."
    )
    assert clean_article_text("Yazı:contentReference[oaicite:6]{index=6} bitti.") == ("Yazı bitti.")
    assert clean_article_text(
        "Başlık\n\nLua hatası: too many expensive function calls.\n\nSon"
    ) == ("Başlık\n\nSon")


def test_glued_sentences_get_a_space() -> None:
    assert clean_article_text("Vokalde o vardı etmişlerdir.Vokalde ise") == (
        "Vokalde o vardı etmişlerdir. Vokalde ise"
    )
    assert clean_article_text("Evlilikleri fırtınalıydı.Bertha'nın ailesi") == (
        "Evlilikleri fırtınalıydı. Bertha'nın ailesi"
    )


def test_names_code_and_tables_are_not_split() -> None:
    for text in (
        "Yandex.Disk ve Misli.Com ile ShiftDelete.Net",
        "www.example.Com/yol ve ad@posta.Com",
        "Bölg.Lig şampiyonu",
        "int n = dizi.Length;",
        "System.Collections.Generic kullanılır.",
        "| 3 | aldı.Bölükleri |",
    ):
        assert clean_article_text(text) == text
    code = "```\nyazdır.Merhaba\n[kim?]\n```"
    assert clean_article_text(code) == code
