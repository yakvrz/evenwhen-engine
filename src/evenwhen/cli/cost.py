"""``cost``: what a run's model calls cost, from its call logs."""
from __future__ import annotations

import argparse
import json

from evenwhen.cli.args import add_run_arg
from evenwhen.core import model_rates
from evenwhen.core.refusal import cli_text_of
from evenwhen.runs.cost_markdown import write_cost_artifacts
from evenwhen.runs.cost_report import analyze_cost


def add_parser(sub) -> None:
    """``cost``: each stage's token usage and cost, from the call logs."""
    cost = sub.add_parser("cost", help="Show each stage's tokens and estimated cost in USD, from "
                                       "the call logs")
    add_run_arg(cost, help="A run, searched recursively for call logs")
    cost.add_argument("--out-dir", dest="out_dir",
                      help="Directory for costs.json and costs.md (default: the run)")
    cost.add_argument("--rate", action="append", default=[], metavar="MODEL=IN,HIT,OUT[,WRITE]",
                      help="Per-model rates, USD per 1M tokens (cache-miss input, cache-hit "
                           "input, output, and optionally cache write). Repeatable. A model with "
                           "no rate in the built-in table, the profile's "
                           "[rates] or this flag is never priced at another model's rate: cost "
                           "names it and refuses rather than guess. A call whose log has its "
                           "provider's charge is billed at that charge")
    cost.set_defaults(func=run)


def _parse_model_rates(specs: list[str]) -> dict[str, tuple[float, ...]]:
    try:
        return model_rates.parse_rate_specs(specs)
    except ValueError as exc:
        raise SystemExit(f"--rate: {cli_text_of(exc)}") from None


def run(args: argparse.Namespace) -> None:
    report = analyze_cost(
        args.run_dir,
        model_rates=_parse_model_rates(args.rate),
    )
    written = write_cost_artifacts(report, args.out_dir or args.run_dir)
    total = report.total
    print(
        json.dumps(
            {
                "total_usd": total.rendered_usd,
                "agent_model_calls": report.agent_model_calls,
                "run_usd": report.run_usd,
                "input_tokens": total.input_tokens,
                "output_tokens": total.output_tokens,
                "has_cache_split": report.has_cache_split,
                "per_stage_usd": {s.stage: s.rendered_usd for s in report.stages},
                "billed_from": report.evenwhen_side.billed_from(),
                "unitemized_charge": report.evenwhen_side.unitemized_charge(),
                "charge_vs_rate_table": report.charge_vs_rate_table,
                "unmetered_stages": list(report.unmetered_stages),
                **written,
            },
            sort_keys=True,
        )
    )
