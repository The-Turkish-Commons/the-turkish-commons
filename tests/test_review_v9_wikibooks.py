"""Fixes from the ninth review of v0.1 (Wikibooks)."""

from the_turkish_commons.core.wikibooks import strip_navigation


def test_code_line_that_starts_with_a_stream_operator_is_kept() -> None:
    # C++/B2: a stream continued on the next line of a preformatted block.
    text = (
        "void Karmasik::Yazdir () const {\n"
        '   cout << "reel = " << reel_\n'
        "        << '\\n' << \"sanal = \" << sanal_ << '\\n'; }\n"
        "int main() {"
    )
    assert strip_navigation(text) == text


def test_bars_to_the_previous_and_next_pages_are_still_dropped() -> None:
    bars = [
        "<< Biyokimya'ya giriş | Termodinamik | Kataliz",
        "<<Giriş Genel Bilgiler>>",
        "<<Örnek Program - Vektörler ve Matrisler>>",
        "←Kurulum | Notasyon Kuralları→",
        "← Ana Sayfa / Önsöz",
        "← Orta Düzey — Düzeylere Göre Yapım Örnekleri — Profesyonel Düzey → Başlangıç Düzeyi",
        "→",
    ]
    for bar in bars:
        assert strip_navigation(f"Metin burada.\n{bar}\nSon.") == "Metin burada.\nSon."


def test_code_like_bar_signs() -> None:
    assert strip_navigation('<< "a" << b;') == '<< "a" << b;'
    assert strip_navigation("<< x\\n") == "<< x\\n"
    assert strip_navigation("<< { y }") == "<< { y }"
