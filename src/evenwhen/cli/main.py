"""The ``evenwhen`` command: writing a package, checking a run's evidence,
and playing a package's scenarios against the agent and judging them.

A command that plays or judges reads its profile and its env files before
its parser is built, since the provider defaults are read while it is, and
refuses an ``EVENWHEN_API_BASE_URL`` the shell left set before anything runs
(:func:`_play_or_judge`); every other command loads its env files and runs.

A command's module is loaded only when that command runs, or when the whole
command tree is asked for, by ``--help``, a mistyped command or none. A command
whose module this install doesn't hold is listed as not part of it, and refused.
"""
from __future__ import annotations

import argparse
import contextlib
import difflib
import faulthandler
import importlib
import importlib.util
import math
import os
import re
import sys
import threading
import time
import traceback
from collections.abc import Callable, Collection, Iterator
from contextlib import AbstractContextManager
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import TYPE_CHECKING, Any

from evenwhen.cli.args import STOP_GRACE_SECONDS, env_files_from_argv
from evenwhen.cli.dotenv import defined_in_dotenv, load_dotenvs
from evenwhen.core.command_line import spelled_by
from evenwhen.core.refusal import Refusal, RefusedValue

if TYPE_CHECKING:
    from evenwhen.jobs.services import Services

#: The commands that play and judge, in the order the command tree lists
#: them: an invocation of one runs through :func:`_play_or_judge`.
PLAYING_AND_JUDGING = ("budget", "run", "judge", "label", "calibrate", "approve",
                       "compare", "cost", "health")

#: The commands that write and check a package, which price nothing: no rate card is declared
#: for them.
WRITING_A_PACKAGE = ("init", "validate", "tools", "skills", "standards")

#: The engine's distribution, which holds all of it.
ENGINE_DISTRIBUTION = "evenwhen-engine"
#: The distribution that holds only what writing and checking a package takes, and the
#: ``evenwhen`` command, beside the full one.
AUTHORING_DISTRIBUTION = "evenwhen-authoring"


def _version() -> str:
    """The installed distribution's version, the full one's or the authoring one's, which names
    the commit it was built from unless it was built at a release tag, else the source tree's
    commit."""
    for distribution in (ENGINE_DISTRIBUTION, AUTHORING_DISTRIBUTION):
        try:
            return version(distribution)
        except PackageNotFoundError:
            pass
    tree = Path(__file__).resolve().parents[3]
    if (tree / "pyproject.toml").is_file():
        from evenwhen.runs.code_revision import source_version

        return f"{source_version(tree)} (running from source)"
    return "unknown (running from source)"


class _SuggestingParser(argparse.ArgumentParser):
    """An ArgumentParser that answers a mistyped command with the nearest real one,
    and takes an option only spelled whole.

    argparse's own message for an unknown subcommand lists every choice inline —
    unreadable at 20 top-level entries, and it still leaves the operator to spot their
    own typo. An abbreviated option is refused, never read as the option it begins:
    `--env-file` is read before the parser is built, by its whole spelling, so an
    abbreviation of it would be accepted here and do nothing.
    Subparsers inherit the parser class from their parent, so defining this once on
    the root gives the same behaviour inside every namespace."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        kwargs.setdefault("allow_abbrev", False)
        super().__init__(*args, **kwargs)

    def error(self, message: str) -> None:  # type: ignore[override]
        match = re.search(r"invalid choice: '([^']*)'", message)
        if match:
            typed = match.group(1)
            choices: list[str] = []
            for action in self._actions:
                if isinstance(action, argparse._SubParsersAction):
                    choices = list(action.choices)
                    break
            close = difflib.get_close_matches(typed, choices, n=3, cutoff=0.5)
            prog = self.prog
            lines = [f"{prog}: error: no command {typed!r}"]
            if close:
                lines.append("did you mean:  " + "   ".join(close))
            lines.append(f"run `{prog} --help` for the full list")
            self.exit(2, "\n".join(lines) + "\n")
        super().error(message)


# ---------------------------------------------------------------------------
# The command tree.
#
# Verbs, flat. A command is a thing you do, and what it does it to is a flag
# or a positional: `--package` for a package, the run itself where the run is
# the subject. A namespace would put the subject in front of the verb and make
# the daily path two words deep for nothing.
# ---------------------------------------------------------------------------

#: Each command by the module that holds it, in the order the command tree lists them: writing
#: a package, checking a run, and playing and judging.
COMMANDS = {name: f"evenwhen.cli.{module}" for name, module in (
    ("init", "init"), ("validate", "validate"), ("tools", "tools"), ("skills", "skills"),
    ("standards", "standards"),
    ("ls", "ls"), ("show", "show"), ("verify", "verify"), ("recheck", "recheck"),
    ("report", "report"), ("export", "export"),
    ("budget", "budget"), ("run", "run_command"), ("judge", "judge"), ("label", "label"),
    ("calibrate", "calibrate"), ("approve", "approve"), ("compare", "compare"),
    ("cost", "cost"), ("health", "health"))}

#: What ``--help`` says of a command this install doesn't hold.
NOT_INSTALLED = "Not part of this install"

_DESCRIPTION = """\
Test an AI agent against its requirements: write them as a package of rules, play
the package's scenarios against the agent, and read which rules were flagged, with
evidence anyone can check.

  evenwhen init <dir>
      scaffold a package
  evenwhen validate --package <pkg>
      check a package before anything runs
  evenwhen recheck <run> --package <pkg>
      check a run's results against its evidence, with no model

Writing a package:    init  validate  tools  skills  standards
Checking a run:       ls  show  verify  recheck  report  export
Playing and judging:  budget  run  judge  label  calibrate  approve  compare  cost
                      health
"""

_EPILOG = "Environment: EVENWHEN_DEBUG=1 prints full tracebacks."


def build_parser(commands: Collection[str] | None = None) -> argparse.ArgumentParser:
    """The command tree: every command, or those ``commands`` names alone. Each command's
    module is loaded as its options are added; a command whose module this install doesn't
    hold is listed as not part of it."""
    parser = _SuggestingParser(
        prog="evenwhen",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description=_DESCRIPTION,
        epilog=_EPILOG,
    )
    parser.add_argument("--version", action="version", version=f"evenwhen {_version()}")
    sub = parser.add_subparsers(dest="command", required=True, metavar="<command>")
    for name, module in COMMANDS.items():
        if commands is not None and name not in commands:
            continue
        if _installed(name):
            importlib.import_module(module).add_parser(sub)
        else:
            sub.add_parser(name, help=NOT_INSTALLED)
    return parser


def _installed(command: str) -> bool:
    """Whether this install holds the module of ``command``."""
    return importlib.util.find_spec(COMMANDS[command]) is not None


def _named_first(argv: list[str]) -> tuple[str, ...] | None:
    """The command ``argv`` runs, where it is the first word, the only place a command is named
    with nothing before it the root parser reads; None, for the whole tree, otherwise."""
    return (argv[0],) if argv and argv[0] in COMMANDS else None


#: The ``--*-api-base-url`` flags that ``default_api_base_url()`` feeds which the
#: provider-env-trap guard covers as the command line is read. (namespace attribute, flag
#: spelling). The counterpart's is covered by ``run`` once it knows it plays text: a spoken
#: run's counterpart is reached at its own default route, never at the ambient one.
_AMBIENT_API_BASE_URL_FLAGS: tuple[tuple[str, str], ...] = (
    ("judge_api_base_url", "--judge-api-base-url"),
)


def _resolve_run_positional(args: argparse.Namespace) -> None:
    """Resolve the positional ``run`` (a run_id or a path) into ``args.run_dir``.

    The run is the subject of every command that takes one, so it is a positional rather
    than a flag; handlers and stage code keep reading ``args.run_dir``."""
    if getattr(args, "run", None) is None or hasattr(args, "run_dir"):
        return
    from evenwhen.cli.run_dir import resolve_run_positional

    args.run_dir = resolve_run_positional(args.run, getattr(args, "root", "."))


def main(argv: list[str] | None = None, *, services: Services | None = None,
         _process_owned: bool = False) -> int:
    """Dispatch a command, with ``services``, what the caller supplies of Evenwhen's side, None
    where it supplies nothing, which only a command that plays, judges or estimates needs. Only
    the executable entry point owns process termination; embedding callers retain
    responsibility for bounding their own process.

    A command of :data:`PLAYING_AND_JUDGING` runs through
    :func:`_play_or_judge`."""
    argv = list(argv) if argv is not None else sys.argv[1:]
    named = next((one for one in argv if not one.startswith("-")), None)
    if named in COMMANDS and not _installed(named):
        print(f"error: this install of Evenwhen doesn't include `evenwhen {named}`",
              file=sys.stderr)
        return 1
    if named in PLAYING_AND_JUDGING:
        return _play_or_judge(argv, services, process_owned=_process_owned)
    with restoring_the_environment():
        load_dotenvs(env_files_from_argv(argv))
        args = build_parser(_named_first(argv)).parse_args(argv)
        args.services = services
        return dispatch(args)


def _play_or_judge(argv: list[str], services: Services | None, *,
                   process_owned: bool = False) -> int:
    """Run one invocation of a command that plays or judges, with ``services``. Only the
    executable entry point owns process termination (``process_owned``):
    embedding callers retain responsibility for bounding their own
    process."""
    from evenwhen.cli import env_profile
    from evenwhen.cli.provider_defaults import (
        refuse_if_ambient_api_base_url,
        refuse_what_is_not_read,
    )

    argv = list(argv)
    # Read before the invocation's own `--profile`/`--env-file` is loaded: once
    # that has written into `os.environ`, a stale shell export cannot be told
    # from what this command's own profile set, and the guard would refuse a
    # deliberate `--profile`.
    ambient_value = os.environ.get("EVENWHEN_API_BASE_URL")
    # Everything the preload writes into `os.environ` (load_dotenv writes
    # through; a profile overwrites) is restored on exit: a command's own
    # `.env` load would otherwise be the next command's "ambient shell
    # export", and the guard below would refuse it.
    with restoring_the_environment():
        ambient = set(os.environ)
        deliberately_overridden = env_profile.preload_from_argv(argv)
        refuse_what_is_not_read(_set_by_env_file(argv, set(os.environ) - ambient))
        args = build_parser(_named_first(argv)).parse_args(argv)
        refuse_if_ambient_api_base_url(
            argv, args, ambient_value, _AMBIENT_API_BASE_URL_FLAGS,
            deliberately_overridden=deliberately_overridden,
        )
        args.ambient_api_base_url = None if deliberately_overridden else ambient_value
        args.services = services
        if args.command in ("run", "judge"):
            args.func = _under_its_deadline(args.func, argv, process_owned=process_owned)
        return _reached(args)


def _reached(args: argparse.Namespace) -> int:
    """Dispatch a command that plays or judges, as :func:`dispatch` does; where Evenwhen's
    service failed outside a run's pass, which records it, say so and what to do, and fail."""
    from evenwhen.episodes.stops import ServiceFailed

    try:
        return dispatch(args, before=_refuse_a_deadline_that_is_not_one)
    except ServiceFailed as failed:
        print(f"error: {failed.reason}. Nothing more was played or judged: run the command "
              "again once Evenwhen's service answers", file=sys.stderr)
        return 1


def _refuse_a_deadline_that_is_not_one(args: argparse.Namespace) -> None:
    if args.command in ("run", "judge"):
        if not math.isfinite(args.deadline_seconds) or args.deadline_seconds <= 0:
            raise RefusedValue("--deadline-seconds must be finite and positive")


def _under_its_deadline(command: Callable[[argparse.Namespace], None], argv: list[str], *,
                        process_owned: bool) -> Callable[[argparse.Namespace], None]:
    """``command``, ``run`` or ``judge``, run under its deadline, given the options ``argv``
    spells out, and, where the process is owned,
    the deadline armed to exit it."""
    def under(args: argparse.Namespace) -> None:
        from evenwhen.episodes.deadline import Deadline
        from evenwhen.runs.lineage_schema import package_of_run

        args.deadline = Deadline(time.monotonic(), args.deadline_seconds, STOP_GRACE_SECONDS)
        args.given = _given(argv)
        if process_owned:
            run = Path(args.out_dir if args.command == "run" else args.run_dir).resolve()
            _arm_deadline(args.command, args.deadline_seconds,
                          grace=STOP_GRACE_SECONDS, run=str(run),
                          package=package_of_run(run, args.package))
        command(args)
    return under


#: How long after the deadline the C watchdog exits a process no Python
#: thread of which could run to say so.
_DEADLINE_GRACE_SECONDS = 1.0


def _set_by_env_file(argv: list[str], loaded: set[str]) -> dict[str, str]:
    """Each name of ``loaded``, the names this invocation's env files set,
    with the file that set it: the latest of them that defines it."""
    if not loaded:
        return {}
    from evenwhen.cli import env_profile

    profile_path = env_profile.profile_path_from_argv(argv)
    profile = env_profile.load_profile(profile_path) if profile_path is not None else None
    set_by: dict[str, str] = {}
    for path in env_profile.env_files_from_argv(argv, profile):
        for name in loaded & defined_in_dotenv(path):
            set_by[name] = str(path)
    return set_by


def _given(argv: list[str]) -> frozenset[str]:
    """The options ``argv`` spells out, by their destination, as the parser
    reads them, one joined to its value by ``=`` alike; none an option holds
    only by default."""
    parser = build_parser(_named_first(argv))
    for action in _actions(parser):
        action.default = argparse.SUPPRESS
    return frozenset(vars(parser.parse_args(argv))) - {"command", "func"}


def _actions(parser: argparse.ArgumentParser) -> list[argparse.Action]:
    """Every option of ``parser`` and of each of its commands."""
    found = list(parser._actions)
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for command in action.choices.values():
                found += _actions(command)
    return found


def _arm_deadline(command: str, seconds: float, *, grace: float = 0.0,
                  run: str | None = None, package: str = "<package>") -> None:
    """Exit the owned process ``grace`` seconds after its deadline, ``seconds``
    from now, saying so: the deadline passed, every thread's stack, and exit
    status 1. ``run`` and ``judge`` stop themselves at their deadline and
    write what they hold; the exit here is for a process that has not done
    so within ``grace``, and it says how the judging of ``run``, the run's
    directory, is finished, under ``package``.

    A request timeout cannot interrupt an executor join, a stuck worker or
    cleanup, so a timer thread says it and exits the process outright. Where
    no Python thread can run, the C watchdog exits it a grace after,
    printing every stack under its own header of when it fired. Both stay
    armed through cleanup and interpreter-exit waits; ``entrypoint`` exits
    explicitly once the command returns."""
    def expire() -> None:
        sys.stdout.flush()
        late = f", and {command} did not stop within {grace:g}s of it" if grace else ""
        then = (f" If the run's conversations are recorded, `evenwhen judge --package {package} "
                f"--run {run}` finishes the judging." if run else "")
        print(f"{command}: the {seconds:g}s limit from --deadline-seconds passed{late}. Every "
              f"thread's stack follows, and the process exits.{then} In-flight external actions "
              "and charges may be unknown.", file=sys.stderr, flush=True)
        faulthandler.dump_traceback(all_threads=True)
        os._exit(1)

    timer = threading.Timer(seconds + grace, expire)
    timer.daemon = True
    timer.start()
    faulthandler.dump_traceback_later(seconds + grace + _DEADLINE_GRACE_SECONDS, exit=True)


@contextlib.contextmanager
def restoring_the_environment() -> Iterator[None]:
    """Hermetic invocation: everything an invocation writes into
    ``os.environ`` (load_dotenv writes through) is restored on exit, so one
    in-process ``main()`` call can never leave a value for the next."""
    environ_before = dict(os.environ)
    try:
        yield
    finally:
        for key in set(os.environ) - set(environ_before):
            del os.environ[key]
        for key, value in environ_before.items():
            if os.environ.get(key) != value:
                os.environ[key] = value


def dispatch(args: argparse.Namespace,
             before: Callable[[argparse.Namespace], None] | None = None) -> int:
    """Run the command ``args`` names, ``before`` first where one is given,
    with the run it names resolved, each command it names spelled as the caller's command line takes
    it, and the library of standards and the record of calls the caller supplies reached: 0 where it
    finished, 1 where it raised. A :class:`~evenwhen.core.refusal.Refusal` is printed alone,
    anything else with its class."""
    from evenwhen.package.call_record import used as calls_used
    from evenwhen.package.library import used

    services = getattr(args, "services", None)
    try:
        with (_rates_declared(args.command),
              spelled_by(services.command_line if services is not None else None),
              used(services.library if services is not None else None),
              calls_used(services.call_record if services is not None else None)):
            if before is not None:
                before(args)
            _resolve_run_positional(args)
            args.func(args)
    except Exception as exc:
        if os.environ.get("EVENWHEN_DEBUG"):
            traceback.print_exc()
        elif isinstance(exc, Refusal):
            print(f"error: {exc.cli_text}", file=sys.stderr)
        else:
            print(f"error: {type(exc).__name__}: {exc}", file=sys.stderr)
            print("  (set EVENWHEN_DEBUG=1 for full traceback)", file=sys.stderr)
        return 1
    return 0


def _rates_declared(command: str) -> AbstractContextManager[None]:
    """The operator's rate card declared for ``command`` as the environment holds it
    (:func:`~evenwhen.cli.env_profile.declared_rates`); none for a command that writes or checks
    a package, which prices nothing."""
    if command in WRITING_A_PACKAGE:
        return contextlib.nullcontext()
    from evenwhen.cli.env_profile import declared_rates
    from evenwhen.core.model_rates import declared_by

    return declared_by(declared_rates)


def entrypoint(services: Services | None = None) -> None:
    """Own the executable's lifetime, including executor threads after a failure, running the
    command with ``services``, what the caller supplies of Evenwhen's side.

    Python joins executor workers during interpreter shutdown even after
    shutdown(wait=False). Once dispatch and cleanup return, an owned CLI process
    exits without that second wait. Library callers never take this exit path.
    A hard deadline may bypass cleanup; it promises neither external rollback
    nor a complete provider bill. Flushed partial evidence remains inspectable.
    """
    code = 1
    try:
        code = main(services=services, _process_owned=True)
    except KeyboardInterrupt:
        code = 130
    except SystemExit as exc:
        if exc.code is None or isinstance(exc.code, int):
            code = exc.code or 0
        else:
            print(exc.code, file=sys.stderr)
    except BaseException:
        traceback.print_exc()
    finally:
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(code)


if __name__ == "__main__":
    entrypoint()
