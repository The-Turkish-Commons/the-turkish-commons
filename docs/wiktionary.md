# Turkish Wiktionary

Turkish Wiktionary (Vikisözlük) entries come from the weekly
[CirrusSearch index dump](https://dumps.wikimedia.org/other/cirrus_search_index/) of
`trwiktionary` (one file, `trwiktionary_content-<YYYYMMDD>-00000.json.bz2`). Like Wikipedia
(`wikipedia.md`), each page record has the page's wikitext (`source_text`) and the page as
MediaWiki rendered it, with every template expanded, on one line (`text`).

The code is `the_turkish_commons.core.wiktionary` (extraction) and the `wiktionary` source
(`the_turkish_commons.sources.wiktionary`), which runs it on a dump with `ttc run`. The reading of
CirrusSearch dumps is shared with Wikipedia (`the_turkish_commons.sources.cirrus`). Its
records are checked against the [input contract](wikipedia.md#input-contract) before they are
read.

## What is kept

The license policy keeps definitions and editor examples only; quotations from published works
are dropped, as are example sentences whose markup does not show what they are.

- **Pages.** Article pages with a `==Türkçe==` section. Most pages of the dump are words of other
  languages; pages without a Türkçe section are not documents and are only counted
  (`skipped_no_turkish`), like redirects and other namespaces.
- **Sections.** Only part-of-speech sections of the Türkçe section: Ad, Eylem, Özel ad, Ön ad,
  Belirteç, Deyim, Atasözü, Kısaltma, Ünlem, Adıl, İfade, Son ek, Ön ek, Ek, Sembol, Harf, Edat,
  Bağlaç, Sayı adı, Sıral sayı, Ortaç, Yardımcı eylem, Birleşik eylem, Ek eylem and their
  variants (İsim, Sıfat, Zarf, Zamir, Fiil, Önad), at any heading level. Etymology, pronunciation,
  translations, idioms and proverbs lists, derived and related terms, synonyms sections, usage
  notes, references and the other sections are left out.
- **Definitions.** The `#` lines (and `##` lines) of those sections.
- **Examples.** A line under a definition (`#:`, `#*`) is kept only if `{{örnek|dil=tr|...}}` or
  `{{ux|tr|...}}` marks it as an example and names no author (`{{örnek|dil=tr|<sentence>|<author>}}`
  and `{{ux|tr|<sentence>||<author>}}` are quotations). Quotation templates (`tanıklık`, `kt`, `mt`,
  `kitaptan tanıklık`, the citation templates, ...) and lines without an example template
  (`#* <sentence> - <author>` and plain sentences) are dropped; so are synonym and antonym lines.

## Rendering definitions

Each definition line is rendered from its wikitext: links become their text, bold and italics are
removed, and references, files and categories are left out. The templates found most often in
definitions are reproduced: labels (`t`, `terim`, `mecaz`, `ağız`, `mânâ`, `adıl`, ...), template
definitions (`eş anlamlı`, `kısaltma`, `farklı`, `yanlış yazım`, `özel ad`, `mastarı`, ...) and link
templates. A definition is kept only if its rendering is found in the page's rendered `text`, so a
rendering that differs from MediaWiki's is dropped rather than kept wrong. Some label templates
show other words than their argument ("alay" is shown as "alay ifadeli sözcükler"): when the
rendering is not found, the definition's text without labels is looked up and the labels that
precede it in `text` are taken as they are shown there.

**Inflections.** Most Turkish pages are inflected forms ("evde", "gelmiyorlar") whose definition is
an inflection template (`tr-çekim`, `tr-ünlü-çekimi`, `tr-ma/me-çekim`, `çekim`, `hâl`, `ad-hâl`,
...). A Lua module computes their output from the page title, so it cannot be reproduced; it is
read from `text` instead, where it has the form `<lemma> sözcüğünün <analysis> çekimi` or
`<lemma> sözcüğünün çekimi: <analyses>`. The analysis is read word by word from a fixed list of
grammatical terms. The search text runs several analyses together (`ikinci tekil şahıs belirtme
çoğul üçüncü tekil şahıs belirtme çoğul`); in the Markdown they are separated by `;`: an analysis
ends with its case and number (or is a bare number, the nominative plural) before a person or
another case, or with its polarity before the next mood. Inflections are read in order, after the text of the previous definition. This
relies on the Türkçe section being the page's first language section, as on almost every page;
on the other pages, inflection definitions are dropped (`inflection_skipped`).

A definition is dropped, and counted in the document's `extraction` metadata and the reader's
stats, when it has a template without a resolver (`unknown_template`, with the template name in
`unknown_template:<name>`), nothing besides labels (`no_text`), wiki markup left in the rendering
(`broken_markup`), or a rendering not found in `text` (`not_found`; for instance a Lua error shown
instead of an inflection).

## Documents

The text is Markdown: one `##` heading per part of speech, numbered definitions, and each kept
example as a nested item under its definition. The page title is not in the text; the `# <title>`
prefix is added at release, as for Wikipedia.

```
## Ad

1. (kuşlar) Kayalıklarda yaşayan küçük, gri bir kuş.
   - Taşkuş sabahları öter.
2. (mecaz) Çok hızlı davranan kimse.
```

`doc_type` is `inflected_form` when every kept definition of the page comes from an inflection
template, `entry` otherwise (decision F2-3 of the phase 2 plan: inflected forms are included and
marked). A definition written out by hand in the same words ("aktarılmak fiilinin bildirme kipi
geniş zaman 1. çokluk şahıs olumlu çekimi", also with "eyleminin") counts as an inflection too. A page with a Türkçe
section but no kept definition is rejected as `no_definitions`; one that cannot be parsed, as
`extraction_error`. An inflected form that negates `-(y)Abil-` ("atabilmeyeceksin",
"görebilmezlermiş") is rejected as `negated_ability_form`: inflection tables generate these, but
Turkish writes `-(y)AmA-` ("atamayacaksın"). The verbal noun ("abanabilmelerimiz") is kept. The
v0.1-dev3 release had 785 such pages.

`source_id = "wiktionary_tr"`; `source_doc_id` is the page ID; `url` is the entry page; `snapshot`
is the dump name (`trwiktionary_content-<YYYYMMDD>`); `fetch_date` is the date the dump file was
last written; `license = "CC-BY-SA-4.0"`, `rights_basis = "open_license"` (subset `cc_by_sa`);
`attribution` is "Wiktionary contributors" with the page address; `license_evidence` is the
[dump license page](https://dumps.wikimedia.org/legal.html). Each run needs a dated copy of that page, made with `ttc license-snapshot wiktionary` (`license_snapshot`
in the configuration; `provenance.md`); documents carry its SHA-256 as `license_snapshot_sha256`
and the SHA-256 of the page's wikitext as `content_sha256`. The interim shards also keep the page revision and the extraction counts.

## Running

```
uv run ttc run configs/wiktionary_tr.toml
```

The dump has no published checksum; the run's manifest records the SHA-256 of the copy used.
