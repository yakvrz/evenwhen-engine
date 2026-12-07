"""``verify``: every file a run recorded read again and compared with its
recorded hash (:mod:`evenwhen.jobs.verify`)."""
from __future__ import annotations

import argparse
import json
import sys

from evenwhen.cli.args import add_run_arg
from evenwhen.cli.printed import PRINTED
from evenwhen.jobs.verify import NoRun, RunBusy, VerifyRequest, verify
from evenwhen.runs import verification


def add_parser(sub) -> None:
    verify = sub.add_parser(
        "verify",
        help="Re-read every file the run recorded, compare it with its recorded hash, and name "
             "any evidence file it didn't record. Exit 0: every file matches. Exit 1: one differs "
             "or wasn't recorded, or there's no run to check. Exit 2: one can't be read, or "
             "another process is working on the run. A pass that stopped while publishing its "
             "files is finished first, if the run can be written")
    add_run_arg(verify, help="A run_id or a run directory")
    verify.set_defaults(func=run)


def run(args: argparse.Namespace) -> None:
    try:
        verified = verify(VerifyRequest(run=args.run_dir, observer=PRINTED))
    except RunBusy as busy:
        print(busy.cli_text, file=sys.stderr)
        raise SystemExit(2) from None
    except NoRun as none:
        raise SystemExit(none.cli_text) from None
    print(json.dumps(verified.verdict, indent=2, sort_keys=True))
    # The headline goes to stderr in words: a bare `ok` cannot distinguish
    # "checked and clean" from "could not check".
    print(verified.line, file=sys.stderr)
    if verified.verdict["lineage"] == verification.MISMATCH:
        # 1 is a contradiction: a recorded sha disagrees with the bytes on disk,
        # the tampering-grade signal a caller watching for a broken artifact keys on.
        raise SystemExit(1)
    if verified.verdict["lineage"] == verification.UNVERIFIABLE:
        # 2 is a check that could not be made — non-zero, because a clean exit
        # over unchecked artifacts is the defect, but distinct from 1 so the
        # mismatch-only caller keeps its test.
        raise SystemExit(2)
