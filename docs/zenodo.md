# Zenodo publications (v0.2.4, v0.2.5, v0.2.6)

Open-access Turkish publications deposited on [Zenodo](https://zenodo.org), read from each
record's own PDF. The records come from reviewed lists; the capture and the reader apply every
gate, so listing a record does not accept it. Each list is a source of its own, because an
additive release adds only sources that its parent does not have (`release.md`):

| Source ID | List | Release |
|---|---|---|
| `zenodo_tr` | `configs/zenodo-records-v0.2.4.txt`: the 56 Zenodo publications of the ttc-1000 source list ([source-audit-v0.2.4.md](source-audit-v0.2.4.md)) | v0.2.4 |
| `zenodo_tr_2` | `configs/zenodo-records-v0.2.5.txt`: the TTC-ready Zenodo publications of the ttc-policy source list ([source-audit-v0.2.5.md](source-audit-v0.2.5.md)) | v0.2.5 |
| `zenodo_tr_3` | `configs/zenodo-records-v0.2.6.txt`: the TTC-ready Zenodo publications of the ttc-v026 source list ([source-audit-v0.2.6.md](source-audit-v0.2.6.md)) | v0.2.6 |

A run names its source with the `source_id` option (`zenodo_tr` when it names none).
Code: `sources.zenodo` (capture and reader), `core.zenodo` (record facts and gates), `core.pdf`.

## License

Each document carries the license of its own record, as Zenodo states it in the record's metadata
(`metadata.rights`). TTC takes CC0 1.0, CC BY 3.0 and 4.0, and CC BY-SA 3.0 and 4.0; a record with
any other rights entry, with none, or with more than one is rejected (`license`). The license goes
with the record's creators: the PDF must not contradict it. A PDF that carries another license, an
NC or ND term, or "all rights reserved" / "tüm hakları saklıdır" is rejected
(`pdf_license_conflict`, `pdf.md`), which is where most books on Zenodo fail: they are deposited
under CC BY with a publisher's copyright page inside.

`zenodo_tr_2` and `zenodo_tr_3` apply the content policy's rule for conflicting license signals
([content-policy.md](content-policy.md)): when a CC BY 4.0 record's PDF states CC BY-SA 4.0, and
nothing in it states a license that TTC does not accept or "all rights reserved", the document
carries CC BY-SA 4.0 and goes to the `cc_by_sa` subset. Any other disagreement still rejects the
document. `zenodo_tr` was built without the rule and keeps it so: such a PDF is rejected there.

The record page (`https://zenodo.org/records/ID`) is each document's `license_evidence`. The
record's JSON export, as served, is kept in the capture, and its SHA-256 is the document's
`license_snapshot_sha256`; no separate license page is copied.

## Capture

```
uv run ttc zenodo-capture RECORDS ROBOTS OUTPUT_DIR --fetch-date YYYY-MM-DD [--resume] [--limit N]
```

`RECORDS` lists one record ID per line. A tab and a file name may follow the ID, to name the PDF of
a record that has several; blank lines and lines starting with `#` are skipped, and an ID listed
twice is an error. The list can grow to any size: the capture keeps one request at a time and
`--resume` continues it.

1. The pinned robots.txt (`ROBOTS_SHA256`, reviewed 2026-12-28) must be the one given; otherwise
   nothing is requested. Zenodo's robots.txt closes `/api`, `/search` and record previews to every
   crawler and sets `Crawl-delay: 10`, so the capture does not use the REST API. Every request is
   checked against the robots.txt for TTC and for every AI-training crawler, and requests go one
   at a time, at least 10 seconds apart, from the TTC user agent.
2. For each record, the metadata is fetched from `/records/ID/export/json` and the record gates
   run. Each decision is written to `records.jsonl`.
3. For a record that passes, its PDF is fetched from `/records/ID/files/KEY?download=1`. The record
   and the PDF go into `articles.jsonl.gz`, one gzip member per record; the PDF fields are empty
   for a record that failed a gate.
4. A 401, 403 or 429 answer, or a bot-check page, stops the capture (`blocked.json`, exit code 3).
   Nothing is retried around a block. Server errors (5xx) and timeouts are retried three times.

At 10 seconds a request, a record that passes takes about 20 seconds, so 1,000 records take a
little over five hours.

## Gates

The reader re-applies every gate.

- **Record:** the export must be the listed record (`record_id_mismatch`), public with open files
  (`not_open`).
- **Type:** the resource type must be a publication: article, preprint, book, book section,
  conference paper or proceedings, report, technical note, working paper, deliverable or thesis
  (`resource_type`). Zenodo's ID for a thesis is `publication-dissertation`; v0.2.5 rejected its
  12 theses for want of that ID, which later lists take. Datasets, software, posters, presentations, proposals and "other" are out.
- **License:** above (`license`, `pdf_license_conflict`).
- **Language:** when the record gives languages, Turkish (`tur`) must be among them (`language`);
  the language identification step still runs on the text.
- **Attribution:** the record must name its creators (`author_attribution_missing`). Each
  document's `attribution` is "Creators; Title, DOI link (or the record page)".
- **File:** the record must hold exactly one PDF, or name it in the list (`pdf_missing`,
  `several_pdfs`); the PDF read must be the one at the record's own file address.
- **Review:** records left out by review are listed in `REVIEWED_OUT` with the reason
  (`reviewed_out`).
- **PDF:** `pdf.md`: `not_pdf`, `too_large`, `too_many_pages` (over 300 pages), `timeout`,
  `unreadable`, `no_text_layer`, `pdf_license_conflict`, `ai_generated`, `garbled_text`, and
  `too_short` (under 1,500 characters of body text).

The web quality filters of the Common Crawl sources run after the reader, and the FineWeb and
Gopher quality flags are recorded.

Each kept document has the PDF's SHA-256 as `content_sha256`, the record's title, and a `doc_type`
from its resource type: `research_article`, `preprint`, `book`, `book_section`, `proceedings`,
`report` or `thesis`.

## Runs

`configs/zenodo_tr.toml` (`zenodo_tr`), `configs/zenodo_tr_2.toml` (`zenodo_tr_2`) and
`configs/zenodo_tr_3.toml` (`zenodo_tr_3`) run the source on a capture; the robots.txt copy goes in
`data/robots/`. `scripts/prepare-v024.py`, `scripts/prepare-v025.py` and `scripts/prepare-v026.py`
fetch robots.txt, check it against the reviewed copy, capture the listed records and run the
source as part of the v0.2.4, v0.2.5 and v0.2.6 candidates.
