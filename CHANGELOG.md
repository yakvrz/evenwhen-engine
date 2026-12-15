# Changelog

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## Unreleased

- `init --agent <kind>` writes a package that reaches your own chat agent as it is, with no test
  hooks: `agno`, `langgraph`, `mastra`, `openai-agents`, `vercel-ai`, or `http` for any other
  endpoint. `init --agent` lists the kinds.
- The lint settings `init` writes leave out `typings/`, where `validate` writes the editor's type stub.

## 1.0.0

The first stable release. What it covers, and what has evidence behind it, is in
[Status and limitations](docs/getting-started/status.md).

- 13 commands: `init`, `validate`, `tools`, `skills`, `standards`, `run`, `judge`, `show`,
  `report`, `compare`, `verify`, `recheck` and `calibrate`.
- `run` and `judge` take `--max-cost USD`, required for a real run: a run is refused when the
  estimate's high figure is above it, and stops when what it has spent reaches it. `--estimate`
  needs no key and spends nothing; it prints each stage's likely cost and high figure, and the
  whole estimate as JSON with `--json`.
- `show` with no run lists the runs found, and `show <run> --cost` prints what a run's model calls
  cost.
- `calibrate --sample N` writes a sheet of the judge's decisions for a person to fill in, and
  `calibrate --labels FILE` reports the judge's precision, recall and Cohen's kappa against it, per
  rule and overall, with bootstrap intervals.
- Each model's route, key, temperature, token limit, time limit and reasoning effort, the second
  pass, the transcriber, tracing and the run's deadline are set in the profile.
- The standards are at version 1, and every stored file is at schema version 1. Files written by
  earlier versions are not read.
