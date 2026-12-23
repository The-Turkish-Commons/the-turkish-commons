# Directly sourced licensed web pages

The `open_web_*` adapters are for the five approved sources listed below. They read a compressed
JSONL page bundle, not a site's API or bulk export. `ttc open-web-capture` fetches only an explicit
URL list, one request at a time, with the source's pinned robots snapshot and minimum interval.
The page reader then checks the raw response again, including its exact CC license mark, AI opt-out
headers and metadata, and robots rules. The capture file's SHA-256 is recorded in the run manifest.

| Source | Source ID | License | Minimum interval | Page scope |
|---|---|---|---:|---|
| Zemin | `zemin` | CC BY 4.0 | 1 s | Research articles and research notes under `/index.php/pub/article/view/` |
| Kılavuzlar | `kilavuzlar` | CC BY-SA 4.0 | 1 s | Current guides and guide overviews under `/kilavuzlar/`; archive excluded |
| Kadıköy | `opendata_kadikoy` | CC BY 4.0 | 1 s | Dataset descriptions and portal guides; API, revisions and history excluded |
| Konya | `opendata_konya` | CC BY 4.0 | 10 s | Dataset descriptions and portal guides under `/dataset/`, `/pages/`, `/tr/dataset/`, and `/tr/pages/`; API, showcases, ratings, revisions and history excluded |
| Tuzla | `opendata_tuzla` | CC BY 4.0 | 10 s | Dataset descriptions and portal guides; API, ratings, revisions and history excluded. No documents so far (see below) |

The robots snapshot SHA-256 is pinned in `sources/open_web.py`. A changed file fails closed and
requires a reviewed code change. The reader rejects any source path closed to `TTC`, any path
closed to an AI-training crawler, any `Content-Signal: ai-train=no` or `Content-Usage: train-ai=n`,
and any page-level `noai` or `tdm-reservation: 1`. It also applies the common text repair, PII
masking, script marker, language-identification and FineWeb/Gopher quality steps. The FineWeb and
Gopher quality checks are retained as flags; Gopher repetition is a drop rule.

## Capture input

First prepare a URL list from the source's public sitemap or manually reviewed page list. It must
contain only the allowed `content_kind` labels for that source. Each line is one JSON object with
exactly these fields:

```json
{"url":"https://example.org/path/123","source_doc_id":"123","content_kind":"guide"}
```

Copy the reviewed `robots.txt` to a local file and the source license page with `ttc license-snapshot`.
Then capture the pages:

```bash
uv run ttc open-web-capture zemin data/urls/zemin.jsonl data/robots/zemin.txt \
  data/inputs/zemin-2026-12-22.jsonl.gz --fetch-date 2026-12-22
```

Each completed page is a closed gzip member in a hidden `.partial` checkpoint. If a request
fails, rerun the same command with `--resume`; it verifies the URL-list hash, source profile,
robots snapshot, fetch date and every completed URL before continuing. A changed input requires a
new output path. Temporary HTTP 429, 500, 502, 503 and 504 responses, connection errors and
timeouts are retried up to three times with backoff, while respecting the source's minimum request
interval. Other request failures stop the capture and leave the checkpoint resumable.

The `html_base64` response payload is compressed in the bundle. The adapter hashes those original
HTML bytes, extracts main text with the Common Crawl trafilatura settings, and publishes no raw
HTML. A failed capture never overwrites an existing input. Preserve the bundle, robots snapshot,
license-page copy and its `.json` record privately with the run inputs.

Zemin requires a named author from citation-author, Dublin Core creator or equivalent article
metadata. If no author can be recovered, the article is rejected so the CC BY attribution field
does not fall back to the journal alone.

## Source limits

- Zemin's article submission guidance says research articles are original. Book reviews, document
  editions, notices, replies, corrections, material quoting protected third-party works, and pages
  with participant-level personal data are outside the selected kinds. The editor's AI policy is
  about manuscript review and editorial use; it is not treated as an AI-training opt-out.
- Kılavuzlar says the guide text is CC BY-SA 4.0 and the site's code is GPL-3.0-or-later. The
  adapter removes code blocks and prose/list/table blocks containing inline code rather than
  leaving broken sentences. Standalone inline code in bounded layout containers is removed
  with the entire enclosing block. Adjacent code introductions ending in a colon are removed;
  unbounded inline code contexts fail closed. No replacement code is fabricated. Archived and unverified pages are excluded.
- Municipal datasets are not ingested as files or rows. Only human-written dataset descriptions
  and portal guidance are considered. Konya dataset descriptions are extracted only from the verified
  `kv-detail-head__d` class; missing or ambiguous fields are rejected without fallback.
  Kadıköy dataset descriptions are extracted only from the unique CKAN `notes` field,
  excluding resource-level notes, empty fields and title-only text. The 2026-12-23 capture had
  119 nonempty notes among 161 dataset pages. Preview rows, tables, navigation, duplicate page
  headings and resource filenames are excluded. Both municipal catalog sources' repetition checks use the standard top-n-gram thresholds only for n-grams that occur more
  than once: a single occurrence is not repetition. Other repetition gates and all other
  sources' quality rules are unchanged. User-submitted showcase stories are excluded. Each page still has to
  display the matching license mark.
  The capture list must not contain a blocked API, rating, revision or history path. PII masking
  covers email, phone, Turkish identity numbers and IBANs; it does not identify names or addresses.
- The portals' downloadable open data may contain structured records with different privacy or
  provider-level terms. Those files are not in scope for these adapters.

Tuzla is accepted but contributes no documents: its dataset pages show only CKAN's versionless
`cc-by` mark, not the exact CC BY 4.0 mark this reader requires. The project owner kept the rule
on 2026-12-23 (`source-audit-v0.2.1.md`, follow-up review of that date).

No adapter or configuration exists for Ulakbilge or the Daron Yöndem archive. Ulakbilge is
deferred to phase 4: its CC BY 4.0 articles (issue 98 onward) publish their full text only as PDF
galleys, which these HTML adapters do not read. The Daron Yöndem archive is rejected because of
GitHub's AI-crawler path restrictions. Both are documented in `source-audit-v0.2.1.md`.

The reader removes only observed, source-specific trailing browser-title branding for Konya,
Kadıköy, Kılavuzlar and Zemin. Genuine titles, source attribution, raw response digests and
original captures remain intact. OpenStreetMap Wiki titles are unaffected.
