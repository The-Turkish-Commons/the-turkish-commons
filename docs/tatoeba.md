# Tatoeba

Turkish sentences from [Tatoeba](https://tatoeba.org), one document per sentence, in the `cc_by`
subset (and `cc0` for sentences under CC0).

## Inputs

- The weekly per-language export `tur_sentences_detailed.tsv.bz2` from
  https://downloads.tatoeba.org/exports/per_language/tur/: sentence ID, language, text, user name,
  date added and date last modified. The export has no license column. The
  [downloads page](https://tatoeba.org/en/downloads) states that the files are released under
  CC BY 2.0 FR and that some sentences are also available under CC0 1.0.
- The license exceptions, saved by `ttc tatoeba-licenses OUTPUT.tsv`. The Tatoeba API gives each
  sentence a license: `CC BY 2.0 FR`, `CC0 1.0` or `PROBLEM` (a licensing issue). The command pages
  through the API for the Turkish sentences that are `PROBLEM` or `CC0 1.0`, saves their IDs, and
  writes a record next to the file (`.tsv.json`): the API, the language, the time, the totals the
  API reported and the SHA-256 of the file. Existing files are never overwritten, and a list whose
  length differs from the reported total is an error. Both files are side inputs of the run.

- A dated copy of the downloads page, made with `ttc license-snapshot tatoeba` (`provenance.md`):
  `license_snapshot` names it; it and its record are side inputs too. Documents carry its SHA-256
  as `license_snapshot_sha256`, and the SHA-256 of the sentence text as given in the export as
  `content_sha256`.

See `configs/tatoeba_tur.toml`; `source_options.licenses` names the exceptions file.

## Documents

- Sentences in the exceptions as `PROBLEM` are rejected (`license_issue`), without their text.
  `CC0 1.0` sentences get `license = "CC0-1.0"`. All others get
  `license = "LicenseRef-CC-BY-2.0-FR"` (CC BY 2.0 FR is not on the SPDX License List).
- `source_id = "tatoeba"`, the sentence ID as `source_doc_id`, the sentence page as `url`, the
  run's snapshot (the export date) as `snapshot`, and the date the export file was last written as
  `fetch_date`.
- `attribution` is `Tatoeba user <name>`, or `Tatoeba contributors` for sentences without an
  owner.
- Empty sentences are rejected (`empty_text`); lines in other languages are skipped and counted.
- The interim shards also keep the owner and the dates added and modified.

## Test run

On 2026-12-14, with the export of 2026-12-12 (750,554 Turkish sentences), the API listed no
Turkish sentences as `PROBLEM` or `CC0 1.0`. It reported 750,826 Turkish sentences under
CC BY 2.0 FR; the difference is the sentences added since the export. `ttc run` (one worker) wrote
all 750,554 sentences to `cc_by` in 107 seconds. The standard steps normalized 239 sentences and
masked 2 e-mail addresses. 5 sentences have the `non_latin_paragraph` flag.
