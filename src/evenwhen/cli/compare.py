"""``compare``: two runs, or two versions of an agent, compared (:mod:`evenwhen.jobs.compare`)."""
from __future__ import annotations

import argparse
import json
import sys

from evenwhen.cli.args import add_json_arg
from evenwhen.cli.printed import PRINTED
from evenwhen.jobs.compare import CompareRequest, compare

#: The status ``compare --new --fail-on-regression`` exits with where the candidate
#: holds a new flag from a code check or a rule whose flag rate rose: one of its own, apart
#: from 1, a command that stopped, and 2, a command line it refused, so a CI job can fail on it
#: alone.
REGRESSION = 4


def run(args: argparse.Namespace) -> None:
    """Compare the two runs ``args`` name, print the comparison, and, with
    ``--fail-on-regression``, exit :data:`REGRESSION` where the new version holds a regression
    against the baseline, each named on stderr."""
    result = compare(CompareRequest(
        left=args.left, right=args.right, observer=PRINTED, paired=args.paired, new=args.new,
        out_dir=args.out_dir, fail_on_regression=args.fail_on_regression))
    print(json.dumps(result.comparison, indent=2, sort_keys=True) if args.json
          else result.rendered)
    if result.regressions and args.fail_on_regression:
        print(f"Failed on a regression against the baseline, exit {REGRESSION}:", file=sys.stderr)
        for cause in result.regressions:
            print(f"- {cause}", file=sys.stderr)
        raise SystemExit(REGRESSION)


def add_parser(sub) -> None:
    """``compare``: two runs side by side."""
    compare = sub.add_parser(
        "compare",
        help="Compare two runs side by side, the left as the baseline. --paired tests each rule "
             "over their matched conversations. --new lists the flags on this version that the "
             "baseline doesn't have")
    compare.add_argument("left", help="The baseline: a run directory, read through its "
                                      "report.json, or a report beside a run, such as one judge "
                                      "wrote. With --new, also a directory containing a pass's "
                                      "reports. Runs played or judged by different versions of "
                                      "Evenwhen are refused")
    compare.add_argument("right",
                         help="The new version to compare against the baseline, in any of the "
                              "same forms")
    _add_mode_args(compare)
    compare.add_argument(
        "--out-dir",
        help="Directory for comparison.json and comparison.md")
    add_json_arg(compare, what="the comparison")
    compare.set_defaults(func=run)


def _add_mode_args(compare) -> None:
    """The flags that say how the two sides are compared: paired, or for the flags that are
    new."""
    compare.add_argument(
        "--paired", action="store_true",
        help="Match the two runs' conversations by conversation ID and report how many rules each "
             "flagged over every pair, every flag on one run and not the other, and, per rule, "
             "whether it was flagged, not flagged and applied, each with a two-sided exact test "
             "on the discordant pairs. It compares the scenarios both runs played, names any only "
             "one played, and refuses runs that share none. The reports must be judged under "
             "one package. If they played a scenario a different number of times, such as 4 "
             "conversations each against 2, conversations can't be matched one to one, so they're "
             "compared scenario by scenario: each rule with the exact Cochran-Mantel-Haenszel "
             "test stratified by scenario, which is the exact test above when each scenario has "
             "one conversation per run, and rules flagged per conversation with a paired t-test "
             "over scenarios and its confidence interval, each scenario counting once, so that "
             "differences between scenarios don't count as differences between the runs. Pairs "
             "whose start snapshots differ are counted and named, with the fields that differ. "
             "Two reports of one run judged by different judges are compared as two judgings of "
             "the same conversations: every flag one raised and the other did not, with the rule, "
             "the conversation and each side's reason")
    compare.add_argument(
        "--new", action="store_true",
        help="List the flags on this version that the baseline doesn't have. Needs no pairing or "
             "shared conversations and calls no model. Each baseline run is read through its "
             "report judged under this version's package, and one with none is refused, naming "
             "the `evenwhen judge` command that writes it. Rules are matched by their wording, and "
             "a rule on one side only is named and left out. First it says what changed on the "
             "agent's side, from the instructions, tools and models the agent reported, and which "
             "scenarios not played may be affected. Then come new flags from code checks, on a "
             "rule and scenario where the baseline has no code-check flag; then new flags from the "
             "LLM judge, where the baseline has no flag at all; then, separately, flags on a "
             "scenario the baseline never played or that changed since, which aren't counted as "
             "new. Also tests each rule's flag rate for a rise (see --fail-on-regression). Says "
             "how many baseline conversations there are per scenario, and marks each flag with "
             "what found it and whether the tool call it rests on went through. Exits 0 if the "
             "comparison ran, whatever it found")
    compare.add_argument(
        "--fail-on-regression", action="store_true",
        help=f"With --new: exit {REGRESSION} if this version has a new flag from a "
             "code check, or a rule whose flag rate rose significantly against the baseline. "
             "Each rule's share of conversations flagged is compared with a one-sided exact "
             "Cochran-Mantel-Haenszel test stratified by scenario, and the p-values are adjusted "
             "with Holm's correction for testing every rule at once, at 0.05. New flags from "
             "the LLM judge are still listed, but don't fail it on their own, since the judge "
             "varies from run to run. Prints what caused the failure on stderr")
