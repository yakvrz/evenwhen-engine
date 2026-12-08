"""``judge``: a run already played, judged under the package as it is now
(:mod:`evenwhen.jobs.judge_again`)."""
from __future__ import annotations

import argparse
from pathlib import Path

from evenwhen.cli.args import services_of
from evenwhen.cli.env_profile import Profile
from evenwhen.cli.loading import package_loading
from evenwhen.cli.model_args import add_cost_args, add_profile_arg, profile_settings
from evenwhen.cli.printed import PRINTED
from evenwhen.cli.printed_estimate import print_the_estimate
from evenwhen.cli.run_dir import recorded_runs_of
from evenwhen.core.contracts import DEFAULT_JUDGE_MODEL
from evenwhen.core.provider_transport import default_network_attempts
from evenwhen.evaluation.judging import JUDGED_AT_ONCE
from evenwhen.jobs.judge_again import NothingToJudge, judge
from evenwhen.jobs.judge_request import JudgeRequest, JudgeSettings


def judge_request(args: argparse.Namespace, profile: Profile) -> JudgeRequest:
    """The judging ``args`` name, with every other setting from ``profile``."""
    at_once = ({} if "max_parallelism" in getattr(args, "given", frozenset())
               else {"max_parallelism": profile.settings.get("judging_max_parallelism",
                                                             JUDGED_AT_ONCE)})
    settings = profile_settings(args, profile, JudgeSettings, **at_once)
    run_dir = Path(getattr(args, "run_dir", None) or args.run).resolve()
    into = Path(args.into).resolve() if args.into is not None else None
    return JudgeRequest(settings=settings, run_dir=run_dir, into=into,
                        recorded_runs=recorded_runs_of(into or run_dir),
                        clients=services_of(args).clients(default_network_attempts),
                        observer=PRINTED, deadline=args.deadline, estimate_only=args.estimate,
                        max_cost=args.max_cost, loading=package_loading(),
                        services=services_of(args))


def add_parser(sub) -> None:
    """``judge``: judge a run whose conversations are on disk."""
    judge = sub.add_parser(
        "judge",
        help="Judge a run whose conversations are already recorded, under the package as it is "
             "now. You pay for the judge's calls and not for the conversations again")
    judge.add_argument("--package", required=True, help="The package the run played")
    judge.add_argument("--run", dest="run", required=True, metavar="DIR",
                       help="The run directory holding the conversations")
    judge.add_argument("--into", default=None, metavar="DIR",
                       help="Copy the conversations of the run named by --run into this new "
                            "directory and judge them there, leaving --run untouched. Run the "
                            "same command again to resume")
    judge.add_argument("--requirements", nargs="+", default=None, metavar="RULE",
                       help="Judge only these rules and replace their rows in the report this "
                            "judge already wrote, leaving every other rule as it was. Where that "
                            "report was judged under another package version, models or version "
                            "of Evenwhen, every rule is judged in full and the earlier report is "
                            "kept under set_aside/")
    judge.add_argument("--judge-model", default=None, metavar="MODEL",
                       help="The LLM judge: the model that reads a rule's statement against the "
                            "conversation wherever its code calls judge() (default: the run's "
                            f"judge, else {DEFAULT_JUDGE_MODEL})")
    judge.add_argument("--max-parallelism", type=int, default=JUDGED_AT_ONCE, metavar="N",
                       help="Calls to the judging models at once (default: %(default)s)")
    add_cost_args(judge, what="the judge's calls")
    add_profile_arg(judge)
    judge.set_defaults(func=run)


def run(args: argparse.Namespace) -> None:
    """``judge``: judge the run ``args`` name, print what it comes to, and exit 1 where it
    stopped short."""
    request = judge_request(args, args.profile_read)
    try:
        result = judge(request)
    except NothingToJudge as nothing:
        raise SystemExit(nothing.cli_text) from None
    if result.estimate is not None:
        print_the_estimate(result.estimate, verb="judge", as_json=args.json)
    if result.failed:
        raise SystemExit(1)
