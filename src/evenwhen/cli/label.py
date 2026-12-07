"""``label``: the pairs of a conversation and a rule chosen for labelling, the
labels recorded, and one flag marked confirmed or false (:mod:`evenwhen.jobs.label`)."""
from __future__ import annotations

import argparse
import json

from evenwhen.cli.args import services_of
from evenwhen.cli.loading import package_loading
from evenwhen.cli.printed import PRINTED
from evenwhen.cli.run_dir import the_table
from evenwhen.core.contracts import READINGS_FILE, SELECTIONS_FILE
from evenwhen.core.refusal import RefusedValue
from evenwhen.evaluation.readings import READERS
from evenwhen.evaluation.record_readings import MARKS
from evenwhen.jobs.label import (
    ChooseRequest,
    MarkRequest,
    PairChoice,
    RecordRequest,
    choose_pairs,
    mark_flag,
    record_labels,
)
from evenwhen.package.loaded import Refused
from evenwhen.runs import artifacts as run_artifacts


def run(args: argparse.Namespace) -> None:
    """Choose pairs, the sample recorded beside the table, and, with ``--out``, write
    what a person or a coding agent reads for them; with ``--record``, append what they handed
    back to the table; or, with ``--mark``, record a person's mark on one flag. What was done is
    printed as JSON."""
    if args.mark is not None:
        print(json.dumps(mark_flag(MarkRequest(
            runs=args.runs, conversation=args.conversation, rule=args.rule, mark=args.mark,
            by=args.by, observer=PRINTED, labels=args.readings, package=args.package,
            report=args.report)), sort_keys=True))
        return
    table = the_table(args)
    if args.conversation is not None or args.rule is not None:
        raise RefusedValue("--conversation and --rule name the flag to mark: pass --mark")
    if args.record:
        if not args.by or not args.reader:
            raise RefusedValue("--record needs who labelled: --by and --annotator")
        print(json.dumps(record_labels(RecordRequest(files=args.record, table=table, by=args.by,
                                                     annotator=args.reader, observer=PRINTED)),
                         sort_keys=True))
        return
    if args.package is None or not args.runs:
        raise RefusedValue("label needs --package and --run to choose pairs, or --record to "
                           "record what an annotator returned")
    choice = PairChoice(every=args.every, flags=args.flags, kept=args.kept, sample=args.sample,
                        by_outcome=args.by_outcome, disagree=args.disagree, report=args.report,
                        seed=args.seed)
    try:
        chosen = choose_pairs(ChooseRequest(package=args.package, runs=args.runs, table=table,
                                            observer=PRINTED, choice=choice, out=args.out,
                                            loading=package_loading(),
                                            reading_pages=services_of(args).reading_pages))
    except Refused as refused:
        raise SystemExit(f"error: {refused.cli_text}") from refused
    print(json.dumps(chosen, sort_keys=True))


def add_parser(sub) -> None:
    """``label``: the pairs chosen, what a reader reads for them, and what a reader read."""
    label = sub.add_parser(
        "label",
        help="Choose pairs of a conversation and a rule, for `judge --sample` or an annotator; "
             "write what a person or coding agent needs to label them; record the labels they "
             "return; or mark one flag confirmed or false. No model and no spend",
    )
    label.add_argument("--package", default=None,
                       help="The package whose rules are read, as it is now: each rule's "
                            "statement and its references. With --mark, the package the run "
                            "records, unless you name another")
    label.add_argument("--run", dest="runs", action="append", default=[], metavar="DIR",
                       help="A run, or a directory containing runs, whose conversations are read. "
                            "Repeat for several. Runs played by different versions of Evenwhen, "
                            "or, where their reports are read, judged by different versions, are "
                            "refused")
    label.add_argument("--labels", dest="readings", default=None, metavar="PATH",
                       help=f"The label table (default: {READINGS_FILE} beside the package). Its "
                            f"samples go in {SELECTIONS_FILE} beside it")
    label.add_argument("--out", default=None, metavar="DIR",
                       help="Where to write what an annotator labels, with any recordings under "
                            "audio/; with --flags or --all-flags, flags.html, a page to confirm "
                            "or reject each flag, which gives the command that records each "
                            "mark. Without it, the pairs are only chosen and their sample "
                            "recorded")
    label.add_argument("--all", dest="every", action="store_true",
                       help="Choose every pair: each conversation with each rule")
    label.add_argument("--flags", action="store_true",
                       help="Choose the pairs where the run's LLM judge raised a flag. A flag "
                            "from a code check can't be changed by an annotator")
    label.add_argument("--all-flags", dest="kept", action="store_true",
                       help="Choose the pairs where the run raised a flag, from a code check or "
                            "the LLM judge")
    label.add_argument("--sample", type=int, default=None, metavar="N",
                       help="Choose N pairs of each rule, drawn by --seed, recording each pair's "
                            "inclusion probability")
    label.add_argument("--by-outcome", action="store_true",
                       help="With --sample: draw N pairs from each rule for each result in the "
                            "run's report, so a sample can favour flags")
    label.add_argument("--disagree", action="append", default=[], metavar="DIR",
                       help="Choose the pairs where --run's report and this run's disagree. "
                            "Repeat it, or name a directory, for several")
    label.add_argument("--report", default=run_artifacts.REPORT, metavar="NAME",
                       help="The report's file name in each run, for a choice that depends on a "
                            "run's results (default: %(default)s)")
    label.add_argument("--seed", default="0", metavar="VALUE",
                       help="The seed the sample is drawn with")
    label.add_argument("--record", action="append", default=[], metavar="FILE",
                       help="Append what an annotator returned to the table: the file its web "
                            "page saved or a coding agent's reply. Repeat for several")
    label.add_argument("--by", default=None, metavar="NAME",
                       help="With --record or --mark: who labelled, a person's or coding agent's "
                            "name, as `calibrate --reference` names it")
    label.add_argument("--annotator", dest="reader", default=None, choices=READERS,
                       help="With --record: the type of annotator")
    label.add_argument("--mark", default=None, choices=tuple(MARKS),
                       help="Mark one flag of --run, named by --conversation and --rule, as "
                            "confirmed or false, as a label by the person --by names. No result "
                            "changes: `calibrate` reads it as that person's label. To record a "
                            "whole batch of labels, use --record")
    label.add_argument("--conversation", default=None, metavar="ID",
                       help="With --mark: the conversation, by its ID, the start of it, or the "
                            "digest a batch gives it")
    label.add_argument("--rule", default=None, metavar="NAME",
                       help="With --mark: the flagged rule, by its name")
    label.set_defaults(func=run)
