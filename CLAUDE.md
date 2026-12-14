# Repository instructions for Claude

Project: The Turkish Commons (TTC), an openly licensed Turkish text corpus and its pipelines.

## Rules

- Everything in this repository is written in English: code, identifiers, comments, docs, commit
  messages, PR titles and descriptions.
- Python 3.11+, managed with `uv`. Add dependencies with `uv add` (or `uv add --dev`) so that
  `uv.lock` stays in sync; CI installs with `uv sync --locked`.
- Run `uv run ruff check`, `uv run ruff format --check`, `uv run mypy` and `uv run pytest` before
  every commit. Do not commit with failing checks.
- `the_turkish_commons.core` holds processing logic as plain, typed functions and must not import
  `datatrove` or `the_turkish_commons.dt` (`tests/test_architecture.py`).
  `the_turkish_commons.dt` holds thin datatrove adapters only.
- Process data as streams or bounded batches. Pipelines must be resumable.
- Every kept document carries provenance (source, URL, snapshot, license, license evidence,
  attribution). Every rejected document records the step and reason; rejection records do not
  contain the document text.
- Never commit data. Test fixtures are small and synthetic, with no real personal data.
- Follow `docs/content-policy.md`. Do not add a source that does not satisfy it.
- Never fabricate benchmark results or dataset statistics, and never describe untested code as
  verified.
- Do not push to `main`. Work on a branch and open a pull request for review.
