# Pipeline

Pipelines run on [datatrove](https://github.com/huggingface/datatrove). TTC-specific rules live in
`ttc.core` as plain functions; `ttc.dt` wraps them as datatrove steps.

## Stages

Each source run has two stages (`src/ttc/dt/stages.py`):

1. **split**: a source reader turns raw files into JSONL shards. datatrove assigns whole files to
   tasks, so a single large dump would otherwise be processed by one task. Small shards let the next
   stage run in parallel and resume at a fine granularity.
2. **process**: shards go through the filters in order, then `SchemaValidator`, then the Parquet
   writer. Each filter writes its rejections to its own directory.

```
raw files ─► reader ─► shards/ ─► ShardReader ─► filter … filter ─► SchemaValidator ─► Parquet
                                                    │                    │
                                                    ▼                    ▼
                                        rejections/<step>/   rejections/validate/
```

## Run layout

```
data/raw/<source>/<snapshot>/        raw downloads, never modified
data/interim/<source>/<run_id>/
├── shards/                          split stage output
├── rejections/<step>/               rejection records (no text)
├── logs/<stage>/                    datatrove logs, per-task stats, completion markers
├── manifest.<stage>.json            run identity, config, code version, input hashes
└── report.<stage>.json              stats merged over all tasks
data/processed/<version>/<subset>/   Parquet files
```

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
  and written as rejection records (see `schema.md`).
- `SchemaValidator` also counts each failed check as `invalid_<field>_<code>`.
- `ShardReader` fails the task on a malformed shard line instead of skipping it, because a silently
  skipped line would leave no rejection record.

## Known limitations

- Output file names depend only on subset, source and task rank. Processing the same source twice
  into the same output directory overwrites files of the same name but can leave extra files from
  the earlier run. Use a fresh output directory per run until the run command adds a guard.
