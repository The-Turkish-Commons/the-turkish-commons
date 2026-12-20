"""License marks, page scans, AI opt-outs and news signals, on synthetic pages."""

from __future__ import annotations

import pytest

from the_turkish_commons.core.license_marks import (
    LicenseName,
    broad_license_terms,
    is_badge,
    license_from_url,
    licenses_in_text,
)
from the_turkish_commons.core.news import (
    agency_credit,
    first_published_note,
    news_sections,
    news_signals,
    schema_news,
)
from the_turkish_commons.core.optout import (
    AI_TRAINING_CRAWLERS,
    blocked_ai_crawlers,
    content_signal_opt_outs,
    is_allowed,
    is_page_opted_out,
    page_opt_outs,
    parse_robots,
)
from the_turkish_commons.core.webpage import declared_charset, decode_html, scan_page


class TestLicenseUrls:
    @pytest.mark.parametrize(
        ("url", "label"),
        [
            ("https://creativecommons.org/licenses/by-sa/4.0/", "CC-BY-SA-4.0"),
            ("http://creativecommons.org/licenses/by/4.0/deed.tr", "CC-BY-4.0"),
            ("//creativecommons.org/licenses/by-nc-sa/4.0/legalcode", "CC-BY-NC-SA-4.0"),
            ("https://creativecommons.org/licenses/by/3.0/de/", "CC-BY-3.0-DE"),
            ("https://creativecommons.org/licenses/by-sa/3.0/tr/deed.en", "CC-BY-SA-3.0-TR"),
            ("https://creativecommons.org/licenses/by/4.0/?ref=chooser-v1", "CC-BY-4.0"),
            ("https://www.creativecommons.org/licenses/by-nd/2.5", "CC-BY-ND-2.5"),
            ("https://creativecommons.org/publicdomain/zero/1.0/", "CC0-1.0"),
            ("https://creativecommons.org/publicdomain/mark/1.0/", "PDM-1.0"),
            ("https://creativecommons.org/licenses/publicdomain/", "CC-OTHER"),
            ("https://creativecommons.org/licenses/by-sa/", "CC-BY-SA"),
            ("https://i.creativecommons.org/l/by-sa/4.0/88x31.png", "CC-BY-SA-4.0"),
            ("https://licensebuttons.net/l/by-nc/3.0/tr/88x31.png", "CC-BY-NC-3.0-TR"),
            ("https://licensebuttons.net/p/zero/1.0/88x31.png", "CC0-1.0"),
        ],
    )
    def test_labels(self, url: str, label: str) -> None:
        name = license_from_url(url)
        assert name is not None and name.label == label

    @pytest.mark.parametrize(
        "url",
        [
            "https://creativecommons.org/",
            "https://creativecommons.org/about/cclicenses/",
            "https://example.org/licenses/by/4.0/",
            "https://mirrors.creativecommons.org/presskit/icons/cc.svg",
        ],
    )
    def test_not_licenses(self, url: str) -> None:
        assert license_from_url(url) is None

    def test_badges_and_flags(self) -> None:
        assert is_badge("https://i.creativecommons.org/l/by/4.0/80x15.png")
        assert not is_badge("https://creativecommons.org/licenses/by/4.0/")
        nc = LicenseName("by-nc-nd", "4.0")
        assert nc.non_commercial and nc.no_derivatives
        assert not LicenseName("by-sa", "4.0").non_commercial


class TestLicenseSentences:
    @pytest.mark.parametrize(
        ("text", "labels"),
        [
            (
                "Bu eser Creative Commons Atıf-GayriTicari-AynıLisanslaPaylaş 4.0 Uluslararası "
                "Lisansı ile lisanslanmıştır.",
                ["CC-BY-NC-SA-4.0"],
            ),
            (
                "İçerik Creative Commons Atıf 4.0 Uluslararası lisansı altındadır.",
                ["CC-BY-4.0"],
            ),
            (
                "Creative Commons Atıf-Türetilemez 3.0 Türkiye Lisansı",
                ["CC-BY-ND-3.0"],
            ),
            (
                "This work is licensed under a Creative Commons Attribution-ShareAlike 4.0 "
                "International License.",
                ["CC-BY-SA-4.0"],
            ),
            ("Metinler CC BY-SA 4.0 ile kullanılabilir.", ["CC-BY-SA-4.0"]),
            ("Lisans: CC-BY-NC-ND-4.0", ["CC-BY-NC-ND-4.0"]),
            ("Fotoğraf: CC BY 2.0", ["CC-BY-2.0"]),
            ("Veriler CC0 olarak paylaşılmıştır.", ["CC0-1.0"]),
            ("Creative Commons lisanslı içerik (Atıf)", ["CC-BY"]),
        ],
    )
    def test_statements(self, text: str, labels: list[str]) -> None:
        assert [name.label for name in licenses_in_text(text)] == labels

    @pytest.mark.parametrize(
        "text",
        [
            "Creative Commons bir kâr amacı gütmeyen kuruluştur.",
            "Renk kodu #CC0000 ve CCBY şirketi.",
            "Bütün hakları saklıdır. © 2026",
            "Creative Commons lisansları hakkında bilgi alın.",
        ],
    )
    def test_not_statements(self, text: str) -> None:
        assert licenses_in_text(text) == []

    def test_broad_terms(self) -> None:
        text = "Bu sitenin lisans koşulları; bazı görseller kamu malıdır. Creative Commons"
        assert broad_license_terms(text) == ["lisans", "creative_commons", "kamu_mali"]
        assert broad_license_terms("Tüm hakları saklıdır.") == []


PAGE = """<!DOCTYPE html>
<html lang="tr">
<head>
  <meta charset="utf-8">
  <title>Örnek Sayfa</title>
  <meta name="robots" content="index, follow">
  <meta name="generator" content="WordPress 6.9">
  <meta property="og:type" content="article">
  <link rel="license" href="https://creativecommons.org/licenses/by-sa/4.0/deed.tr">
  <script type="application/ld+json">
    {"@context": "https://schema.org", "@graph": [
      {"@type": ["BlogPosting"], "license": {"@id": "https://creativecommons.org/licenses/by-sa/4.0/"}},
      {"@type": "WebSite"}]}
  </script>
</head>
<body class="has-footer site-footer-fixed">
  <div id="content" class="content-area">
    <article>
      <h1>Başlık</h1>
      <p>Ana metin, iki cümle. Bir cümle daha.</p>
      <figure class="wp-block-image"><img src="g.jpg">
        <figcaption>Görsel: CC BY 2.0</figcaption></figure>
    </article>
  </div>
  <aside class="widget-area"><img data-src="https://licensebuttons.net/l/by-nc/4.0/88x31.png"></aside>
  <div class="site-footer">
    <p>Bu sitedeki içerik <a rel="license" href="https://creativecommons.org/licenses/by-sa/4.0/">
    Creative Commons Atıf-AynıLisanslaPaylaş 4.0</a> lisansı ile sunulmaktadır.</p>
    <a rel="license" href="/lisans/">Lisans</a>
  </div>
  <script>var text = "Creative Commons Atıf 4.0 lisansı";</script>
</body>
</html>
"""


class TestPageScan:
    def test_marks_and_positions(self) -> None:
        scan = scan_page(PAGE)
        found = {(m.kind, m.license.label, m.position, m.source) for m in scan.marks}
        assert found == {
            ("rel_license", "CC-BY-SA-4.0", "head", "link"),
            ("metadata", "CC-BY-SA-4.0", "head", "json-ld"),
            ("sentence", "CC-BY-2.0", "figure", "text"),
            ("badge", "CC-BY-NC-4.0", "sidebar", "img"),
            ("rel_license", "CC-BY-SA-4.0", "footer", "a"),
            ("sentence", "CC-BY-SA-4.0", "footer", "text"),
        }
        assert scan.licenses() == ["CC-BY-2.0", "CC-BY-NC-4.0", "CC-BY-SA-4.0"]
        assert scan.licenses(("badge",)) == ["CC-BY-NC-4.0"]

    def test_page_facts(self) -> None:
        scan = scan_page(PAGE)
        assert scan.title == "Örnek Sayfa"
        assert scan.html_lang == "tr"
        assert scan.generator == "WordPress 6.9"
        assert scan.og_type == "article"
        assert scan.robots == ("index", "follow")
        assert scan.schema_types == ("BlogPosting", "WebSite")
        assert scan.other_license_links == ("/lisans/",)
        assert not scan.parse_error

    def test_texts(self) -> None:
        scan = scan_page(PAGE)
        assert scan.texts["main"] == "Başlık\nAna metin, iki cümle. Bir cümle daha."
        assert scan.texts["figure"] == "Görsel: CC BY 2.0"
        assert "var text" not in scan.text  # scripts are not text
        assert scan.texts["body"] == ""  # the body's own classes do not make it a footer

    def test_microdata_rdfa_and_meta(self) -> None:
        html = (
            '<html><head><meta name="DC.rights" content="CC BY 4.0"></head><body>'
            '<div itemscope itemtype="https://schema.org/NewsArticle">'
            '<link itemprop="license" href="https://creativecommons.org/licenses/by/4.0/"></div>'
            '<span property="dct:license" resource="https://creativecommons.org/publicdomain/zero/1.0/">'
            "</span></body></html>"
        )
        scan = scan_page(html)
        assert {(m.kind, m.license.label, m.source) for m in scan.marks} == {
            ("metadata", "CC-BY-4.0", "meta"),
            ("metadata", "CC-BY-4.0", "microdata"),
            ("cc_link", "CC-BY-4.0", "link"),
            ("metadata", "CC0-1.0", "rdfa"),
        }
        assert scan.schema_types == ("NewsArticle",)

    def test_broken_markup(self) -> None:
        html = (
            "<html><head><title>T</title><meta charset=utf-8><body><footer><p>CC BY-SA 4.0"
            "<div><p>Metin</span></footer><p>Son</div>"
        )
        scan = scan_page(html)
        assert [(m.license.label, m.position) for m in scan.marks] == [("CC-BY-SA-4.0", "footer")]
        assert scan.texts["body"] == "Son"

    def test_svg_title_is_not_the_title(self) -> None:
        html = "<html><body><svg><title>icon</title></svg><p>x</p></body></html>"
        assert scan_page(html).title is None

    def test_tolerates_bad_json_ld(self) -> None:
        html = '<html><head><script type="application/ld+json">{bad json</script></head></html>'
        assert scan_page(html).schema_types == ()


class TestDecoding:
    def test_declared_charsets(self) -> None:
        payload = "Şehir".encode("cp1254")
        assert declared_charset(payload, "text/html; charset=iso-8859-9") == "windows-1254"
        meta = b'<html><head><meta charset="windows-1254">' + payload
        assert declared_charset(meta, "text/html") == "windows-1254"
        assert decode_html(meta)[0].endswith("Şehir")

    def test_fallbacks(self) -> None:
        assert decode_html("Ağaç".encode()) == ("Ağaç", "utf-8")
        assert decode_html(b"\xef\xbb\xbfA\xc4\x9fa\xc3\xa7")[0] == "Ağaç"
        assert decode_html(b"caf\xe9", "text/html; charset=unknown-charset")[0] == "caf\ufffd"


class TestOptOut:
    def test_page_signals(self) -> None:
        signals = page_opt_outs(
            ["index", "noai", "noimageai"],
            "1",
            [("X-Robots-Tag", "googlebot: noai"), ("TDM-Reservation", "1")],
        )
        assert signals == [
            "header_noai",
            "header_tdm_reservation",
            "meta_noai",
            "meta_noimageai",
            "meta_tdm_reservation",
        ]
        assert is_page_opted_out(signals)
        assert not is_page_opted_out(page_opt_outs(["noimageai"], "0", []))

    ROBOTS = """
# Example
User-agent: *
Disallow: /admin/
Content-Signal: search=yes, ai-train=no

User-agent: GPTBot
User-agent: ClaudeBot
Disallow: /

User-agent: CCBot
Allow: /
Disallow: /private
"""

    def test_robots_groups(self) -> None:
        robots = parse_robots(self.ROBOTS)
        blocked = {(block.agent, block.via) for block in blocked_ai_crawlers(robots)}
        assert blocked == {("GPTBot", "own"), ("ClaudeBot", "own")}
        assert content_signal_opt_outs(robots) == ["content_signal_ai_train_no"]
        deep = {block.agent for block in blocked_ai_crawlers(robots, "/admin/x")}
        assert deep == set(AI_TRAINING_CRAWLERS) - {"CCBot"}
        assert {block.agent for block in blocked_ai_crawlers(robots, "/private/x")} >= {"CCBot"}

    def test_generic_block(self) -> None:
        robots = parse_robots("User-agent: *\nDisallow: /\n\nUser-agent: Googlebot\nAllow: /\n")
        blocks = blocked_ai_crawlers(robots)
        assert {block.via for block in blocks} == {"*"}
        assert len(blocks) == len(AI_TRAINING_CRAWLERS)

    def test_open_site(self) -> None:
        robots = parse_robots("User-agent: *\nDisallow:\n")
        assert blocked_ai_crawlers(robots) == []
        assert content_signal_opt_outs(robots) == []
        assert content_signal_opt_outs(parse_robots("Content-Usage: train-ai=n\n")) == [
            "content_usage_train_ai_n"
        ]

    @pytest.mark.parametrize(
        ("rules", "path", "allowed"),
        [
            ([(False, "/a")], "/a/b", False),
            ([(False, "/a"), (True, "/a/b")], "/a/b", True),
            ([(False, "/a/b"), (True, "/a")], "/a/b", False),
            ([(False, "/a"), (True, "/a")], "/a", True),
            ([(False, "/*.pdf$")], "/x.pdf", False),
            ([(False, "/*.pdf$")], "/x.pdf?y", True),
            ([(False, "/p*q")], "/pxxq/r", False),
            ([], "/", True),
        ],
    )
    def test_rule_matching(self, rules: list[tuple[bool, str]], path: str, allowed: bool) -> None:
        assert is_allowed(rules, path) is allowed


class TestNews:
    @pytest.mark.parametrize(
        ("url", "sections"),
        [
            ("https://example.edu.tr/tr/haberler/123-yeni-donem", ["haberler"]),
            ("https://example.org/duyuru.html", ["duyuru"]),
            ("https://example.org/bas%C4%B1n-b%C3%BClteni/2026", ["basin-bulteni"]),
            ("https://example.org/Gündem/x", ["gundem"]),
            ("https://example.org/news/a", ["news"]),
            ("https://example.org/haberci/a", []),
            ("https://example.org/blog/haber-yazmak-uzerine", []),
        ],
    )
    def test_sections(self, url: str, sections: list[str]) -> None:
        assert news_sections(url) == sections

    def test_agency_credit(self) -> None:
        assert agency_credit("ANKARA (AA) - Bakanlık açıkladı.") == "(AA)"
        assert agency_credit("İstanbul (İHA) - Olay yerine...") == "(İHA)"
        assert agency_credit("Anadolu Ajansı'nın haberine göre") == "Anadolu Ajansı"
        assert agency_credit("Bu yazıda AA pil türlerini anlatıyoruz.") is None
        assert agency_credit("x" * 500 + " (AA)") is None

    def test_first_published(self) -> None:
        assert first_published_note("Bu yazı ilk olarak Örnek gazetesinde yayımlanmıştır.")
        assert first_published_note("Makale 3 Mart tarihli Örnek gazetesinde yayımlandı.")
        assert first_published_note("This essay was originally published in Example Weekly.")
        assert not first_published_note("Kitap ilk olarak 1950'de basıldı.")

    def test_signals(self) -> None:
        assert schema_news(["BlogPosting", "OpinionNewsArticle"]) == ["OpinionNewsArticle"]
        signals = news_signals(
            "https://example.org/haber/1", ["NewsArticle"], "ANKARA (AA) - Haber metni."
        )
        assert signals == ["schema_news_article", "url_section", "agency_credit"]
        assert news_signals("https://example.org/blog/1", ["BlogPosting"], "Deneme.") == []
