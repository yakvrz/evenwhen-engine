"""``run``: a package's scenarios played between the agent and the
counterpart, and judged (:mod:`evenwhen.jobs.play`)."""
from __future__ import annotations

import argparse
import os

from evenwhen.cli.args import (
    ENVIRONMENT_VARIABLES,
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
    add_force_arg,
    add_grant_arg,
    add_judging_models_args,
    add_profile_arg,
    add_simulated_user_args,
    add_speaking_args,
)
from evenwhen.cli.printed import PRINTED
from evenwhen.cli.printed_estimate import print_the_estimate, print_the_price
from evenwhen.cli.provider_defaults import (
    default_max_parallelism,
    network_attempts,
    resolve_model,
)
from evenwhen.cli.run_dir import recorded_runs_of, the_records_of
from evenwhen.core.contracts import DEFAULT_JUDGE_MODEL, READINGS_FILE
from evenwhen.core.refusal import cli_text_of
from evenwhen.episodes.receiver import DEFAULT_PORT as DEFAULT_OTLP_PORT
from evenwhen.episodes.receiver import DEFAULT_PORT as DEFAULT_SPANS_PORT
from evenwhen.episodes.receiver import DEFAULT_WAIT_SECONDS as DEFAULT_SPANS_WAIT
from evenwhen.episodes.receiver import Receiver
from evenwhen.episodes.settings import DEFAULT_COUNTERPART_ATTEMPTS
from evenwhen.evaluation.judging import JUDGED_AT_ONCE
from evenwhen.jobs.direct_clients import clients_of
from evenwhen.jobs.models import DEFAULT_MODEL
from evenwhen.jobs.play import play
from evenwhen.jobs.play_settings import NoAgentVersion, PlayRequest, PlaySettings
from evenwhen.runs import lineage

#: Where the model that plays the counterpart is named, where
#: ``--simulated-user-model`` does not name one.
COUNTERPART_MODEL_ENV = "EVENWHEN_SIMULATED_USER_MODEL"


def counterpart_attempts() -> int:
    """How many times the simulated user's model is asked for one turn:
    ``EVENWHEN_SIMULATED_USER_ATTEMPTS``, read as each turn begins, and
    :data:`~evenwhen.episodes.settings.DEFAULT_COUNTERPART_ATTEMPTS` where it is unset or empty."""
    return int(os.environ.get("EVENWHEN_SIMULATED_USER_ATTEMPTS") or DEFAULT_COUNTERPART_ATTEMPTS)


def play_request(args: argparse.Namespace) -> PlayRequest:
    """The run ``args`` name, with the defaults the environment gives: the judge, the brief
    check and the simulated user's model where no flag names them, and the label table beside
    the package where ``--labels`` names none."""
    settings = settings_from(
        args, PlaySettings,
        judge_by_default=str(resolve_model(None, "EVENWHEN_JUDGE_MODEL",
                                           default=DEFAULT_JUDGE_MODEL)),
        brief_check_by_default=os.environ.get("EVENWHEN_BRIEF_CHECK_MODEL") or None,
        counterpart_by_default=str(resolve_model(None, COUNTERPART_MODEL_ENV,
                                                 default=DEFAULT_MODEL)),
        chosen=getattr(args, "given", frozenset()),
        unchosen_route=getattr(args, "ambient_api_base_url", None),
        counterpart_attempts=counterpart_attempts)
    run_dir = lineage.run_dir(args.out_dir)
    return PlayRequest(settings=settings, run_dir=run_dir, records=the_records_of(args.readings),
                       recorded_runs=recorded_runs_of(run_dir), variables=os.environ.get,
                       grant=getattr(args, "grant", None),
                       clients=clients_of(services_of(args), network_attempts), observer=PRINTED,
                       spans=lambda wait: _receiver(args.otlp_port, wait),
                       deadline=args.deadline, estimate_only=args.estimate,
                       loading=package_loading(), services=services_of(args))


def _receiver(port: int | None, wait: float) -> Receiver:
    """The receiver of the agent's spans, listening, waiting ``wait`` seconds for a
    conversation's spans: on ``port``, refusing the run where it is taken; where it names none,
    on :data:`DEFAULT_SPANS_PORT`, or on another free port, said on stderr, where that one is
    taken."""
    if port is not None:
        try:
            return Receiver(port, wait_seconds=wait).start()
        except ValueError as exc:
            raise SystemExit(f"error: {cli_text_of(exc)}") from exc
    try:
        return Receiver(DEFAULT_SPANS_PORT, wait_seconds=wait).start()
    except ValueError:
        receiver = Receiver(0, wait_seconds=wait).start()
    PRINTED.status(f"note: port {DEFAULT_SPANS_PORT} is taken, so the run listens for the agent's "
                   f"spans on port {receiver.port}. Point the agent's exporter at "
                   f"{receiver.endpoint}", quotes=False)
    return receiver


def add_parser(sub) -> None:
    """``run``: play the scenarios and judge them."""
    cmd = sub.add_parser(
        "run", epilog=PROVIDERS_EPILOG,
        help="Play every scenario (or --scenarios), --per-scenario times, between the agent and "
             "the simulated user, each on a fresh account, and check every rule on each"
    )
    cmd.add_argument("--package", default=None,
                     help="A package directory (with --resume, the one the run played, read from "
                          "its lineage)")
    cmd.add_argument("--out-dir", required=True,
                     help="The run's own directory. Everything it produces goes here")
    cmd.add_argument("--labels", dest="readings", default=None, metavar="PATH",
                     help="The label table its judging appends its models' answers to (default: "
                          f"{READINGS_FILE} beside the package). A second pass keeps its own in "
                          "the run's directory")
    cmd.add_argument("--resume", action="store_true",
                     help="Resume the run in --out-dir that stopped at its deadline or at a "
                          "failed connection check: play only the planned conversations that "
                          "didn't finish, under the package, models and flags its lineage "
                          "records, and judge the run unless it was played with --no-judge. "
                          "Refused if the package's files differ from what the run recorded, or a "
                          "flag names a different value than the run used")
    cmd.add_argument("--scenarios", nargs="+", default=None,
                     help="Only these scenarios, by name (default: every scenario in the package)")
    cmd.add_argument("--per-scenario", type=int, default=1, metavar="N",
                     help="Play N conversations of each scenario, each on a fresh account of its "
                          "own (default: 1)")
    _add_agent_args(cmd)
    add_simulated_user_args(cmd)
    add_judging_models_args(cmd)
    cmd.add_argument("--spoken", action="store_true",
                     help="Play spoken conversations over the package's voice endpoint, speaks, "
                          "where agent.py declares reply beside it. A package that declares only "
                          "speaks plays spoken conversations anyway")
    add_speaking_args(cmd)
    cmd.add_argument("--max-turns", type=int, default=32,
                     help="Limit on the turns of a text conversation, counting the agent's and "
                          "the simulated user's. A spoken conversation is limited by "
                          "--max-call-seconds instead")
    cmd.add_argument("--max-parallelism", type=int, default=default_max_parallelism(),
                     help="Conversations played at once. The run's judging has its own limit, "
                          "--judging-max-parallelism")
    cmd.add_argument("--judging-max-parallelism", type=int, default=JUDGED_AT_ONCE,
                     help="Calls to the judging models at once while the run judges, from one "
                          "shared pool (default: %(default)s). Lower it if your key is "
                          "rate-limited")
    _add_spans_args(cmd)
    cmd.add_argument("--no-judge", action="store_true",
                     help="Play and record the conversations without judging them: no judge is "
                          "named, and the estimate and the budget cover the playing alone. "
                          "`judge` judges them later, with a judge model or --answers")
    cmd.add_argument("--estimate", action="store_true",
                     help="Say what the run's model calls are likely to cost, what a budget must "
                          "cover and the most they can cost, then exit without spending")
    add_env_file_arg(cmd, holding=f"{PROVIDER_KEY}, and {ENVIRONMENT_VARIABLES}",
                     otherwise=PROFILE_ENV_FILE)
    add_profile_arg(cmd)
    add_force_arg(cmd)
    add_grant_arg(cmd)
    cmd.add_argument(
        "--deadline-seconds", type=float, default=1800,
        help="Wall-clock limit for the whole command (default: 1800). Once a few conversations "
             "have finished, the run reports when its playing should end at the current pace. "
             "When the limit passes, the run starts no more conversations, stops those in "
             "progress, records the finished ones as a run that `judge`, `cost` and `verify` can "
             "read, and exits 1. --resume plays the rest. If the limit passes during judging, "
             "judging stops and writes no report, and `judge` finishes it. A run that hasn't "
             f"stopped {STOP_GRACE_SECONDS:g}s later prints every thread's stack and exits. "
             "In-flight external actions and charges may be unknown")
    cmd.set_defaults(func=run)


def _add_agent_args(cmd) -> None:
    """The flags that say which agent ``run`` plays: its version, where it is
    reached, and whether it is a mutant and of what."""
    cmd.add_argument("--agent-version", default=None, metavar="VERSION",
                     help="A name for the version of the agent under test, recorded on the run: "
                          "its model, settings and backend")
    cmd.add_argument(
        "--origin", default=None, metavar="ORIGIN",
        help="Reach the agent and every test hook in registration.json at this origin, a scheme, "
             "a host and a port such as http://127.0.0.1:8402, in place of the ones the file "
             "gives, keeping each path. registration.json isn't part of the package version, "
             "so the version stays the same. The run records the addresses it reached in its own "
             "registration.json, and its report says where the agent was reached")
    cmd.add_argument("--mutant-of", default=None, metavar="VERSION",
                     help="Declare this agent a mutant: a copy of the agent version named here, "
                          "changed on purpose to break the rules --breaks names, and deployed "
                          "separately. The report says where a rule it breaks was flagged. "
                          "`calibrate` says where the fault triggered and was detected")
    cmd.add_argument("--breaks", nargs="+", default=None, metavar="REQUIREMENT",
                     help="The rules the mutant declared by --mutant-of breaks, each by its name "
                          "in the package")


def _add_spans_args(cmd) -> None:
    """The flags that say how ``run`` listens for the agent's spans."""
    cmd.add_argument("--otlp-port", type=int, default=None,
                     help="The port on 127.0.0.1 where the run listens for the spans the agent "
                          "exports over OTLP/HTTP, for a package that declares tools. A port you "
                          f"name that's taken stops the run (default: {DEFAULT_OTLP_PORT}, beside "
                          "a Collector's own 4318, or another free port, printed, if it's taken)")
    cmd.add_argument("--spans-wait-seconds", type=float, default=DEFAULT_SPANS_WAIT,
                     metavar="SECONDS",
                     help="How long to wait for a conversation's spans after it ends, for an "
                          "exporter that sends in batches. Set it above the batch delay (default: "
                          f"{DEFAULT_SPANS_WAIT:g})")
    cmd.add_argument("--allow-no-spans", action="store_true",
                     help="Carry on if no span from the agent reached the run on its first "
                          "conversation. Without it, a run of a package that declares tools stops "
                          "there, since every rule that reads a tool call would say it did not "
                          "come up. Use it if you know your agent exports no spans")


def run(args: argparse.Namespace) -> None:
    """``run``: play the run ``args`` name, print what it comes to, and exit 1 where it stopped
    short or measured nothing."""
    request = play_request(args)
    try:
        result = play(request)
    except NoAgentVersion as missing:
        raise SystemExit(missing.cli_text) from None
    if result.estimate is not None and request.services.rate_card is not None:
        print_the_price(result.estimate)
    elif result.estimate is not None:
        print_the_estimate(result.estimate, result.standing)
    if result.failed:
        raise SystemExit(1)
