"""``show``: one run summarized, one of its conversations printed, or its
quality metrics (:mod:`evenwhen.jobs.show`)."""
from __future__ import annotations

import argparse
import json

from evenwhen.cli.args import add_json_arg, add_run_arg
from evenwhen.cli.printed import PRINTED
from evenwhen.jobs.show import NotShown, ShowRequest, show


def add_parser(sub) -> None:
    show = sub.add_parser(
        "show",
        help="Summarize one run: its ID, whether it was judged and what its latest report left "
             "undecided, the "
             "integrity check of its files, and its conversation IDs. With --conversation, print "
             "one conversation. With --metrics, show its quality metrics")
    add_run_arg(show, help="A run_id or a run directory")
    shown = show.add_mutually_exclusive_group()
    shown.add_argument(
        "--conversation", dest="episode", metavar="ID",
        help="Print this conversation's transcript: every message and every call the agent "
             "reported, in order, with each one's type and number, and on a spoken conversation "
             "when it was spoken and where its recording is in the run's folder, if the folder "
             "holds it. The start of the ID is enough if it matches one conversation")
    shown.add_argument(
        "--metrics", action="store_true",
        help="Print the run's quality metrics, as the report shows them: each figure over the "
             "run, by scenario and by manner. With no report that holds them, a spoken run's "
             "built-in metrics are computed by code from its recordings, timing and transcripts "
             "with no model. Writes nothing into the run")
    show.add_argument(
        "--second-pass", dest="kept_by", default=None, metavar="ANNOTATOR",
        help="With --labels: count flags using this annotator's labels, named as in the table, "
             "instead of a second pass in the run's directory. A run with its own second pass "
             "shows this without the flag: flags by rule, from code checks and from the LLM "
             "judge, confirmed, rejected and not re-read, plus flags per conversation and the "
             "overall flag rate, leaving out only the flags the annotator rejected. Needs a whole "
             "report of a run with no injected fault")
    show.add_argument(
        "--labels", dest="tables", action="append", default=[], metavar="PATH",
        help="With --second-pass: a label table to read that annotator's labels from. Repeat for "
             "several tables. If two tables label the same pair, the one named later wins. "
             "Refused if no table has a row from that annotator")
    add_json_arg(show, what="the summary, the conversation, or each conversation's metrics and "
                            "the figures over them")
    show.set_defaults(func=run)


def run(args: argparse.Namespace) -> None:
    """Show the run as asked: its summary, a conversation or its metrics, as JSON with
    ``--json``. Where there is nothing to show, say why and exit 1."""
    try:
        shown = show(ShowRequest(run=args.run_dir, observer=PRINTED, conversation=args.episode,
                                 metrics=args.metrics, second_pass=args.kept_by,
                                 labels=args.tables))
    except NotShown as nothing:
        raise SystemExit(nothing.cli_text) from None
    if getattr(args, "json", False):
        print(json.dumps(shown.data, indent=2, sort_keys=True))
    else:
        print(shown.text, end="")
