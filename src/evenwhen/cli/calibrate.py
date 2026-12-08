"""``calibrate``: how far the LLM judge agrees with a person (:mod:`evenwhen.jobs.calibrate`)."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from evenwhen.cli.args import add_json_arg
from evenwhen.cli.loading import package_loading
from evenwhen.cli.printed import PRINTED
from evenwhen.jobs.calibrate import CalibrateRequest, calibrate


def _positive(value: str) -> int:
    try:
        number = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{value!r} isn't a whole number") from None
    if number < 1:
        raise argparse.ArgumentTypeError(f"{value!r} isn't above zero")
    return number


def add_parser(sub) -> None:
    calibrate = sub.add_parser(
        "calibrate",
        help="Measure how far the LLM judge agrees with a person. First draw a sample of the "
             "judge's decisions as a sheet the person fills in (--sample), then score the "
             "filled sheet (--labels): per rule and overall, the precision and recall of the "
             "judge's flags against the person's, and Cohen's kappa, with 95%% bootstrap "
             "intervals. Calls no model")
    calibrate.add_argument("--run", required=True, metavar="DIR", help="A judged run")
    calibrate.add_argument("--package", required=True,
                           help="The package the run was judged under")
    asked = calibrate.add_mutually_exclusive_group(required=True)
    asked.add_argument("--sample", type=_positive, metavar="N",
                       help="Draw N conversations of each rule the LLM judge decided, and write "
                            "them to --out as sheet.csv, with each conversation's transcript")
    asked.add_argument("--labels", type=Path, metavar="FILE",
                       help="A filled sheet: score the judge against its answers")
    calibrate.add_argument("--out", type=Path, metavar="DIR",
                           help="With --sample, the new or empty directory the sheet goes to")
    add_json_arg(calibrate, what="the agreement figures")
    calibrate.set_defaults(func=run)


def run(args: argparse.Namespace) -> None:
    """``calibrate``: write the sheet, or print the agreement it comes to."""
    if args.sample is not None and args.out is None:
        raise SystemExit("error: --sample needs --out, the directory the sheet goes to")
    if args.labels is not None and args.out is not None:
        raise SystemExit("error: --out goes with --sample, not --labels")
    if args.json and args.labels is None:
        raise SystemExit("error: --json prints the agreement figures, which only --labels gives")
    result = calibrate(CalibrateRequest(
        run=Path(args.run), package=args.package, observer=PRINTED, loading=package_loading(),
        sample=args.sample, out=args.out, labels=args.labels))
    if args.json:
        print(json.dumps(result.agreement, indent=2, sort_keys=True))
    else:
        print(result.text, end="")
