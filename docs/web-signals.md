# Web page signals

What TTC reads from a web page's own HTML and HTTP headers to decide about it: license marks,
AI opt-outs and news signals. The rules that use them are in `content-policy.md` (web pages); the
code is plain functions in `the_turkish_commons.core` (`webpage`, `license_marks`, `optout`,
`news`). The phase 3 pilot measures how often each signal fires on Turkish pages and how precise
it is, before any of them decides about a document.

## License marks

`core.webpage.scan_page` walks the HTML once and records every mark with its kind, the license it
names and where it is.

| Kind | Found in |
|---|---|
| `rel_license` | `<a rel="license">` and `<link rel="license">` (also RDFa `cc:license`, `dct:license`) pointing to a Creative Commons deed |
| `cc_link` | Any other link to a deed or legal code (`creativecommons.org/licenses/…`, `/publicdomain/…`), with version, port and query (`?ref=chooser-v1`) |
| `badge` | License buttons from `i.creativecommons.org` and `licensebuttons.net` (also lazy-loaded `data-src`) |
| `metadata` | schema.org `license` in JSON-LD and microdata, RDFa `dct:license`/`cc:license` properties, `dc.rights`, `dcterms.license` and similar meta tags |
| `sentence` | License statements in the visible text, in Turkish and English: "Creative Commons Atıf-AynıLisanslaPaylaş 4.0 Uluslararası Lisansı", "licensed under a Creative Commons Attribution 4.0 International License", "CC BY-SA 4.0", "CC0" |

A license is named by its family (`by`, `by-sa`, `by-nc`, `by-nc-sa`, `by-nd`, `by-nc-nd`,
`zero` for CC0, `mark` for the Public Domain Mark, `other`), its version and its port; its label
reads `CC-BY-SA-4.0`, `CC-BY-3.0-DE`, `CC0-1.0`, `PDM-1.0`, or `CC-BY-SA` without a version.
Sentences are found where "Creative Commons" is followed within a short span by the license's
elements (Atıf/Attribution, GayriTicari/NonCommercial, Türetilemez/NoDerivatives,
AynıLisanslaPaylaş/ShareAlike) and a word for license, or in the short forms.

Where a mark is (`position`), most specific first:

| Position | Elements |
|---|---|
| `head` | The `head` element, and every `metadata` mark wherever it is |
| `figure` | `figure`, `figcaption`, caption and image-credit containers |
| `footer` | `footer`, `role="contentinfo"`, footer, copyright and colophon containers |
| `sidebar` | `aside`, `role="complementary"`, sidebar and widget containers |
| `main` | `main`, `article`, `role="main"` and the usual content containers (`entry-content`, …) |
| `body` | Anything else |

Containers are recognised by whole class or ID names; the `html` and `body` elements are never
classified by theirs. `rel="license"` links that do not point to Creative Commons are kept as
`other_license_links`: they are candidates for a site's own license page.

A mark is only what the page says. Whether it covers the page's text, whether it comes from the
site's owner and whether the license is accepted is decided in the domain review and by the
license allow-list.

## AI opt-outs

`core.optout`:

- **Page:** `noai` or `noimageai` in `<meta name="robots">` or an `X-Robots-Tag` header, and
  `tdm-reservation: 1` in a meta tag or an HTTP header (W3C TDM Reservation Protocol). `noai` and
  `tdm-reservation` leave a page out; `noimageai` is about images and is recorded only.
- **Domain:** `robots.txt`, read as RFC 9309 says (the group naming the crawler or else `*`; the
  longest matching rule, `Allow` on a tie; `*` and `$` wildcards). For each crawler on the
  versioned list `AI_TRAINING_CRAWLERS` (GPTBot, ClaudeBot, anthropic-ai, CCBot, Google-Extended,
  Applebot-Extended, Bytespider, meta-externalagent, …) it reports whether the path is closed to
  it, and whether by a group of its own or by `*`. `Content-Signal: ai-train=no` and
  `Content-Usage: train-ai=n` are reported as well.

## News signals

`core.news`, for pages of sites that are not news publishers:

| Signal | Fires on |
|---|---|
| `schema_news_article` | schema.org `NewsArticle` or one of its subtypes (JSON-LD or microdata) |
| `url_section` | A URL path section named `haber`, `haberler`, `duyuru`, `duyurular`, `basin`, `basindan`, `basin-bulteni`, `basin-aciklamasi`, `basin-odasi`, `son-dakika`, `gundem` (and plurals), `news`, `press`, `press-release(s)`, `announcements`; Turkish letters are spelled in ASCII and extensions dropped first |
| `agency_credit` | A news agency's credit in the first 400 characters of the text: `(AA)`, `(İHA)`, `(DHA)`, `(ANKA)`, "AA muhabiri", "Anadolu Ajansı", … |
| `first_published` | A note that the piece first appeared elsewhere: "ilk olarak … gazetesinde yayımlanmıştır", "originally published in …" |

The register classifier, the policy's fifth signal, is a model and runs in the pilot, outside
`core`.

## Decoding

`core.webpage.decode_html` decodes a payload with, in order: a UTF-8 byte order mark, the charset
of the HTTP `Content-Type`, a `meta` charset in the first 4 KiB, UTF-8. As browsers do, ISO-8859-1
is read as windows-1252 and ISO-8859-9 as windows-1254; bytes that do not decode are replaced.
