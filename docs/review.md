# Review samples

Before a release, each source gets a hand check of about 30 documents, and the provisional
thresholds of the flag-mode rules (`non_latin_paragraph`, `ascii_turkish`, `low_language_score`,
...) are set from the documents they flag (phase 2 plan, §1 and §5). `ttc review-sample` picks
those documents and writes them as Markdown files to read and annotate:

```
uv run ttc review-sample data/processed/v0.1-dev data/review/v0.1-dev
```

The input is a processed version (`data/processed/<version>`) or a release directory: any
directory with Parquet files under `<subset>/<source_id>/`.

## What it picks

For each source (`source_id`):

- **A random sample** of `--size` documents (default 30), for the hand check.
- **One sample per quality flag**: up to `--size` of the documents that carry that flag in
  `quality_flags`, to check whether the rule's threshold is right.

The choice is deterministic: a document's place is the SHA-256 of the seed and its ID, and the
documents with the smallest values are taken. The same input and seed give the same sample
whatever the file order or the number of workers that wrote it. `--seed` gives another sample, for
example a second round after a threshold change.

## Output

```
data/review/<name>/
  <source_id>.md          the random sample
  <source_id>.<flag>.md   the documents with that flag
  sample.json             seed, size, documents per source, and for each sample its file,
                          the number of documents it was drawn from and the chosen IDs
```

Each document has its title as a heading, then its ID, address, `doc_type`, license, `lid_score`,
`non_latin_ratio` and flags, an empty `verdict` line to fill in, and the text in a fenced block.
Texts longer than 4,000 characters are cut, with the number of characters left out.

The output directory is written as `<name>.partial` and renamed when complete; an existing output
is never overwritten. The samples hold document text, so like everything under `data/` they are
never committed.
