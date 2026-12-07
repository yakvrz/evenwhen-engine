"""``report``: a run's results written as one HTML page (:mod:`evenwhen.jobs.report`)."""
from __future__ import annotations

import argparse

from evenwhen.cli.args import add_root_arg
from evenwhen.cli.printed import PRINTED
from evenwhen.cli.run_dir import resolve_run_positional
from evenwhen.core.report_format import counted
from evenwhen.jobs.report import ReportRequest, write_report


def add_parser(sub) -> None:
    report_cmd = sub.add_parser(
        "report",
        help="Write a run's results as one HTML page with every conversation's transcript. No "
             "model, no network, and nothing is written into the run")
    report_cmd.add_argument(
        "run", metavar="RUN",
        help="A run ID or a run directory, read through its latest report, the last one judged, "
             "leaving out a second pass's; or a report beside a run, read through that report. A "
             "run not yet judged is shown as played")
    add_root_arg(report_cmd)
    report_cmd.add_argument(
        "--baseline", default=None, metavar="RUN",
        help="An earlier version's run, or a directory containing its runs, to compare this one "
             "with. Without it the report has no comparison")
    report_cmd.add_argument(
        "--interpretation", default=None, metavar="FILE",
        help="A Markdown file interpreting the flags, written by a person or a coding agent, to "
             "show under the summary")
    report_cmd.add_argument(
        "--second-pass", dest="kept_by", default=None, metavar="ANNOTATOR",
        help="With --labels: count a flag from the LLM judge only if this annotator, named as in "
             "the table, confirmed it or hasn't re-read it. Needed if the run's directory has "
             "second passes by two annotators, or its second pass is stored elsewhere")
    report_cmd.add_argument(
        "--labels", dest="tables", action="append", default=[], metavar="PATH",
        help="With --second-pass: a label table to read that annotator's labels from. Repeat for "
             "several tables")
    report_cmd.add_argument(
        "--out", required=True, metavar="DIR",
        help="Where to write report.html and, for a spoken run, each call's recording under "
             "audio/. Created if missing. An earlier page there is replaced")
    report_cmd.set_defaults(func=run)


def run(args: argparse.Namespace) -> None:
    """Write the run's results page and say where it is."""
    args.run = resolve_run_positional(args.run, args.root)
    if args.baseline is not None:
        args.baseline = resolve_run_positional(args.baseline, args.root)
    written = write_report(ReportRequest(
        run=args.run, out=args.out, observer=PRINTED, baseline=args.baseline,
        interpretation=args.interpretation, kept_by=args.kept_by, tables=args.tables))
    recordings = len(written["recordings"])
    print(f"wrote {written['page']}: {counted(written['conversations'], 'conversation')}, "
          f"{counted(written['flags'], 'flag')}"
          + (f", and {counted(recordings, 'recording')} beside it" if recordings else ""))
