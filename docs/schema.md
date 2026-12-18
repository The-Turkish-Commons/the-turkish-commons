# Document schema

Schema version: **0.2.0** (stored in every Parquet file as the `ttc_schema_version` metadata key).
Field names may still change until the first dataset release.

0.2.0 added `lid_score`, `non_latin_ratio` and `quality_flags`.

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
| `rights_basis` | string | no | `public_domain`, `official_text` or `open_license`; must match `license` |
| `license` | string | no | SPDX identifier or `LicenseRef-*`; must be on the allow-list below |
| `license_evidence` | string | no | What the license claim rests on (URL, template, legal article) |
| `attribution` | string | yes | Required for CC BY and CC BY-SA licenses |
| `doc_type` | string | yes | Kind of document within its source: legislation type for `mevzuat` (kanun, yönetmelik, ...); `entry` or `inflected_form` for `wiktionary_tr`; `book`, `cookbook` or `wikijunior` for `wikibooks_tr`; `work` for `wikisource_tr` |
| `rg_section` | string | yes | Official Gazette section |
| `lang` | string | yes | ISO 639-3 code plus script, e.g. `tur_Latn`; null if language identification did not run |
| `lang_score` | float32 | yes | Confidence in [0, 1]; set together with `lang` |
| `lid_score` | float32 | yes | Probability of `tur_Latn` in [0, 1], whatever `lang` is; set by the `language` step, null if it did not run or the identifier did not report it |
| `non_latin_ratio` | float32 | no | Share of letters that are not Latin script, in [0, 1]; set by the `script` step. Digits, punctuation, symbols and combining marks are not letters |
| `pii_redactions` | list of struct | no | `{type, count}` per masked PII type (`email`, `iban`, `tckn`, `phone`), set by the `mask_pii` step; `[]` if nothing was masked |
| `quality_flags` | list of string | no | Unique snake_case labels of checks the document was flagged by but kept, e.g. `non_latin_paragraph` or the reason of a filter in flag mode; `[]` if none |
| `pipeline_version` | string | no | Git commit of the code that wrote the file (`-dirty` if it had uncommitted changes) |

Optional strings are either a non-empty string or null, never `""`.

### Stable IDs

`id` is the hex SHA-256 digest of `source_id`, the character U+001F and `source_doc_id`, encoded as
UTF-8 (`the_turkish_commons.core.ids.document_id`). The same source document gets the same ID in
every run and version, so IDs can be used for deduplication, takedown block lists and release diffs.

### License allow-list

Defined in `src/the_turkish_commons/core/licenses.py`. Each license implies a rights basis, a
published subset and whether attribution is required.

| License | Rights basis | Subset | Attribution |
|---|---|---|---|
| `LicenseRef-TR-FSEK-31` | `official_text` | `pd_official` | no |
| `LicenseRef-Public-Domain` | `public_domain` | `pd_official` | no |
| `CC0-1.0` | `open_license` | `cc0` | no |
| `CC-BY-3.0`, `CC-BY-4.0` | `open_license` | `cc_by` | yes |
| `LicenseRef-CC-BY-2.0-FR` | `open_license` | `cc_by` | yes |
| `CC-BY-SA-3.0`, `CC-BY-SA-4.0` | `open_license` | `cc_by_sa` | yes |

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
