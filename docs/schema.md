# Document schema (draft)

> Draft. The schema is implemented and validated in Phase 0, PR 2. Field names may still change
> until the first release.

Every published document has the following fields.

| Field | Type | Notes |
|---|---|---|
| `id` | string | Stable ID: SHA-256 of `source_id` + source document ID |
| `text` | string | NFC-normalized text |
| `source_id` | string | `wikipedia_tr`, `mevzuat`, `wiktionary_tr`, `wikibooks_tr`, `tatoeba`, `wikisource_tr` |
| `source_doc_id` | string | ID in the source (page ID, sentence ID, legislation number) |
| `url` | string | Source URL |
| `title` | string, nullable | Title, if any |
| `snapshot` | string | Dump or snapshot identifier |
| `fetch_date` | date | Download date |
| `rights_basis` | enum | `public_domain`, `official_text`, `open_license` |
| `license` | string | SPDX identifier, e.g. `CC-BY-SA-4.0`, `CC-BY-2.0-FR`, `LicenseRef-TR-FSEK-31` |
| `license_evidence` | string | What the license claim rests on (URL, template, legal article) |
| `attribution` | string, nullable | Required for BY licenses (Tatoeba: author username) |
| `doc_type` | string, nullable | Legislation type (kanun, yönetmelik, ...) |
| `rg_section` | string, nullable | Official Gazette section |
| `lang` | string | Language identification result |
| `lang_score` | float | Language identification confidence |
| `pii_redactions` | list of struct | Which PII types were masked and how many times |
| `pipeline_version` | string | Git commit of the code that produced the document |

## Rejection records

Rejected documents are logged separately with `id`, `source_id`, `step`, `reason` and `detail`.
Rejection records never contain the document text.

## Implementation note

Pipelines run on datatrove, whose `Document` holds `text`, `id` and a free-form `metadata` dict.
TTC fields travel in `metadata` and are validated against this schema before writing; the written
Parquet files have flat columns.
