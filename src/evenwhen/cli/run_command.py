"""``run``: a package's scenarios played between the agent and the simulated user, and judged
(:mod:`evenwhen.jobs.play`)."""
from __future__ import annotations

import argparse
import os

from evenwhen.cli.args import services_of
from evenwhen.cli.env_profile import Profile
from evenwhen.cli.loading import package_loading
from evenwhen.cli.model_args import (
    add_cost_args,
    add_profile_arg,
    profile_settings,
)
from evenwhen.cli.printed import PRINTED
from evenwhen.cli.printed_estimate import print_the_estimate
from evenwhen.cli.run_dir import recorded_runs_of
from evenwhen.core.contracts import DEFAULT_JUDGE_MODEL
from evenwhen.core.model_clients import DEFAULT_VOICE
from evenwhen.core.provider_transport import default_network_attempts
from evenwhen.episodes.receiver import DEFAULT_PORT as DEFAULT_SPANS_PORT
from evenwhen.episodes.receiver import Receiver
from evenwhen.episodes.settings import DEFAULT_MAX_CALL_SECONDS
from evenwhen.jobs.models import DEFAULT_MODEL
from evenwhen.jobs.play import play
from evenwhen.jobs.play_settings import (
    DEFAULT_MAX_PARALLELISM,
    DEFAULT_MAX_TURNS,
    NoAgentVersion,
    PlayRequest,
    PlaySettings,
)
from evenwhen.runs import lineage


def play_request(args: argparse.Namespace, profile: Profile) -> PlayRequest:
    """The run ``args`` name, with every other setting from ``profile``."""
    settings = profile_settings(args, profile, PlaySettings)
    run_dir = lineage.run_dir(args.out_dir)
    otlp_port = profile.settings.get("otlp_port")
    return PlayRequest(settings=settings, run_dir=run_dir, recorded_runs=recorded_runs_of(run_dir),
                       variables=os.environ.get,
                       clients=services_of(args).clients(default_network_attempts),
                       observer=PRINTED,
                       spans=lambda wait: _receiver(otlp_port, wait),
                       deadline=args.deadline, estimate_only=args.estimate,
                       max_cost=args.max_cost, loading=package_loading(),
                       services=services_of(args))


def _receiver(port: int | None, wait: float) -> Receiver:
    """The receiver of the agent's spans, listening, waiting ``wait`` seconds for a
    conversation's spans: on ``port``, refusing the run where it is taken; where it names none,
    on :data:`DEFAULT_SPANS_PORT`, or on another free port, said on stderr, where that one is
    taken."""
    if port is not None:
        return Receiver(port, wait_seconds=wait).start()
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
        "run",
        help="Play every scenario (or --scenarios), --per-scenario times, between the agent and "
             "the simulated user, each on a fresh account, and check every rule on each")
    cmd.add_argument("--package", default=None,
                     help="A package directory (with --resume, the one the run played, read from "
                          "its lineage)")
    cmd.add_argument("--out-dir", required=True,
                     help="The run's own directory, new or empty. Everything it produces goes "
                          "here")
    cmd.add_argument("--resume", action="store_true",
                     help="Resume the run in --out-dir that stopped short: play only the planned "
                          "conversations that didn't finish, under the package, models and "
                          "settings its lineage records, and judge the run unless it was played "
                          "with --no-judge. Refused if the package's files differ from what the "
                          "run recorded, or an option names a different value than the run used")
    cmd.add_argument("--scenarios", nargs="+", default=None,
                     help="Only these scenarios, by name (default: every scenario in the package)")
    cmd.add_argument("--per-scenario", type=int, default=1, metavar="N",
                     help="Play N conversations of each scenario, each on a fresh account of its "
                          "own (default: 1)")
    cmd.add_argument("--agent-version", default=None, metavar="VERSION",
                     help="A name for the version of the agent under test, recorded on the run: "
                          "its model, settings and backend")
    cmd.add_argument(
        "--origin", default=None, metavar="ORIGIN",
        help="Reach the agent and every test hook in registration.json at this origin, a scheme, "
             "a host and a port such as http://127.0.0.1:8402, in place of the ones the file "
             "gives, keeping each path. The run records the addresses it reached, and its report "
             "says where the agent was reached")
    cmd.add_argument("--simulated-user-model", dest="counterpart_model", default=None,
                     metavar="MODEL",
                     help=f"The model that plays the simulated user from its brief (default: "
                          f"{DEFAULT_MODEL}; on a spoken run, a live speech model)")
    cmd.add_argument("--judge-model", default=None, metavar="MODEL",
                     help="The LLM judge: the model that reads a rule's statement against the "
                          f"conversation wherever its code calls judge() (default: "
                          f"{DEFAULT_JUDGE_MODEL})")
    cmd.add_argument("--spoken", action="store_true",
                     help="Play spoken conversations over the package's voice endpoint, speaks, "
                          "where agent.py declares reply beside it. A package that declares only "
                          "speaks plays spoken conversations anyway")
    cmd.add_argument("--voice", default=DEFAULT_VOICE, metavar="NAME",
                     help="The voice of a spoken run's simulated user, as its model names it "
                          f"(default: {DEFAULT_VOICE})")
    cmd.add_argument("--max-turns", type=int, default=DEFAULT_MAX_TURNS, metavar="N",
                     help="Limit on the turns of a text conversation, counting the agent's and "
                          f"the simulated user's (default: {DEFAULT_MAX_TURNS})")
    cmd.add_argument("--max-call-seconds", type=float, default=DEFAULT_MAX_CALL_SECONDS,
                     metavar="SECONDS",
                     help="Limit on how long a spoken conversation's call lasts. A call that "
                          "hits it is judged on what came before the stop (default: "
                          f"{DEFAULT_MAX_CALL_SECONDS:g})")
    cmd.add_argument("--max-parallelism", type=int, default=DEFAULT_MAX_PARALLELISM, metavar="N",
                     help=f"Conversations played at once (default: {DEFAULT_MAX_PARALLELISM})")
    cmd.add_argument("--no-judge", action="store_true",
                     help="Play and record the conversations without judging them. `judge` "
                          "judges them later")
    add_cost_args(cmd, what="the run's model calls")
    add_profile_arg(cmd)
    cmd.set_defaults(func=run)


def run(args: argparse.Namespace) -> None:
    """``run``: play the run ``args`` name, print what it comes to, and exit 1 where it stopped
    short or measured nothing."""
    if args.no_judge and args.judge_model is not None:
        raise SystemExit("error: --judge-model names a judge, but --no-judge judges with none")
    request = play_request(args, args.profile_read)
    try:
        result = play(request)
    except NoAgentVersion as missing:
        raise SystemExit(missing.cli_text) from None
    if result.estimate is not None:
        print_the_estimate(result.estimate, verb="play", as_json=args.json)
    if result.failed:
        raise SystemExit(1)
