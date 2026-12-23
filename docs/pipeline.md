# Pipeline

Pipelines run on [datatrove](https://github.com/huggingface/datatrove). TTC-specific rules live in
`the_turkish_commons.core` as plain functions; `the_turkish_commons.dt` wraps them as datatrove
steps.

## Stages

Each source run has two stages (`src/the_turkish_commons/dt/stages.py`):

1. **split**: a source reader turns raw files into JSONL shards. datatrove assigns whole files to
   tasks, so a single large dump would otherwise be processed by one task. Small shards let the next
   stage run in parallel and resume at a fine granularity. Exclusions the reader decides itself
   (e.g. living persons, disambiguation pages) are marked with `mark_rejected(document, "reader",
   reason, detail)`; `ReaderRejections` drops them here with records in `rejections/reader/`. If
   the run has a copy of the page the source's license rests on, `LicenseSnapshotStamp` gives every
   kept document its SHA-256 (`provenance.md`).
2. **process**: shards go through the standard transforms, foreign-script marking, the source's
   filters, optional language identification, `SchemaValidator` and the Parquet writer. Each
   rejecting step writes its rejections to its own directory.

```
shards/ ─► ShardReader ─► fix_mojibake ─► normalize ─► mask_pii ─► script ─► filters … ─► language ─► validate ─► Parquet
                                                                                │             │           │
                                                                                ▼             ▼           ▼
                                                                       rejections/<step>/  …/language/  …/validate/
```

### Standard transforms

These always run first, in this order, and cannot be turned off: the schema requires NFC text and
the content policy requires PII masking in every subset.

| Step | What it does (`the_turkish_commons.core`) |
|---|---|
| `fix_mojibake` | Repairs UTF-8 text decoded with the wrong code page (via ftfy's encoding fixer, which changes nothing else), then Turkish Latin-5 text read as Latin-1 (`þ ð ý` → `ş ğ ı`), conservatively |
| `normalize` | Line breaks to `\n`, removes invisible characters (controls, soft hyphen, zero-width space, bidi controls, BOM), non-standard spaces to U+0020, NFC, trailing spaces, at most one blank line in a row. No lowercasing; indentation and punctuation are kept |
| `mask_pii` | Replaces e-mail addresses, ORCID iDs (check character checked), IBANs (mod-97 checked), TC identity numbers (checksum checked) and Turkish phone numbers with `<EMAIL>`, `<ORCID>`, `<IBAN>`, `<TCKN>`, `<PHONE>`, and records the counts in `pii_redactions` |

### Foreign-script marking

The `script` step (`ScriptMarker`; rules in `the_turkish_commons.core.script`) runs right after the
transforms on every document. It never changes the text and never drops a document. It counts
letters by Unicode script (digits, punctuation, symbols and combining marks are not letters; IPA
marks such as `ˈ` and `ː` are Common script, so they are not counted) and records:

- `non_latin_ratio`: the share of letters that are not Latin script;
- the `non_latin_paragraph` quality flag, if a paragraph (text between blank lines) has at least
  `min_paragraph_letters` letters (default 20) and more than `paragraph_threshold` of them
  (default 0.30) are not Latin.

Short inline spans, such as a name in Cyrillic or a Greek letter in a formula, are left alone. The
default threshold is provisional and is to be set from a labelled sample before the first release.

### Filters

Source-specific and quality filters are passed to `build_process_stage` as `(step, rule)` pairs. They
run after the transforms and before language identification, so that cheaper and more specific
filters give the rejection reason. Available rules:

- `AsciiTurkishRule` (`the_turkish_commons.core.ascii_turkish`): rejects Turkish written without
  Turkish letters (`ascii_turkish`). Its thresholds are provisional.

A filter step can run in flag mode (`flag_steps` in `build_process_stage`, `SourceSpec.flag_steps`
for `ttc run`): instead of dropping a document, it adds the reason to `quality_flags`. This is for
rules whose thresholds still have to be tuned: the flagged documents stay in the output, where they
can be counted and reviewed.

Step names `fix_mojibake`, `normalize`, `mask_pii`, `script`, `reader`, `language` and `validate`
are reserved.

### Language identification

With `LanguageSettings` (identifier, accepted languages, minimum score, mode, minimum prose length), the `language` step
stores the prediction in `lang` / `lang_score`. Documents in other languages get the reason
`wrong_language`, and documents with low scores get `low_language_score`. In `drop` mode these
documents are rejected; in `flag` mode they are kept with the reason in `quality_flags`. Documents
whose prose is shorter than `min_chars` are identified but neither flagged nor dropped. Labels are
ISO 639-3 plus script, e.g. `tur_Latn`. The step also stores the probability of Turkish in
`lid_score`, whatever the predicted language is; if the identifier reports only the most likely
language, `lid_score` is known only when that language is Turkish. `ttc run` uses GlotLID when the
configuration has a `[language]` table (see `language.md`); without one, `lang`, `lang_score` and
`lid_score` stay null.

## Running a source: `ttc run`

`ttc run CONFIG.toml` prepares a source's inputs and runs both stages; `ttc sources` lists the
sources that can be run. Exit codes: 0 success, 1 run error, 2 invalid configuration or usage.

```toml
source = "jsonl"             # a name listed by `ttc sources`
snapshot = "2026-12-01"      # the source's own date or version
run_id = "2026-12-14-a"
version = "v0.1-dev"         # processed dataset version
data_dir = "data"            # relative to this file; default "data"
license_snapshot = "license.html"  # required by sources whose license rests on a web page

[run]
tasks = 4                    # fixed for the life of a run
workers = 2                  # may differ when resuming; `--workers` overrides it

[download]
min_interval = 1.0           # seconds between requests to the same host
timeout = 60
retries = 3
respect_robots = true

[[inputs]]
url = "https://example.org/dumps/docs.jsonl.gz"
sha256 = "<hex digest>"      # or md5; verified before the file is used

[[inputs]]
path = "local/more.jsonl.gz" # a local file, copied into the raw directory
filename = "more.jsonl.gz"   # optional; defaults to the URL's or path's last segment

[source_options]
source_id = "example_docs"

[language]                   # optional: language identification (see language.md)
model = "models/glotlid/model_v4.bin"   # relative to this file
sha256 = "<hex digest>"      # checked before the run starts
languages = ["tur_Latn"]     # default
min_score = 0.5              # default 0.0
mode = "flag"                # "flag" (default) keeps documents and adds a quality flag; "drop"
min_chars = 40               # default 40: shorter prose is identified but not judged
```

Unknown keys are errors, so a typo cannot silently fall back to a default.

**Inputs.** Each input is stored as `data/raw/<source>/<snapshot>/<filename>`. Downloads
(`the_turkish_commons.download`) are written to `<filename>.part` and renamed only after the length
and checksum check out; an interrupted download resumes with an HTTP range request. Requests carry
the User-Agent `TTC/<version> (+<repository URL>)`, are spaced by `min_interval` per host, are
retried with exponential backoff on server errors, and honour `robots.txt` (a missing file allows
everything, an unreachable one disallows everything). Some sites ask for contact details in the
User-Agent: set the `TTC_CONTACT` environment variable to append them. A raw file that already
exists is checked against its checksum and never replaced.

**Side inputs.** A source can declare some inputs as side data rather than documents (for the
Wikipedia source, the Wikidata list of humans and its record). They are stored, checked and
recorded in the manifests like other inputs, but they are not given to the reader as files to
read. Every side input named in `source_options` must be among the inputs.

**License page copy.** Sources whose license rests on a web page (Wikipedia, Wiktionary,
Wikibooks, Tatoeba, mevzuat) need a dated copy of that page, made with `ttc license-snapshot`:
`license_snapshot` names the copy, and the copy and its record `<name>.json` must both be inputs;
they are side inputs. The run checks the copy against its record and the source's page before the
split stage. Sources without such a page (Wikisource, `jsonl`) refuse the key. See
`provenance.md`.

**Sources.** `jsonl` reads documents that already carry their metadata; `wikipedia` reads Turkish
Wikipedia from a CirrusSearch dump (see `wikipedia.md` and `configs/wikipedia_tr.toml`); `tatoeba`
reads Turkish Tatoeba sentences (see `tatoeba.md` and `configs/tatoeba_tur.toml`); `mevzuat` reads
group A legislation collected from mevzuat.gov.tr (see `mevzuat.md` and `configs/mevzuat.toml`);
`wiktionary` reads Turkish Wiktionary entries from a CirrusSearch dump (see `wiktionary.md` and
`configs/wiktionary_tr.toml`); `wikibooks` reads Turkish Wikibooks pages from a CirrusSearch dump
(see `wikibooks.md` and `configs/wikibooks_tr.toml`); `wikisource` reads the reviewed public-domain
works of Turkish Wikisource from a CirrusSearch dump (see `wikisource.md` and
`configs/wikisource_tr.toml`).

**Snapshot.** Readers get the run's `snapshot`. A source whose files carry their own date (such as
the Wikipedia dump name) may use that instead.

**Output guard.** A new run stops before doing anything if `data/interim/<source>/<run_id>/`
already exists, or if `data/processed/<version>/` already holds output for the same `source_id`
(a `<subset>/<source_id>/` folder with Parquet files).
`ttc run CONFIG --resume` continues an interrupted run instead; the stage manifests then refuse any
change of configuration, code or inputs (see below).

## Run layout

```
data/raw/<source>/<snapshot>/        raw inputs, never modified once complete
data/interim/<source>/<run_id>/
├── inputs.txt                       the run's input file names (what the reader reads)
├── run.json                         source, source_id, snapshot, version, code version
├── shards/                          split stage output
├── rejections/<step>/               rejection records (no text)
├── logs/<stage>/                    datatrove logs, per-task stats, completion markers
├── manifest.<stage>.json            run identity, config, code version, input hashes
└── report.<stage>.json              stats merged over all tasks
data/processed/<version>/<subset>/<source_id>/   Parquet files: <counter>_<rank>.parquet
data/release/<name>/                 `ttc release` output, same layout (see release.md)
```

The processed layout is `<subset>/<source_id>/` (decision F2-14; `the_turkish_commons.layout`). The
document's license decides the subset folder (`core.licenses`, through `SchemaValidator`) and its
`source_id` the folder below it, so one source can be read or downloaded alone without crossing a
license boundary. A source with documents under two licenses (Tatoeba's CC BY 2.0 FR and CC0
sentences) has a folder in each subset. There are no other folder levels: document type, snapshot
and flags are columns. Folder names are plain (`wikipedia_tr`, not `source_id=wikipedia_tr`), and
every row keeps its `source_id`: DuckDB reads `key=value` folders as columns and would show the
folder's value in place of the row's.

`source_id` is fixed from v0.1 on: it is part of every document ID (`core.ids.document_id`), so
renaming a source would change all its IDs and break the takedown block list and comparisons
between versions. A new source takes `_tr` when its site has an edition per language
(`wikipedia_tr`) and no suffix when it is a single site (`mevzuat`, `tatoeba`).

## Resuming

`run_stage` can be called again after an interruption:

- datatrove skips tasks that have a completion marker and reruns the others from the start of
  their input. Writers open their files in write mode, so a rerun task replaces its partial output.
- Before running, `run_stage` compares the stage's settings, code version and input hashes with the
  recorded manifest and refuses to resume if anything changed (`ManifestMismatchError`). In
  particular, the number of tasks determines how shards are assigned to tasks and must not change.
  Start a new run ID instead.
- datatrove's own `stats.json` only covers the tasks run by the latest launch.
  `report.<stage>.json` merges the per-task stats of every completed task.

## Rejections and stats

- A filter returns a `Decision`. Rejections are counted as `dropped_<reason>` in the step's stats
  and written as rejection records (see `schema.md`). In flag mode they are counted as `flagged`
  and `flagged_<reason>` instead, and nothing is written to `rejections/`.
- `ScriptMarker` counts documents with any non-Latin letter (`has_non_latin`), flagged documents
  (`non_latin_paragraph`) and flagged paragraphs (`non_latin_paragraphs`).
- A transform returns a `Transformed`; each kind of change is counted under its label (e.g.
  `email`, `nfc`) and `changed` counts modified documents.
- `SchemaValidator` also counts each failed check as `invalid_<field>_<code>`.
- `ShardReader` fails the task on a malformed shard line instead of skipping it, because a silently
  skipped line would leave no rejection record.

## Known limitations

- To replace a source's output in a version directory, remove its files first (or use a new
  version): the output guard refuses to mix two runs of the same `source_id`.
