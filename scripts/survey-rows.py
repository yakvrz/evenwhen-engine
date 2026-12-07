#!/usr/bin/env python3
"""Add a run's rows to the survey the pre-spend estimate prices with.

The survey's rows are measurements, and a measurement nobody can recompute is a
number to be believed rather than audited. This reads one run directory into the
two row shapes the survey carries — the per-role token intensity and the
episode row with its inclusion gate — through Evenwhen's own readers, and
writes them into the survey's data file, ``src/evenwhen/core/token_prior_survey.json``.
Rows the file already holds for the same run are replaced, so adding a run
twice leaves one copy.

What it drops, and why the survey must not carry it: a role whose calls
reported no tokens at all (the agent, reached through ``reply``, whose
requests the operator pays for) is not a priced class, and averaging its
zeros into a prior would state a measured zero where the provider reported
nothing.

The inclusion gate is computed, not asserted: the episode row's last column
says whether the agent's call log names every episode
``episodes.jsonl`` holds.

The cold cache and spread rows are not read from a single run, and this
script does not write them.

    python scripts/survey-rows.py .evenwhen/runs/<package>/<run> [--survey <file>]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from evenwhen.cli.env_profile import declared_rates  # noqa: E402
from evenwhen.core import contracts  # noqa: E402
from evenwhen.core.model_rates import declared_by  # noqa: E402
from evenwhen.runs import artifacts as run_artifacts  # noqa: E402
from evenwhen.runs import cost_report, lineage_schema  # noqa: E402

#: The survey's data file in this checkout.
SURVEY = Path(__file__).resolve().parents[1] / "src" / "evenwhen" / "core" / "token_prior_survey.json"


def episode_units(log: Path) -> set[str]:
    """The episodes a call log covers. Every row's ``unit_id`` opens with the
    attempt at the episode it belongs to."""
    if not log.is_file():
        return set()
    return {json.loads(line).get("unit_id", "").split(":")[0]
            for line in log.open() if line.strip()}


def token_rows(run_id: str, report) -> list[list]:
    """One row per priced class: the run, the class, its calls and its
    call-averaged cache-miss, cache-hit and output tokens."""
    rows = []
    for cls, row in sorted(report.token_intensity.items()):
        avg = row["avg_tokens_per_call"]
        if any(avg.values()):
            rows.append([run_id, cls, row["calls"],
                         avg["cache_miss"], avg["cache_hit"], avg["output"]])
    return rows


def episode_row(run: Path, run_id: str, report) -> list | None:
    """The run's episodes, the counterpart's calls, the agent's turns, the turn
    limit, and whether the agent's call log covers every episode; None if the
    run played no episode."""
    rows_file = run / run_artifacts.EPISODES
    if not rows_file.is_file():
        return None
    episodes = sum(1 for line in rows_file.open() if line.strip())
    agent_log = run_artifacts.call_log(run, contracts.AGENT_STAGE)
    model_calls = report.token_intensity.get(contracts.COUNTERPART_STAGE, {}).get("calls", 0)
    requests = (sum(1 for line in agent_log.open() if line.strip())
                if agent_log.is_file() else 0)
    summary_file = run / run_artifacts.EPISODES_SUMMARY
    summary = json.loads(summary_file.read_text()) if summary_file.is_file() else {}
    return [run_id, episodes, model_calls, requests, summary.get("max_turns"),
            len(episode_units(agent_log)) >= episodes]


def write_survey(path: Path, tables: dict[str, list[list]]) -> None:
    """Write the survey's tables, one row to a line."""
    blocks = []
    for name, rows in tables.items():
        lines = ",\n".join(f"    {json.dumps(row)}" for row in rows)
        blocks.append(f'  "{name}": [\n{lines}\n  ]' if rows else f'  "{name}": []')
    path.write_text("{\n" + ",\n".join(blocks) + "\n}\n", encoding="utf-8")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("run", type=Path, help="the run directory")
    parser.add_argument("--survey", type=Path, default=SURVEY,
                        help="the survey's data file (default: this checkout's)")
    args = parser.parse_args(argv[1:])
    held = lineage_schema.load_lineage(args.run, schemas=lineage_schema.READABLE_LINEAGE_SCHEMAS)
    if held is None or not held.get("run_id"):
        print(f"{args.run} holds no {run_artifacts.LINEAGE}, so its rows have no durable id",
              file=sys.stderr)
        return 1
    run_id = held["run_id"]
    report = cost_report.analyze_cost(args.run)
    tables = json.loads(args.survey.read_text(encoding="utf-8"))
    added = {"token_rows": token_rows(run_id, report)}
    episode = episode_row(args.run, run_id, report)
    if episode is not None:
        added["episode_rows"] = [episode]
    for name in ("token_rows", "episode_rows"):
        tables[name] = [row for row in tables[name] if row[0] != run_id] + added.get(name, [])
    write_survey(args.survey, tables)
    for name, rows in added.items():
        for row in rows:
            print(f"{name}: {json.dumps(row)}")
    if episode is None:
        print("the run played no episode, so it has no episode row")
    print(f"wrote {args.survey}")
    return 0


if __name__ == "__main__":
    # The run's models are priced with the rates the environment names, as the command line
    # prices them.
    with declared_by(declared_rates):
        sys.exit(main(sys.argv))
