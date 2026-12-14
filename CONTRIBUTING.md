# Contributing

Thanks for your interest in The Turkish Commons. This document describes how to set up the project
and what we expect from changes.

## Setup

```bash
uv sync
```

Before opening a pull request, run all checks:

```bash
uv run ruff check
uv run ruff format --check
uv run mypy
uv run pytest
```

CI runs the same commands on Python 3.11, 3.12 and 3.13.

## Conventions

- **Language:** code, identifiers, comments, docs, commit messages and PRs are in English.
- **Python:** 3.11+, full type hints, `mypy --strict` must pass.
- **Architecture:** processing rules go in `the_turkish_commons.core` as plain functions.
  `the_turkish_commons.core` must not import `datatrove` or `the_turkish_commons.dt`; a test
  enforces this. Datatrove-specific code goes in `the_turkish_commons.dt` and should stay thin.
- **Streaming:** process documents one at a time or in bounded batches. Never load a whole source
  into memory.
- **Provenance:** every document must keep its source, license and license evidence. Every
  rejection must record the step and reason.
- **Dependencies:** add a dependency only together with the code that needs it, and explain why in
  the PR.
- **Results:** never report benchmark numbers or dataset statistics that were not produced by a run
  you can point to.

## Data

Do not commit data of any kind: no dumps, no samples from real sources, no Parquet files. Test
fixtures must be small, synthetic or written by hand, and must not contain real personal data.

## Content policy

New sources must satisfy all three conditions in [docs/content-policy.md](docs/content-policy.md)
before any code for them is merged. Open an issue to discuss a new source first.

## Pull requests

Keep PRs focused. Each PR description should say what changed, why, and how it was tested.

By contributing, you agree that your contributions are licensed under the Apache License 2.0.
