"""``recheck``: a judged run checked against its evidence, without calling a model
(:mod:`evenwhen.jobs.recheck`)."""
from __future__ import annotations

import argparse
import json
from collections.abc import Mapping
from typing import Any

from evenwhen.cli.args import add_json_arg, add_run_arg
from evenwhen.cli.loading import package_loading
from evenwhen.cli.printed import PRINTED
from evenwhen.core.report_format import counted
from evenwhen.jobs.recheck import RecheckRequest, recheck


def render_recheck(found: Mapping[str, Any]) -> str:
    """A recheck as text: its result, one line for each check, each mismatch under it, and what it
    can't check."""
    counts = found["audit"]["counts"]
    package = found["package"]
    code, model, quotes = found["code"], found["model"], found["quotes"]
    lines = [
        f"recheck: {found['status']} — {found['run']}",
        f"  audit      verified: all {counts['artifacts']} artifacts",
        f"  package    {package['name']} {package['sha256'][:12]}, the package {found['report']} "
        "was judged with",
        f"  code       {counted(code['checked'], 'result')} from code, {len(code['mismatched'])} "
        "not reproduced",
        f"  model      {counted(model['checked'], 'result')} from a model, "
        f"{len(model['mismatched'])} where the code didn't leave it to judge()",
        f"  quotes     {counted(quotes['checked'], 'quote')} of the conversation, "
        f"{len(quotes['mismatched'])} not in the turns the report says; "
        f"{quotes['found_by_the_judge']} of a call, a tool's result, the records or a document, "
        "as the judge found them",
    ]
    if "timing" in found:
        timing = found["timing"]
        lines.append(f"  timing     {counted(timing['checked'], 'spoken conversation')}, "
                     f"{len(timing['mismatched'])} whose recording doesn't match its row")
    if "metrics" in found:
        metrics = found["metrics"]
        lines.append(f"  metrics    {counted(metrics['checked'], 'conversation')}, "
                     f"{len(metrics['mismatched'])} whose metrics don't match"
                     + (f"; {metrics['not_compared']}" if "not_compared" in metrics else ""))
    if found["none"]:
        lines.append(f"  none       {counted(found['none'], 'result')} with nothing to compare: a "
                     "fault or a prompt not answered yet")
    lines.append(f"  unchecked  {found['not_checked']}")
    for name in ("code", "model", "quotes", "timing", "metrics"):
        for one in found.get(name, {}).get("mismatched", ()):
            of = f", {one['requirement']}" if "requirement" in one else ""
            lines.append(f"- conversation {one['conversation_id']}{of}: {one['differs']}")
    return "\n".join(lines) + "\n"


def add_parser(sub) -> None:
    recheck_cmd = sub.add_parser(
        "recheck",
        help="Check, with no model, that a run's results match its evidence: everything verify "
             "checks, then each rule's code run again on each judged conversation, each "
             "code-check result reproduced, each LLM judge answer one the code left to judge(), "
             "and each quote of the conversation from the LLM judge found in the turns its report "
             "names. It "
             "can't check whether the LLM judge's judgment was right. Exit 0: nothing mismatched. "
             "Exit 1: something did, or the run can't be rechecked")
    add_run_arg(recheck_cmd, help="A run_id or a run directory")
    recheck_cmd.add_argument("--package", required=True,
                             help="The package the run was judged under. The run's report judged "
                                  "under this version, by the fingerprint each report records, "
                                  "is the one checked: after a rule is rewritten and judged "
                                  "again, give the package as it is now. A version no report was "
                                  "judged under is refused, naming each report and the version "
                                  "it needs")
    add_json_arg(recheck_cmd, what="the summary")
    recheck_cmd.set_defaults(func=run)


def run(args: argparse.Namespace) -> None:
    """Recheck the run against its package and print the summary, or with
    ``--json`` every check in full; exit 1 where anything mismatched."""
    found = recheck(RecheckRequest(run=args.run_dir, package=args.package, observer=PRINTED,
                                   loading=package_loading()))
    if getattr(args, "json", False):
        print(json.dumps(found, indent=2, sort_keys=True))
    else:
        print(render_recheck(found), end="")
    if found["status"] != "passed":
        raise SystemExit(1)
