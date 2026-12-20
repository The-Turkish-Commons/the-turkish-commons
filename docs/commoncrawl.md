# Common Crawl access

TTC takes web pages from Common Crawl's archive only, never from the sites themselves: the crawl is
both the source and the dated copy of each page (`content-policy.md`, web pages). This page covers
how the archive is read; the web source that builds documents from it comes later (phase 3 plan,
PR 15).

All requests go to `https://data.commoncrawl.org/` (`the_turkish_commons.commoncrawl`).

## Being polite

Common Crawl serves its data from Amazon S3 through CloudFront and can take only a limited number
of requests per second from all its users together. `CommonCrawlClient`:

- sends the User-Agent `TTC/<version> (+<repository URL>)` (`TTC_CONTACT` appends contact
  details, as for other downloads);
- runs at most 4 requests at a time and starts at most 10 requests per second, over all threads;
- retries `403`, `429`, `5xx`, cut-off transfers and connection failures up to 8 times with
  exponential backoff (2, 4, 8, … seconds, at most 120), or longer when the answer says
  `Retry-After`. After a `403`, `429` or `503 Slow Down`, every request waits, not only the one
  that got it. Every file of the archive is public, so a `403` is a passing refusal: during the
  phase 3 pilot, 27 records of one minute got it and all of them could be fetched again later;
- asks for byte ranges and checks that the answer is the range asked for (status 206 and a matching
  `Content-Range`). A server that sends the whole file instead is an error, so a file of a
  gigabyte or more is never downloaded by mistake;
- refuses paths that are not plain paths in the archive (absolute URLs, `..`), so that a path read
  from an index cannot point it elsewhere.

## Measuring an index: `ttc cc-footers`

```
uv run ttc cc-footers CC-MAIN-2026-51 data/cc/CC-MAIN-2026-51/footers.json
```

reads only the Parquet footers of the crawl's URL index (subset `warc` unless `--subset` says
otherwise; `--limit N` reads the first N files) and writes the number of files, bytes, rows and row
groups, the compressed and uncompressed bytes of each column, and the bytes the Turkish scan has to
read at most (`scan_bytes`). The file list comes from `crawl-data/<crawl>/cc-index-table.paths.gz`.

## Scanning the index for Turkish pages: `ttc cc-index`

```
uv run ttc cc-index CC-MAIN-2026-51 data/cc/CC-MAIN-2026-51/index [--workers 4] [--time-budget 3000]
```

scans every file of the crawl's `warc` subset and keeps the rows of the pilot's universe (phase 3
plan §5.2):

- `fetch_status` 200;
- `content_mime_detected` `text/html` or `application/xhtml+xml`;
- Turkish (`tur`) first in `content_languages` (the languages CLD2 found, most of the page first).

For each row group it reads the three filter columns, and the location columns only if the row
group has universe rows. Columns it does not need are never transferred; in particular
`warc_record_id` (16 bytes a row, about a sixth of each file) is not read: a record's own
`WARC-Record-ID` is read, and so checked, when the record is fetched.

Output, one pair of files per index file, so that the scan resumes file by file:

```
scan.json              the scan's definition (crawl, subset, universe, columns, index files)
part-NNNNN.parquet     the universe rows of index file part-NNNNN
part-NNNNN.json        its counts, bytes and requests, time and the Parquet file's SHA-256
summary.json           written once every file is done: the counts added up, and the code
                       versions the files' records name
domains.parquet        pages, WARC bytes and truncated pages per registered domain
```

| Column | Notes |
|---|---|
| `url_surtkey` | Common Crawl's canonical URL key (SURT) |
| `url` | The URL fetched |
| `url_host_registered_domain` | Registered domain (public suffix + 1), null for IP addresses |
| `content_languages` | As in the index, e.g. `tur` or `tur,eng` |
| `content_truncated` | Why the crawler truncated the payload (`length`, `time`, `disconnect`), or null |
| `warc_filename`, `warc_record_offset`, `warc_record_length` | Where the record is (int64 here; int32 in the index) |
| `index_row` | The row's position in its index file |

Counts in `part-NNNNN.json` and `summary.json`:

| Count | Rows |
|---|---|
| `rows` | All rows of the file |
| `html_ok` | Status 200 and an HTML type |
| `turkish_primary` | `html_ok` and Turkish first: the universe |
| `turkish_secondary` | `html_ok` and Turkish second or third; counted, not kept |
| `turkish_primary_not_html_ok` | Turkish first but not `html_ok` |
| `turkish_primary_truncated` | Universe rows with `content_truncated` set |

Each run of the command takes the code's version (`pipeline_version`, the git commit) once, when it
starts, and writes it into the records of the files it scans: the working tree may change while a
long scan runs. A file is done when its `.json` record exists; the Parquet file is checked against the SHA-256 in
the record before it is trusted, and a stale `.partial` file is removed. Running the command again
continues with the files not yet done. It refuses a directory that holds a scan of another crawl,
subset, universe or file list. `--limit N` scans at most N more files; `--time-budget S` starts no
new file after S seconds, so that a long scan can run in parts of bounded length (the workspaces
where runs happen stop work that outlives a session).

Scan outputs are working data: they are never committed, and they can be made again from the
archive at any time.

## The pilot's sample: `ttc cc-sample` and `ttc cc-measure`

```
uv run ttc cc-sample data/cc/CC-MAIN-2026-51/index data/cc/CC-MAIN-2026-51/sample [--size 100000]
uv run ttc cc-measure data/cc/CC-MAIN-2026-51/sample data/cc/CC-MAIN-2026-51/measure [--time-budget 3000]
```

`cc-sample` draws a simple random sample without replacement from the universe rows of a finished
scan (phase 3 plan §5.2, decision F3-1). The seed is the SHA-256 of the crawl's ID; a row's place
is the SHA-256 of the seed, the WARC file name and the record's offset, joined by U+001F; the rows
with the smallest values are taken. The same scan and size always give the same sample. The
sampling unit is the index row (a WARC record), so a URL fetched twice in a crawl has two chances.
It writes `sample.parquet` (the scan's columns plus `sample_rank`, `sample_key` and `index_part`,
in sample order) and `sample.json` (crawl, seed, size, universe, SHA-256 of the scan's summary and
of the sample).

`cc-measure` fetches each sampled record, checks its digests, decodes the page and runs the
detectors of `web-signals.md`. It writes, in chunks of 1,000 rows, `measure-NNNNN.parquet` and
its record `measure-NNNNN.json`, and resumes chunk by chunk; `--time-budget` starts no new chunk
once it has run out. The table holds no page text:

| Column | Notes |
|---|---|
| `sample_rank`, `url`, `url_surtkey`, `url_host_registered_domain`, `warc_filename`, `warc_record_offset`, `warc_record_length`, `content_truncated` | From the sample |
| `error` | Why the record could not be fetched or read, or null |
| `record_id`, `warc_date`, `digest_problems` | From the WARC record |
| `http_status`, `content_type`, `payload_bytes`, `payload_sha256`, `charset` | The HTTP response and how it was decoded |
| `parse_error`, `html_lang`, `generator`, `og_type`, `has_title`, `text_chars`, `main_chars` | Page facts (the title itself is not kept) |
| `marks` | Every license mark: kind, license label, family, version, port, position, source |
| `licenses`, `link_licenses`, `positions` | Licenses named by any mark; by links, badges and metadata only; where the marks are |
| `other_license_links` | `rel="license"` links that are not Creative Commons deeds |
| `robots_meta`, `opt_outs`, `tdm_policy` | Robots meta directives, page-level AI opt-out signals, the TDM policy address |
| `schema_types`, `news_signals`, `news_sections`, `agency_credit` | schema.org types and the news signals that fired |
| `broad_terms` | Which broad license words the text contains, for estimating missed marks |

The measurement refuses to continue in a directory measured with another version of the code's
measurement, another chunk size or another sample. A record that cannot be fetched or read is kept
with its `error`; `ttc cc-measure SAMPLE OUTPUT --retry-errors` measures those rows again and
rewrites their chunks, whose records then count the rows retried and name the code that retried
them.

## Fetching a record: `ttc cc-record`

```
uv run ttc cc-record crawl-data/CC-MAIN-2026-51/segments/…/warc/….warc.gz 299428256 38486
```

fetches one record with a range request and prints its WARC headers, its HTTP status and headers,
the payload's size and SHA-256, and the result of the digest checks, but not its content.

Each record of a Common Crawl WARC file is a gzip member of its own. `core.warc` reads exactly one
member, refuses anything else (a second member, a member cut short, a record without the empty
line that ends it, more than 32 MiB once decompressed), and checks the `WARC-Block-Digest` and
`WARC-Payload-Digest` the record declares (SHA-1 in base 32 as Common Crawl writes them; SHA-256
and hexadecimal values are understood too). Common Crawl stores the payload after undoing transfer
and content encodings and rewrites `Content-Length` to match (the original values are kept as
`X-Crawler-*` headers); the payload digest is over the payload as stored. A record whose digests do
not match is reported, not retried: the web source will reject it as `digest_mismatch`.

## Domain reviews: `configs/commoncrawl_domains.toml` and `ttc cc-domains`

TTC takes a web page only from a registered domain that was reviewed and approved (phase 3 plan
§5.6, §6; `content-policy.md`, web pages). Each review is a record in
`configs/commoncrawl_domains.toml`:

- **What was decided:** `decision` (`accept`, `reject` or `pending`), Claude's `recommendation`
  (`accept`, `reject` or `suspicious`) and, for a rejection, a `reason`: `news_publisher`,
  `ugc_platform`, `mirror`, `covered_elsewhere`, `license_scope`, `license_not_allowed`,
  `machine_generated`, `ai_opt_out` or `personal_data`.
- **Scope:** the `domain` (Common Crawl's `url_host_registered_domain`), and optionally `hosts`,
  `include_paths` and `exclude_paths` (path prefixes). Empty means the whole domain.
- **Evidence, from the crawl only:** `license_evidence` and `owner_evidence` (URL, WARC file,
  offset, length, payload SHA-256, and for a license statement its position on the page) and
  `robots` (the crawl's robots.txt for each host: status, WARC location, SHA-256, AI crawlers it
  blocks, content signals). No request goes to the site.
- **License and credit:** `license` (an ID on the allow-list in `core/licenses.py`), `owner` and
  `attribution` as the site itself gives them.
- **Dates:** `crawl` (the crawl the evidence comes from), `reviewed` (Claude's file) and
  `approved` (the user's decision).

`core/domains.py` checks the records. An `accept` needs the approval date, an allowed open
license, at least one located license statement, the owner and attribution line, and robots.txt
results with no AI opt-out (plan §7.6). A `reject` needs a reason. A `pending` record has no
approval date and lets nothing in. A `suspicious` recommendation is accepted only by an explicit
user decision, like any other. A domain appears once.

`DomainReviews.allows(url, crawl)` returns the accepted record that covers a page, or None. An
approval covers crawls from 12 months before to 12 months after the review date (the crawl's
date is the Monday of the ISO week in its ID). Each page must still carry the license mark
itself (`content-policy.md`); that check belongs to the web source (plan PR 15).

```
uv run ttc cc-domains                          # check the file and print a summary
uv run ttc cc-domains --export domains.json    # write every record as JSON
```

The JSON export (`format = "ttc-domain-reviews/1"`) is meant as a side input of the Common Crawl
run, so that the reviews behind a release are published with its provenance records
(`provenance.md`). Records hold no page text.
