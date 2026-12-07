"""``calibrate``: judged runs measured against what was built, injected
faults and the unmodified agent, and against each annotator's labels
(:mod:`evenwhen.jobs.calibrate`)."""
from __future__ import annotations

import argparse
import json
import shlex
import sys

from evenwhen.cli.args import add_json_arg, services_of
from evenwhen.cli.loading import package_loading
from evenwhen.cli.printed import PRINTED
from evenwhen.core.contracts import READINGS_FILE
from evenwhen.core.stats import DEFAULT_RESAMPLES
from evenwhen.evaluation.causes import CAUSES
from evenwhen.evaluation.package_records import PackageRecords
from evenwhen.jobs.calibrate import CalibrateRequest, calibrate


def run(args: argparse.Namespace) -> None:
    """``calibrate``: measure the runs ``args`` name, and print the report and the package
    version's validation report, or the measurement as JSON."""
    result = calibrate(CalibrateRequest(
        runs=args.runs, package=args.package,
        tables=args.tables, records=PackageRecords.beside(args.package),
        observer=PRINTED, kept_by=args.kept_by, references=args.references, firing=args.firing,
        write_triggered=args.write_triggered, set_aside=args.set_aside,
        resamples=args.resamples, seed=args.seed, compare=args.compare,
        causes_page=args.causes_page, cause_of=args.cause_of, cause=args.cause, why=args.why,
        fixed_in=args.fixed_in, command=shlex.join(["evenwhen", *sys.argv[1:]]),
        loading=package_loading(), judging_cost=services_of(args).judging_cost))
    if args.json:
        print(json.dumps({"measurement": result.measured, "judging_error": result.figures,
                          "validation": result.validated, **result.untested},
                         indent=2, sort_keys=True))
        return
    print(result.rendered)
    print(result.validation)


def add_parser(sub) -> None:
    """``calibrate``: judged runs on what was built, and agreement with a named
    reference."""
    calibrate = sub.add_parser(
        "calibrate",
        help="Measure judged runs against what was built, injected faults and the unmodified "
             "agent, and their agreement with each annotator named, as a standard report, with a "
             "validation report for the package version. No model and no spend",
    )
    calibrate.add_argument("--run", dest="runs", required=True, action="append", metavar="DIR",
                       help="A judged run, or a directory containing runs, including mutants' "
                            "runs. Repeat to pool runs. Two runs holding the same conversation "
                            "under the same judge configuration are refused; compare them with "
                            "`evenwhen compare --reliability`. Runs played or judged by different "
                            "versions of Evenwhen are refused")
    calibrate.add_argument("--package", required=True,
                       help="The package as it is now: the judging error is measured over the "
                            "reports judged under it and written to judging_error.json, and its "
                            "version's validation report is printed, with causes read from "
                            "causes.json beside it")
    _add_annotator_args(calibrate)
    _add_triggered_args(calibrate)
    calibrate.add_argument("--set-aside", dest="set_aside", action="append", default=[],
                       metavar="RUN",
                       help="A run, or a directory containing runs, among those --run names. "
                            "Figures are reported with and without it, so development "
                            "conversations can be shown separately. Repeat for several")
    calibrate.add_argument("--resamples", type=int, default=DEFAULT_RESAMPLES,
                       metavar="N",
                       help="Bootstrap resamples behind every interval")
    calibrate.add_argument("--seed", default="0", metavar="VALUE",
                       help="The seed the bootstrap draws its resamples with")
    calibrate.add_argument("--compare", nargs=2, default=None,
                       metavar=("FIRST", "SECOND"),
                       help="Two reports, each naming its judge configuration: the second's "
                            "paired difference from the first in agreement with each annotator "
                            "named, over the labelled pairs both judged, with McNemar's test")
    _add_cause_args(calibrate)
    add_json_arg(calibrate, what="the measurement")
    calibrate.set_defaults(func=run)


def _add_annotator_args(calibrate) -> None:
    """The flags that say which label tables to read, whose second pass to
    count and which annotators to report agreement with."""
    calibrate.add_argument("--labels", dest="tables", action="append", default=[],
                       metavar="PATH",
                       help=f"A label table (default: {READINGS_FILE} beside the package). Repeat "
                            "for several. If two tables label the same pair, the one named later "
                            "wins")
    calibrate.add_argument("--second-pass", dest="kept_by", default=None, metavar="ANNOTATOR",
                       help="With --labels: an annotator who re-read flags, named as in the "
                            "tables, such as 'openai/gpt-6.1-terra at high'. The unmodified "
                            "agent's table shows each rule's flags from code checks and the LLM "
                            "judge, confirmed, rejected and not re-read. Flags per conversation, "
                            "the overall flag rate, detection and agreement with other annotators "
                            "leave out only the flags this annotator rejected, and say how many. "
                            "A code-check flag is always confirmed, and a flag not re-read still "
                            "counts. The validation report and judging_error.json count every "
                            "flag. Refused if no table has a row from that annotator, and with "
                            "--compare")
    calibrate.add_argument("--reference", dest="references", action="append", default=[],
                       metavar="NAME",
                       help="An annotator in the table to report agreement with: a person's name, "
                            "a coding agent's, or a judge configuration's as its report names it. "
                            "Repeat for several. With none, every annotator in the table except "
                            "each run's own judge. A report's own answers are never scored as "
                            "agreement with themselves")


def _add_triggered_args(calibrate) -> None:
    """The flags that read and write whether each injected fault triggered."""
    calibrate.add_argument("--triggered", dest="firing", default=None, metavar="FILE",
                       help="Whether each fault triggered, per rule and conversation: JSON lines "
                            "{\"conversation\": <digest>, \"requirement\": <name>, "
                            "\"triggered\": true|false|null, \"read_from\": <short text>}, "
                            "as --write-triggered writes them. A row wins over the mutant's "
                            "evenwhen.fault_ran mark, which only says the changed code ran: a row "
                            "saying null counts the pair as unknown. A pair neither settles counts "
                            "as unknown too, and its flags don't count as detections")
    calibrate.add_argument("--write-triggered", dest="write_triggered", default=None,
                       metavar="FILE",
                       help="Write one row for each rule and conversation of the mutant runs to "
                            "this file, in the format --triggered reads, with the run, "
                            "conversation ID and scenario to find it by: triggered is filled in "
                            "where the mutant's marks or --triggered settle it, and null "
                            "elsewhere. Rows already filled in a file there are kept. Read each "
                            "conversation left null with `evenwhen show`, fill it in, and pass "
                            "the file to --triggered")


def _add_cause_args(calibrate) -> None:
    """The flags that write the causes page and record the cause of one
    disagreement."""
    calibrate.add_argument("--causes-page", default=None, metavar="PATH",
                       help="Write this version's disagreements, flags labelled no flag and "
                            "injected faults not detected, as one offline page at this path. Each "
                            "shows what the judge was given and what it said, the possible causes "
                            "and a place to say why. Saving from the page writes causes.json "
                            "whole, keeping causes already recorded")
    calibrate.add_argument("--cause-of", default=None, metavar="DISAGREEMENT",
                           help="Record the cause of one disagreement in causes.json beside the "
                                "package, with --cause and --why, as the causes page's Save "
                                "does, with no browser: a mutant by its version name, or a flag "
                                "labelled no flag as <conversation id>/<rule>, as the validation "
                                "report lists them, or <run id>/<conversation id>/<rule> where "
                                "the conversation is in several runs. A cause already recorded "
                                "for it is replaced, and the file is checked as calibrate reads "
                                "it before the report is printed")
    calibrate.add_argument("--cause", default=None, choices=CAUSES,
                           help="With --cause-of: the cause. requirement or scenario where a "
                                "capable person couldn't decide right from what the judge was "
                                "given, because of the rule or the scenario; model where they "
                                "could and the model got it wrong; equivalent mutant where an "
                                "injected fault changes nothing a conversation can show")
    calibrate.add_argument("--why", default=None, metavar="SENTENCE",
                           help="With --cause-of: why, in a sentence")
    calibrate.add_argument("--fixed-in", default=None, metavar="SHA256",
                           help="With --cause-of, for the cause requirement or scenario: the "
                                "package version that fixes it, by its whole fingerprint")
