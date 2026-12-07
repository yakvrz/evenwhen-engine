"""``budget``: a budget a run cites written: its amount, scope and date
(:mod:`evenwhen.jobs.budget`)."""
from __future__ import annotations

import argparse
import json
from datetime import date
from pathlib import Path

from evenwhen.core.refusal import Refusal
from evenwhen.jobs.budget import BudgetRequest, write_budget


def add_parser(sub) -> None:
    """``budget``: record a budget a run cites."""
    grant_cmd = sub.add_parser(
        "budget",
        help="Record a budget a run cites: its amount, scope and date",
    )
    grant_cmd.add_argument(
        "--out", required=True, metavar="PATH",
        help=(
            "Where to write the budget. A budget is a file you keep and a run points at, so the "
            "convention is beside the run it covers "
            "(.evenwhen/runs/<package>/<name>.budget.json). Won't overwrite an existing budget"
        ),
    )
    grant_cmd.add_argument(
        "--approved-usd", type=float, required=True, metavar="USD",
        help="What Evenwhen's model calls may spend, in dollars. This isn't a hard provider "
             "billing cap, since providers report usage after a call. Your agent's turns run on "
             "your own infrastructure and your agent's model calls are paid on your own key: "
             "neither counts against the budget.",
    )
    grant_cmd.add_argument(
        "--scope", required=True,
        help="What this budget covers, in your own words: the question the spending answers, "
             "whatever runs and judging passes that takes. Read by people, never by code, so "
             "anyone reading it later has only this sentence to tell what was approved",
    )
    grant_cmd.add_argument(
        "--approved-on", dest="granted", metavar="YYYY-MM-DD",
        help="The date the budget was approved (defaults to today)",
    )
    grant_cmd.add_argument("--note", help="Anything else to record with it")
    grant_cmd.set_defaults(func=run)


def run(args: argparse.Namespace) -> None:
    """Write the budget (:func:`~evenwhen.jobs.budget.write_budget`), dated today unless
    ``--approved-on`` says otherwise, and print it."""
    try:
        body = write_budget(BudgetRequest(out=args.out, approved_usd=args.approved_usd,
                                          scope=args.scope,
                                          granted=args.granted or date.today().isoformat(),
                                          note=args.note))
    except Refusal as refused:
        raise SystemExit(f"error: {refused.cli_text}") from None
    print(json.dumps({"budget": str(Path(args.out)), **body}, sort_keys=True))
