"""``show``: the runs found, one run summarized, one of its conversations, its quality metrics or
what its model calls cost (:mod:`evenwhen.jobs.show`)."""
from __future__ import annotations

import argparse
import json

from evenwhen.cli.args import add_json_arg, add_root_arg
from evenwhen.cli.printed import PRINTED
from evenwhen.cli.run_dir import resolve_run_positional
from evenwhen.jobs.show import NotShown, ShowRequest, show


def add_parser(sub) -> None:
    show = sub.add_parser(
        "show",
        help="With no run, list the runs found. Given a run, summarize it: its ID, whether it "
             "was judged and what its latest report left undecided, the integrity check of its "
             "files, and its conversation IDs")
    show.add_argument("run", nargs="?", default=None,
                      help="A run ID or a run directory (default: list the runs under --root)")
    add_root_arg(show, help="Directory to find runs under (default: the current directory)")
    shown = show.add_mutually_exclusive_group()
    shown.add_argument(
        "--conversation", dest="episode", metavar="ID",
        help="Print this conversation's transcript: every message and every call the agent "
             "reported, in order, and on a spoken conversation when it was spoken and where its "
             "recording is in the run's folder. The start of the ID is enough if it matches one "
             "conversation")
    shown.add_argument(
        "--metrics", action="store_true",
        help="Print the run's quality metrics, as the report shows them: each figure over the "
             "run, by scenario and by manner. With no report that holds them, a spoken run's "
             "built-in metrics are computed from its recordings, timing and transcripts")
    shown.add_argument(
        "--cost", action="store_true",
        help="Print each stage's tokens and cost in US dollars, from the run's call logs. A call "
             "whose log has its provider's charge is billed at that charge; a model no rate "
             "prices is named, never priced at another model's rate")
    add_json_arg(show, what="what is shown")
    show.set_defaults(func=run)


def run(args: argparse.Namespace) -> None:
    """Show what ``args`` ask, as JSON with ``--json``. Where there is nothing to show, say why
    and exit 1."""
    if args.run is None and (args.episode is not None or args.metrics or args.cost):
        raise SystemExit("error: --conversation, --metrics and --cost show one run: name it")
    try:
        shown = show(ShowRequest(
            run=None if args.run is None else resolve_run_positional(args.run, args.root),
            root=args.root, observer=PRINTED, conversation=args.episode, metrics=args.metrics,
            cost=args.cost))
    except NotShown as nothing:
        raise SystemExit(nothing.cli_text) from None
    if args.json:
        print(json.dumps(shown.data, indent=2, sort_keys=True))
    else:
        print(shown.text, end="")
