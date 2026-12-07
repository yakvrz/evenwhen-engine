"""``judge``: a run already played, judged by a judge model or from an
answers file (:mod:`evenwhen.jobs.judge_again`)."""
from __future__ import annotations

import argparse
import os
from pathlib import Path

from evenwhen.cli.args import (
    STOP_GRACE_SECONDS,
    add_env_file_arg,
    services_of,
    settings_from,
)
from evenwhen.cli.loading import package_loading
from evenwhen.cli.model_args import (
    PROFILE_ENV_FILE,
    PROVIDER_KEY,
    PROVIDERS_EPILOG,
    add_grant_arg,
    add_judging_models_args,
    add_profile_arg,
)
from evenwhen.cli.printed import PRINTED
from evenwhen.cli.printed_estimate import print_the_estimate, print_the_price
from evenwhen.cli.provider_defaults import network_attempts, resolve_model
from evenwhen.cli.run_dir import recorded_runs_of, the_table
from evenwhen.core.contracts import DEFAULT_JUDGE_MODEL, READINGS_FILE, SELECTIONS_FILE
from evenwhen.evaluation.judge_names import ANSWERED_BY
from evenwhen.evaluation.judging import JUDGED_AT_ONCE
from evenwhen.evaluation.package_records import PackageRecords
from evenwhen.jobs.direct_clients import clients_of
from evenwhen.jobs.judge_again import JudgeRequest, JudgeSettings, NothingToJudge, judge
from evenwhen.runs import artifacts as run_artifacts

#: The status ``judge --answers`` exits with while pages are pending: no
#: error, and a partial report only.
PAGES_PENDING = 3


def judge_request(args: argparse.Namespace) -> JudgeRequest:
    """The judging ``args`` name, with the defaults the environment gives: the judge and the
    brief check where no flag names them, and the label table beside the package where
    ``--labels`` names none."""
    settings = settings_from(
        args, JudgeSettings,
        judge_by_default=str(resolve_model(None, "EVENWHEN_JUDGE_MODEL",
                                           default=DEFAULT_JUDGE_MODEL)),
        brief_check_by_default=os.environ.get("EVENWHEN_BRIEF_CHECK_MODEL") or None,
        chosen=getattr(args, "given", frozenset()))
    run_dir = Path(getattr(args, "run_dir", None) or args.run).resolve()
    into = Path(args.into).resolve() if args.into is not None else None
    return JudgeRequest(settings=settings, run_dir=run_dir, into=into,
                        records=PackageRecords.beside(args.package, the_table(args)),
                        recorded_runs=recorded_runs_of(into or run_dir), grant=args.grant,
                        clients=clients_of(services_of(args), network_attempts),
                        observer=PRINTED, deadline=args.deadline, estimate_only=args.estimate,
                        loading=package_loading(), services=services_of(args))


def add_parser(sub) -> None:
    """``judge``: judge a run whose episodes are on disk."""
    judge = sub.add_parser(
        "judge", epilog=PROVIDERS_EPILOG,
        help="Judge a run whose conversations are already recorded, under the package as it is "
             "now. You pay for the judge's calls and not for the conversations again",
    )
    judge.add_argument("--package", required=True, help="The package the run played")
    judge.add_argument("--run", dest="run", required=True, metavar="DIR",
                       help="The run directory holding the conversations")
    _add_into_args(judge)
    judge.add_argument("--requirements", nargs="+", default=None,
                       help="Judge only these rules and replace their rows in the report this "
                            "judge already wrote, leaving every other rule as it was. Only a "
                            "report judged under this version of Evenwhen is built on: the same "
                            "commit, prompt version and package, and the same models. Otherwise "
                            "every rule is judged in full, the earlier report is kept under "
                            "set_aside/, and a note says so. Where there is no report under this "
                            "package version yet, as after a rule is rewritten, the report holds "
                            "only these rules, and says so")
    judge.add_argument("--sample", dest="selection", default=None, metavar="ID",
                       help="Ask only the pairs in a sample recorded beside the table, by the ID "
                            "`label` prints. The model answers each on its prompt whatever the "
                            "code would decide, none of the code runs, and its answer is the "
                            "result. The report is written beside the run's own, never in its "
                            "place. Can't be combined with --requirements")
    judge.add_argument("--labels", dest="readings", default=None, metavar="PATH",
                       help="The label table this judging appends its models' answers to "
                            f"(default: {READINGS_FILE} beside the package). --sample's sample is "
                            f"read from {SELECTIONS_FILE} beside it. A second pass keeps its own "
                            "in the run's directory")
    add_judging_models_args(judge)
    _add_answers_args(judge)
    judge.add_argument("--max-parallelism", type=int, default=JUDGED_AT_ONCE,
                       help="Calls to the judging models at once, from one shared pool (default: "
                            "%(default)s)")
    judge.add_argument("--estimate", action="store_true",
                       help="Estimate what judging costs in model calls: the judge's calls on "
                            "every prompt the rules need on the run's conversations that isn't "
                            "answered yet. Then exit without spending")
    add_env_file_arg(judge, holding=PROVIDER_KEY, otherwise=PROFILE_ENV_FILE)
    add_profile_arg(judge)
    add_grant_arg(judge)
    judge.add_argument(
        "--deadline-seconds", type=float, default=1800,
        help="Wall-clock limit for the whole command (default: 1800). When it passes, judging "
             "sends no more prompts, keeps the answers so far in answers.json, writes no report "
             "and exits 1. Run `judge` again to finish, paying only for prompts not answered yet. "
             f"A judging that hasn't stopped {STOP_GRACE_SECONDS:g}s later prints every thread's "
             "stack and exits. In-flight external actions and charges may be unknown")
    judge.set_defaults(func=run)


def _add_into_args(judge) -> None:
    """The flags that copy a recorded run into a new directory to judge it
    there: the directory, how much of the recording, and its mutant."""
    judge.add_argument("--into", default=None, metavar="DIR",
                       help="Copy the recorded run named by --run, of any schema, into this new "
                            "directory and judge it there with the current Evenwhen and package, "
                            "playing nothing. Its turns and snapshots are converted to the "
                            "current format, nothing else is copied, and --run is left untouched. "
                            "Refused, by name, if the recording lacks what a prompt needs. Run "
                            "the same command again to resume")
    judge.add_argument("--conversations", dest="episodes", type=int, default=None, metavar="N",
                       help="With --into: copy only the first N conversations of the recorded run")
    judge.add_argument("--mutant-of", default=None, metavar="VERSION",
                       help="With --into: declare the recorded agent a mutant of the agent version "
                            "named here, for a recording that has an injected fault and does "
                            "not say so. Its own version is the one the recording names")
    judge.add_argument("--breaks", nargs="+", default=None, metavar="REQUIREMENT",
                       help="With --into and --mutant-of: the rules the mutant breaks, each by "
                            "its name in the package")


def _add_answers_args(judge) -> None:
    """The flags of judging from an answers file in place of a model."""
    judge.add_argument("--answers", default=None, metavar="FILE",
                       help="Judge with no model: take each prompt's reply from this JSONL file, "
                            "one {\"prompt_sha256\": <fingerprint>, \"reply\": {...}} per "
                            "line. Prompts the file doesn't answer yet are written to "
                            f"{run_artifacts.PAGES} beside the run, the report is partial, and the "
                            f"command exits {PAGES_PENDING}. Answer them in the file "
                            "and judge again until none are pending")
    judge.add_argument("--lint", action="store_true",
                       help="With --answers: read the file as judging would, against the prompts "
                            f"pending in {run_artifacts.PAGES} beside the run, write nothing, and "
                            "print each problem with its file, line and prompt: a line that isn't "
                            "an answer, a prompt answered twice, a pending prompt with no answer, "
                            "a reply its prompt doesn't accept, a quote not found under the label "
                            "it names, and each answer the pass would ignore. Exit 1 if judging "
                            "would refuse the file or leave a prompt unanswered")
    judge.add_argument("--answered-by", default=None, metavar="NAME",
                       help="Who answered the answers file, as the report's flags will name them "
                            f"(default: {ANSWERED_BY})")


def run(args: argparse.Namespace) -> None:
    """``judge``: judge the run ``args`` name, print what it comes to, and exit 1 where it
    stopped short, or :data:`PAGES_PENDING` while prompts of its answers file are pending."""
    request = judge_request(args)
    try:
        result = judge(request)
    except NothingToJudge as nothing:
        raise SystemExit(nothing.cli_text) from None
    if result.estimate is not None and request.services.rate_card is not None:
        print_the_price(result.estimate)
    elif result.estimate is not None:
        print_the_estimate(result.estimate, result.standing)
    if result.pending:
        raise SystemExit(PAGES_PENDING)
    if result.failed:
        raise SystemExit(1)
