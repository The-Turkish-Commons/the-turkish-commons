# Releases

`ttc release` turns the processed documents of one version into a release: the directory that is
published on Hugging Face. It is the third step of the phase 2 plan, after `split` and `process`.
Before a release, read the review samples of each source (`review.md`).

```
uv run ttc release data/processed/v0.1-dev data/release/v0.1 --name v0.1
```

## What it does

1. **Schema and places.** Every processed file must have the schema this code writes
   (`ttc_schema_version`, `schema.md`), so that a release holds one schema version; files written
   by older code are released with that code. The files must be in the layout
   `<subset>/<source_id>/<file>.parquet` (`pipeline.md`); a file anywhere else, such as
   `<subset>/<counter>_<source_id>_<rank>.parquet` from before decision F2-14, or an unknown subset
   stops the release. Every document must be in the folder of its `source_id`, under the subset of
   its license; otherwise the release stops, naming the file and the document, before it writes
   anything.
2. **Title headings.** A document with a title gets `# <title>` and a blank line before its text
   (`core.release.titled_text`). A text whose first line or lines are the title gets none, so the
   title is not repeated; legislation opens with its title, sometimes over several lines. A text
   that only starts with the title's words, such as "Ankara, Türkiye'nin başkentidir.", still gets
   the heading.
3. **Exact deduplication** (decision F2-4). Texts that are exactly the same after the heading are
   kept once. The kept copy is the one with the strongest rights basis (official text, then public
   domain, then open license), then the one with the smallest document ID. The other copies are
   left out and recorded in `rejections/exact_duplicate.jsonl.gz`, with the kept copy's ID as the
   detail and never with the text. A file left with no document is not written.
4. **Near-duplicates** (phase 3 plan §8, F3-9; `core.minhash`). Every kept text of at least 50
   words gets a MinHash signature with FineWeb's settings: word 5-grams (lowercase `\w+` runs, so
   punctuation and spacing do not matter), 112 hashes in 14 bands of 8. Texts that share a band
   are clustered. In a cluster the kept copy is the one with the strongest rights basis, then
   one from outside the web (a dump or a repository is a stronger origin), then the smallest
   ID; the others are recorded in `rejections/near_duplicate.jsonl.gz` with the kept copy's ID.
   `--exempt SOURCE_ID` keeps a source's near-duplicates within itself, for sources whose
   documents share a template (plan §8.1); against other sources it is still checked. A source
   that loses more than 10% of its documents gets its first 20 clusters listed under
   `near_duplicates.review` in `release.json`, to be read before publishing. `--no-near-duplicates`
   skips the step.
5. **Negative index** (plan §8.3, F3-10). `--negative-index` names a file made by
   `ttc negative-index OUTPUT LABEL=PATH ...` from texts that v0.1 left out on purpose (living
   people's biographies, left-out Wikibooks, Wikiquote and Wikinews, the takedown list). It holds
   only band hashes and labels, never text, and is a private working file. A web document that
   shares a band with one of them is left out as `matches_excluded_text`, with the label as the
   detail.

The headings come first, so that dictionary entries with the same definition but different
headwords stay. On the v0.1 test outputs, Wiktionary has 42,277 entries whose text, without the
title, repeats another's ("Bir soyadı." alone 1,766 times); with the headings, none.

## Output

```
data/release/<name>/
  <subset>/<source_id>/<file>.parquet   the kept documents, same paths and schema as processed
  rejections/exact_duplicate.jsonl.gz   the copies left out
  rejections/near_duplicate.jsonl.gz    the near-duplicates left out
  rejections/matches_excluded_text.jsonl.gz   web pages that match the negative index
  release.json                          inputs and outputs with SHA-256, counts per subset and source,
                                        the snapshots of each source's kept documents, documents per
                                        quality flag and source
  README.md                             the dataset card
```

The release is written to `<name>.partial` and renamed when it is complete. An existing output
directory or `.partial` directory is never overwritten.

The dataset card (`the_turkish_commons.card`) has YAML metadata with one configuration per subset
that has documents (`config_name`, `data_files: <subset>/*/*.parquet`); there is no default
configuration and no configuration per source, so no configuration crosses a license boundary. Then
come the subsets and sources with their counts and snapshots, how to load a configuration, one
source (`data_dir="<subset>/<source_id>"`) or several configurations (a `data_files` list), the
fields, the processing, known limitations per source, license obligations, the takedown process and
a BibTeX entry for the release (no DOI: one is only minted by a decision of the project owner). Facts about
each source are kept in `card.SOURCES`; a new source needs an entry there, with the ID of its
license (`license_id`). CC licenses ask that a copy or the address of the license go with the
documents, so the card links the legal text of every open license, in the sources table and once
more under "Licenses and attribution". The addresses come from the license allow-list
(`LicenseRule.license_url` in `core.licenses`); an open license cannot be added there without one.

## Publishing

A release is uploaded to [the-turkish-commons/the-turkish-commons](https://huggingface.co/datasets/the-turkish-commons/the-turkish-commons)
as a full replacement of its data files: a Parquet file that is not in the release must not stay
in the repository, because a configuration's `data_files` pattern would still read it.

```
hf upload the-turkish-commons/the-turkish-commons data/release/<name> . --repo-type dataset \
  --delete "*.parquet" --commit-message "Release <name>"
```

`--delete "*.parquet"` removes every Parquet file of the repository that the upload does not
replace; the pattern also matches files in folders. The upload replaces `README.md`,
`release.json` and `rejections/`, and files kept apart from releases, such as license evidence
under `provenance/` (decision F2-13), are not touched. `--delete "*"` would remove those too.
After the first upload in a new layout, load each configuration and one source with `data_dir`
from the Hub.

The records of the runs behind the release go to `provenance/<name>/`: gather them with
`ttc provenance` and upload the folder as `provenance.md` describes. The card points to them.
The raw inputs of those runs go to the private repository (`provenance.md`, "Raw inputs").

## Measurements (2026-12-15)

The release of the v0.1 test outputs in the workspace covered Wikipedia, Wiktionary and Tatoeba:
1,885,004 documents in, 1,884,988 out. The 16 copies left out are Tatoeba sentences. It took 3 min
and at most 1.3 GB of memory.
