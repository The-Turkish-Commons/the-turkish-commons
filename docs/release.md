# Releases

`ttc release` turns the processed documents of one version into a release: the directory that is
published on Hugging Face as **Turco Corpus**, the dataset
[`the-turkish-commons/turco-corpus`](https://huggingface.co/datasets/the-turkish-commons/turco-corpus).
It is the third step of the phase 2 plan, after `split` and `process`. Before a release, read the
review samples of each source (`review.md`).

```
uv run ttc release data/processed/v0.1-dev data/release/v0.1 --name v0.1
```

## What it does

1. **Title headings.** A document with a title gets `# <title>` and a blank line before its text
   (`core.release.titled_text`). A text whose first line or lines are the title gets none, so the
   title is not repeated; legislation opens with its title, sometimes over several lines. A text
   that only starts with the title's words, such as "Ankara, Türkiye'nin başkentidir.", still gets
   the heading.
2. **Exact deduplication** (decision F2-4). Texts that are exactly the same after the heading are
   kept once. The kept copy is the one with the strongest rights basis (official text, then public
   domain, then open license), then the one with the smallest document ID. The other copies are
   left out and recorded in `rejections/exact_duplicate.jsonl.gz`, with the kept copy's ID as the
   detail and never with the text.

The headings come first, so that dictionary entries with the same definition but different
headwords stay. On the v0.1 test outputs, Wiktionary has 42,277 entries whose text, without the
title, repeats another's ("Bir soyadı." alone 1,766 times); with the headings, none.

## Output

```
data/release/<name>/
  <subset>/<file>.parquet               the kept documents, same file names and schema as processed
  rejections/exact_duplicate.jsonl.gz   the copies left out
  release.json                          inputs and outputs with SHA-256, counts per subset and source,
                                        documents per quality flag and source
  README.md                             the dataset card
```

The release is written to `<name>.partial` and renamed when it is complete. An existing output
directory or `.partial` directory is never overwritten.

## Publishing

Upload the release directory to the root of the dataset repository with the Hugging Face CLI, after
`hf auth login` with a token that can write to the `the-turkish-commons` organization:

```
hf upload the-turkish-commons/turco-corpus data/release/v0.1 . --repo-type dataset
```

The card (`README.md`) gives the dataset the display name Turco Corpus and one configuration per
subset, so the Hub's viewer shows each license's documents separately.

The dataset card (`the_turkish_commons.card`) has YAML metadata with one configuration per subset
(`config_name`, `data_files`), then the subsets and sources with their counts, the fields, the
processing, known limitations per source, license obligations and the takedown process. Facts about
each source are kept in `card.SOURCES`; a new source needs an entry there.

## Measurements (2026-12-15)

The release of the v0.1 test outputs in the workspace covered Wikipedia, Wiktionary and Tatoeba:
1,885,004 documents in, 1,884,988 out. The 16 copies left out are Tatoeba sentences. It took 3 min
and at most 1.3 GB of memory.
