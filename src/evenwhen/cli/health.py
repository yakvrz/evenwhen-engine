"""``health``: how a run's model calls went, from its call logs."""
from __future__ import annotations

import argparse
import json

from evenwhen.cli.args import add_run_arg
from evenwhen.runs.call_health import analyze_run, write_call_health_artifacts


def add_parser(sub) -> None:
    """``health``: each stage's call log analyzed."""
    health = sub.add_parser(
        "health", help="Analyze each stage's call log for retries and anomalies"
    )
    add_run_arg(health, help="A run, searched recursively for call logs")
    health.add_argument(
        "--out-dir", dest="out_dir",
        help="Directory for call_health.json and call_health.md (default: the run)",
    )
    health.add_argument(
        "--strict", action="store_true", help="Exit non-zero when any stage fails"
    )
    health.set_defaults(func=run)


def run(args: argparse.Namespace) -> None:
    report = analyze_run(args.run_dir)
    written = write_call_health_artifacts(report, args.out_dir or args.run_dir)
    print(
        json.dumps(
            {
                "status": report.status,
                "stages": {
                    component.stage: component.status for component in report.components
                },
                **written,
            },
            sort_keys=True,
        )
    )
    if args.strict and report.status == "fail":
        raise SystemExit(1)
