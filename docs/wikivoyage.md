# Turkish Wikivoyage

Turkish Wikivoyage (Vikigezgin) pages come from the weekly
[CirrusSearch index dump](https://dumps.wikimedia.org/other/cirrus_search_index/) of
`trwikivoyage` (one file, `trwikivoyage_content-<YYYYMMDD>-00000.json.bz2`), like Wikibooks
(`wikibooks.md`). Each page record has the page's wikitext (`source_text`) and the page as
MediaWiki rendered it (`text`). Phase 3 plan §9.1.

The code is `the_turkish_commons.core.wikivoyage` (page rules) and the `wikivoyage` source
(`the_turkish_commons.sources.wikivoyage`). The text is extracted like a Wikipedia article's
(`the_turkish_commons.core.wiki_extract`), with the shared CirrusSearch reader and its
[input contract](wikipedia.md#input-contract). The source takes no options.

## Pages

Primary pages of the main namespace are read, each with `doc_type` `travel_guide`. Redirects
and other namespaces are only counted. Pages are rejected by the reader as:

- `main_page`: the wiki's main page (Anasayfa), which links to the project and its policies;
- `disambiguation`: pages with the `Anlam ayrımı` template or category;
- `empty_text`: pages that, once extracted, hold nothing but section headings (skeleton pages);
- `stub`: pages with fewer than 50 words once extracted, headings included (stubs and
  skeletons; decided before the run, source candidates §6-8);
- `extraction_error`: a page the extractor could not parse.

## Listings and markers

Wikivoyage's listing templates (`görün`, `yapın`, `yiyin`, `uyuyun`) and `marker` keep their
text: the place's name, address, hours and description. Two things are changed:

- The coordinates MediaWiki renders in front of a place's name, latitude, longitude and the
  marker's number written together with no space (`-33.4375-70.651 Santiago`,
  `40.76935429.4267936 Osman Hamdi Bey Müzesi`), are removed. Population figures with
  thousands points (`1.783.431 kişi`), dates and price ranges look the same, so a token is
  removed only when a capitalised word follows it (a place's name, or an acronym such as
  `TCG Gayret`), but not a currency code (`3.50-4.20 TL`). On the 2026-12-13 dump this removes
  495 of the 514 such tokens; the 19 left are population and area figures, a date in a link,
  prices, and one coordinate whose name starts with a digit (`19 Mayıs`).
- The number after a listing's `☏` sign, or after `faks:`, is replaced with `<PHONE>`. These are
  businesses' numbers, but they can be in any country's format, which `core.pii` does not
  recognise. E-mail addresses are masked by the `mask_pii` step like everywhere else; Turkish
  0850, 0800 and 0900 numbers outside listings are left alone there (`core.pii`).

## License and attribution

Wikivoyage text is CC BY-SA 4.0 (the same legal page as the other Wikimedia dumps,
`https://dumps.wikimedia.org/legal.html`, copied with `ttc license-snapshot wikivoyage`).
Documents go to the `cc_by_sa` subset; attribution is `Wikivoyage contributors, <page URL>`.

## Run

`configs/wikivoyage_tr.toml` reads the dump of 2026-12-13 (839,984 bytes, SHA-256
`3f11640d374d81e2e97c013753de4fd867c7fe7f7cfafdf6913e216412b8b8fe`). On that dump (run
`2026-12-20-a`): 1,003 records, 54 redirects, 949 primary pages; 218 rejected as `stub`, 10 as
`disambiguation` and 1 as `main_page`; 720 documents with 171,903 words (whitespace-separated)
after the transform steps. The source candidates' measurement counted 327 pages under 50 words
in the dump's plain `text` field; the rule counts the extracted text, which keeps headings and
listings, so fewer pages fall under it.

## Known limitations

- Many district pages share the same few generic list lines ("Yöresel et yemekleri ve kebap
  çeşitleri", "Geleneksel ev yemekleri"), which looks like generated stubs. They are kept;
  near-duplicate removal (phase 3 plan §8) works across the release.
