"""``approve``: a package version approved by its fingerprint, with the
evidence behind it (:mod:`evenwhen.jobs.approve`)."""
from __future__ import annotations

import argparse
import json
import os
import sys

from evenwhen.cli.args import add_root_arg
from evenwhen.cli.loading import package_loading
from evenwhen.cli.printed import PRINTED
from evenwhen.evaluation import validation_text
from evenwhen.jobs.approve import ApproveRequest, approve
from evenwhen.package.loaded import Refused


def run(args: argparse.Namespace) -> None:
    """Record the operator's approval of the package version ``--fingerprint``
    names, by ``--by``, or, with ``--withdraw``, withdraw it, because ``--reason``
    (:func:`~evenwhen.jobs.approve.approve`). Print the approval as it now stands and where it
    is kept; and, of an approval, what stands behind the version, its judged runs found under
    ``--root`` and what its judging was measured at over them, saying plainly where nothing
    does."""
    root = getattr(args, "root", ".")
    try:
        approved = approve(ApproveRequest(
            package=args.package, fingerprint=args.fingerprint, by=args.by, observer=PRINTED,
            withdraw=bool(getattr(args, "withdraw", False)), reason=getattr(args, "reason", None),
            root=root, loading=package_loading()))
    except Refused as refused:
        raise SystemExit(f"error: {refused.cli_text}") from refused
    if approved.behind is None:
        print(f"the approval of {args.fingerprint} is withdrawn, recorded in {approved.kept}",
              file=sys.stderr)
        print(json.dumps(approved.approval, sort_keys=True))
        return
    behind = {**approved.behind, **{kind: [os.path.relpath(run) for run in approved.behind[kind]]
                                    for kind in ("runs", "mutant_runs")}}
    print(f"approved {args.fingerprint}, recorded in {approved.kept}", file=sys.stderr)
    for line in validation_text.behind_lines(behind, args.fingerprint, root):
        print(line, file=sys.stderr)
    print(json.dumps({**approved.approval, "behind": behind}, sort_keys=True))


def add_parser(sub) -> None:
    """``approve``: the operator's approval of a package version."""
    approve = sub.add_parser(
        "approve",
        help="Record your approval of a package version, by its fingerprint, in approvals.json, "
             "and show the evidence behind it",
    )
    approve.add_argument("--package", required=True,
                         help="The package as it is now. Refused if it's a different version than "
                              "--fingerprint names")
    approve.add_argument("--fingerprint", required=True, metavar="SHA256",
                         help="The version approved, by the whole fingerprint `validate` prints "
                              "on its load row. Its validation report (`calibrate --package`) "
                              "gives it too")
    approve.add_argument("--by", required=True, metavar="NAME",
                         help="Who approves it or withdraws approval: the operator, who owns the "
                              "rules")
    approve.add_argument("--withdraw", action="store_true",
                         help="Withdraw the current approval of the version --fingerprint names, "
                              "whatever version the package is now. The withdrawal, by --by, now, "
                              "because of --reason, is appended to approvals.json and nothing is "
                              "deleted. Each report judged later under that version says the "
                              "approval was withdrawn, by whom and when")
    approve.add_argument("--reason", default=None, metavar="WHY",
                         help="With --withdraw: why the approval is withdrawn, in a sentence")
    add_root_arg(approve, help="Where to look for the runs judged under the version, to show the "
                               "evidence once it's approved: its runs and its mutants' runs, the "
                               "judging error measured over them, its disagreements and their "
                               "causes, and what is left ambiguous (default: the current "
                               "directory)")
    approve.set_defaults(func=run)
