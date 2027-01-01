# Document schema

Schema version: **0.4.0** (stored in every Parquet file as the `ttc_schema_version` metadata key).
A release holds documents of one schema version only (`release.md`).

- 0.4.0 added `warc_record`, the Common Crawl record a web document was made from, and
  `is_translation` (decision F3-11).
- 0.3.0 added `content_sha256`, `license_url` and `license_snapshot_sha256`: the evidence of each
  document's license as it stood when the document was taken (decision F2-13, `provenance.md`).
- 0.2.0 added `lid_score`, `non_latin_ratio` and `quality_flags`.

The schema is defined in `src/the_turkish_commons/schema.py` (`ARROW_SCHEMA`) and enforced by the
`SchemaValidator` step, which runs right before documents are written. Documents that fail
validation are rejected, not written.

## Fields

| Field | Type | Nullable | Notes |
|---|---|---|---|
| `id` | string | no | Stable ID, see below |
| `text` | string | no | Non-empty, NFC-normalized |
| `source_id` | string | no | snake_case source name, e.g. `wikipedia_tr`, `mevzuat`, `tatoeba` |
| `source_doc_id` | string | no | ID in the source (page ID, sentence ID, legislation number) |
| `url` | string | no | `http(s)://` URL of the document in the source |
| `title` | string | yes | Title, if the source has one |
| `snapshot` | string | no | Dump or snapshot identifier |
| `fetch_date` | date | no | Download date |
| `content_sha256` | string | no | Hex SHA-256 of the source content the document was made from, as taken, before any transformation (see below) |
| `warc_record` | struct | yes | Web documents: the Common Crawl WARC record the document was made from (see below); null for other sources |
| `rights_basis` | string | no | `public_domain`, `official_text` or `open_license`; must match `license` |
| `license` | string | no | SPDX identifier or `LicenseRef-*`; must be on the allow-list below |
| `license_url` | string | yes | Address of the license's legal text (allow-list below); null for the licenses that have none. Set by the validation step and must match `license` |
| `license_evidence` | string | no | What the license claim rests on (URL, template, legal article) |
| `license_snapshot_sha256` | string | yes | Hex SHA-256 of the dated copy of the page `license_evidence` names, made with `ttc license-snapshot` (`provenance.md`); null when the evidence is not a web page (`wikisource_tr`: the reviewed list of works in this repository) |
| `attribution` | string | yes | Required for CC BY and CC BY-SA licenses |
| `doc_type` | string | yes | Kind of document within its source: legislation type for `mevzuat` (kanun, yönetmelik, ...); `entry` or `inflected_form` for `wiktionary_tr`; `book`, `cookbook` or `wikijunior` for `wikibooks_tr`; `work` for `wikisource_tr`; `travel_guide` for `wikivoyage_tr`; `documentation` for the open-source documentation sources (`oss-docs.md`); `research_article` for the journals (`journals.md`); `research_article`, `preprint`, `book`, `book_section`, `proceedings`, `report` or `thesis` for `zenodo_tr`, `zenodo_tr_2` and `zenodo_tr_3` (`zenodo.md`) |
| `rg_section` | string | yes | Official Gazette section |
| `is_translation` | bool | yes | `true` if the source says the document is a translation (open-source documentation translated from English); null if the source does not say, which does not mean that it is not one (Wikipedia, web pages, Tatoeba). Machine translations are not included (`content-policy.md`) |
| `lang` | string | yes | ISO 639-3 code plus script, e.g. `tur_Latn`; null if language identification did not run |
| `lang_score` | float32 | yes | Confidence in [0, 1]; set together with `lang` |
| `lid_score` | float32 | yes | Probability of `tur_Latn` in [0, 1], whatever `lang` is; set by the `language` step, null if it did not run or the identifier did not report it |
| `non_latin_ratio` | float32 | no | Share of letters that are not Latin script, in [0, 1]; set by the `script` step. Digits, punctuation, symbols and combining marks are not letters |
| `pii_redactions` | list of struct | no | `{type, count}` per masked PII type (`email`, `orcid`, `iban`, `tckn`, `phone`), set by the `mask_pii` step; `[]` if nothing was masked |
| `quality_flags` | list of string | no | Unique snake_case labels of checks the document was flagged by but kept, e.g. `non_latin_paragraph` or the reason of a filter in flag mode; `[]` if none |
| `pipeline_version` | string | no | Git commit of the code that wrote the file (`-dirty` if it had uncommitted changes) |

Optional strings are either a non-empty string or null, never `""`.

### Content digests

`content_sha256` ties a document's license to the content it was given for. If the same address is
taken again later and its content has changed, the new content is a new version, judged under the
license of the day it was taken; the old license is not carried over to it (license policy §6.1).

| Source | Content hashed |
|---|---|
| `wikipedia_tr`, `wiktionary_tr`, `wikibooks_tr` | The page's wikitext (`source_text` of the CirrusSearch record), UTF-8 |
| `wikisource_tr` | The wikitext the text was extracted from: the page's wikitext with the scan pages it transcludes put in place |
| `tatoeba` | The sentence's text field in the export, before any change |
| `mevzuat` | The downloaded page file (HTML frame or PDF) as `ttc mevzuat-fetch` saved it (`page_sha256` in the pack) |
| `jsonl` sources | The value given in the input; otherwise the text as given |

The digest is taken before mojibake repair, normalization and PII masking, so it does not match the
published text; the published text differs from the source (`release.md`).

### WARC records

Common Crawl is an independent, lasting archive of the pages it fetched, so for web documents it is
the dated copy of the source content: `warc_record` says where the record is, and the record can be
fetched again at any time with an HTTP range request (no copy of it is kept by TTC).

| Key | Type | Notes |
|---|---|---|
| `filename` | string | Path of the WARC file relative to `https://data.commoncrawl.org/`, e.g. `crawl-data/CC-MAIN-2026-51/segments/…/warc/….warc.gz` |
| `offset` | int64 | Byte offset of the record's gzip member in that file |
| `length` | int64 | Length in bytes of that gzip member |
| `record_id` | string | The record's `WARC-Record-ID`, e.g. `<urn:uuid:01a23381-2a36-7607-8a3d-29ef69ad47c4>` |

All four keys are present and non-null when the field is set.

### Stable IDs

`id` is the hex SHA-256 digest of `source_id`, the character U+001F and `source_doc_id`, encoded as
UTF-8 (`the_turkish_commons.core.ids.document_id`). The same source document gets the same ID in
every run and version, so IDs can be used for deduplication, takedown block lists and release diffs.

### License allow-list

Defined in `src/the_turkish_commons/core/licenses.py`. Each license implies a rights basis, a
published subset and whether attribution is required.

| License | Rights basis | Subset | Attribution | `license_url` |
|---|---|---|---|---|
| `LicenseRef-TR-FSEK-31` | `official_text` | `pd_official` | no | null |
| `LicenseRef-Public-Domain` | `public_domain` | `pd_official` | no | null |
| `CC0-1.0` | `open_license` | `cc0` | no | https://creativecommons.org/publicdomain/zero/1.0/legalcode |
| `CC-BY-3.0`, `CC-BY-4.0` | `open_license` | `cc_by` | yes | https://creativecommons.org/licenses/by/3.0/legalcode, .../by/4.0/legalcode |
| `LicenseRef-CC-BY-2.0-FR` | `open_license` | `cc_by` | yes | https://creativecommons.org/licenses/by/2.0/fr/legalcode |
| `CC-BY-SA-2.0`, `CC-BY-SA-3.0`, `CC-BY-SA-4.0` | `open_license` | `cc_by_sa` | yes | https://creativecommons.org/licenses/by-sa/2.0/legalcode, .../by-sa/3.0/legalcode, .../by-sa/4.0/legalcode |

CC BY 2.0 France (used by Tatoeba) is not on the SPDX License List, so it is recorded as a
`LicenseRef`. Adding a license is a content-policy change (see `content-policy.md`).

## Output files

Validated documents are written as zstd-compressed Parquet with exactly the columns above:

```
<output_dir>/<subset>/<source_id>/<counter>_<rank>.parquet
```

Each subset directory is one dataset configuration, so share-alike terms only apply to their own
subset; under it, each source has a folder of its own (`pipeline.md`, decision F2-14).

## Rejection records

Every rejected document is recorded, without its text, under
`<run>/rejections/<step>/<rank>.jsonl.gz`:

| Field | Notes |
|---|---|
| `id` | Document ID |
| `source_id` | Source |
| `step` | Step that rejected the document |
| `reason` | snake_case reason, e.g. `invalid_record` |
| `detail` | Optional free text; for `invalid_record`, the failed checks such as `license:not_allowed; attribution:required` |
