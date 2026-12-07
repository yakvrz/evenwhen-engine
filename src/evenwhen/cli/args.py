"""Shared argparse plumbing for the CLI: the argument groups that recur across commands (the
run selector, the env-file and JSON flags), the settings a command's options name, the services
its caller supplies of Evenwhen's side, a stage's anticipated refusal said in one line, and how
long a run past its deadline has to stop. The
flags of the commands that play and judge are in ``cli.model_args``.

Defining each group once keeps a flag identical across the commands that take it, and makes a
new command take it correctly by construction rather than by copy-paste. The vocabulary rules
these helpers exist to enforce:

* **One spelling per concept.** A run is the positional ``run``. There is no
  second name for it.
* **Every argument carries help.** ``tests/cli/test_help_quality.py`` fails the
  suite otherwise.
* **``--out`` is a file, ``--out-dir`` is a directory.** Both exist on
  purpose; which one a command takes says what it writes.
"""
from __future__ import annotations

import argparse
import dataclasses
from typing import TYPE_CHECKING, Any

from evenwhen.core.refusal import Refusal, cli_text_of

if TYPE_CHECKING:
    from evenwhen.jobs.services import Services


def add_run_arg(parser: argparse.ArgumentParser, *, help: str) -> None:
    """The run selector: a positional taking a durable run_id or a directory path.

    Positional because the run is the command's subject, not a modifier —
    ``show RUN`` reads the way the command is spoken. ``--root`` comes along
    because a run_id is only resolvable against a discovery root."""
    parser.add_argument("run", help=help)
    add_root_arg(parser)


def add_root_arg(parser: argparse.ArgumentParser, *, help: str | None = None) -> None:
    parser.add_argument(
        "--root", default=".",
        help=help or (
            "Directory to find a run ID under (default: the current directory)"
        ),
    )


#: What the variables an env file holds are for, by what a command does.
ENVIRONMENT_VARIABLES = "the variables environment.py uses"


def add_env_file_arg(parser: argparse.ArgumentParser, *, holding: str,
                     otherwise: str = ".env") -> None:
    parser.add_argument("--env-file", action="append", default=None, metavar="PATH",
                        help=f"File of KEY=VALUE variables to load instead of .env: {holding}. "
                             "Repeat to load several, such as your application's file and the "
                             "package's; a later file overrides an earlier one. Without it, "
                             f"{otherwise} is loaded. A real environment variable always overrides "
                             "every file, and nothing from a file is printed")

def env_files_from_argv(argv: list[str], otherwise: str = ".env") -> list[str]:
    """The env files an invocation loads, earliest first: those its
    ``--env-file`` flags name, else ``otherwise``."""
    pre = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    pre.add_argument("--env-file", action="append", default=None)
    known, _ = pre.parse_known_args(argv)
    return known.env_file or [otherwise]


def add_json_arg(parser: argparse.ArgumentParser, *, what: str = "the report") -> None:
    parser.add_argument(
        "--json", action="store_true", help=f"Print {what} as JSON instead of text"
    )


def settings_from(args: argparse.Namespace, kind: type, **given: Any) -> Any:
    """The settings of ``kind``, a dataclass, that ``args`` name, each field by the option of its
    name, with ``given`` beside them; a field no option names keeps its default."""
    named = {field.name: getattr(args, field.name) for field in dataclasses.fields(kind)
             if hasattr(args, field.name)}
    return kind(**{**named, **given})


def services_of(args: argparse.Namespace) -> Services:
    """What the command's caller supplies of Evenwhen's side
    (:class:`~evenwhen.jobs.services.Services`); refused where it supplies nothing."""
    services = getattr(args, "services", None)
    if services is None:
        raise Refusal(f"this install reaches no service of Evenwhen's, so `evenwhen "
                      f"{args.command}` can't run here")
    return services


def delegate(fn, *args, catch, **kwargs):
    """Call a stage's entry point and convert a named, anticipated exception into
    ``SystemExit`` of ``error:`` and its text (:func:`~evenwhen.core.refusal.cli_text_of`) — a
    clean one-line message instead of a raw
    traceback. Returns the call's result, so a caller that needs it still gets
    it.

    Deliberately not redundant with a parser's catch-all: ``SystemExit`` is a
    ``BaseException``, so it is never caught by ``except Exception`` — it
    propagates straight out and skips both the ``type(exc).__name__`` prefix and
    the ``EVENWHEN_DEBUG`` traceback hint that catch-all adds. Per-command
    gates like this exist precisely to give a handful of expected failure modes a
    quieter, more specific message; anything not listed in ``catch`` still falls
    through to the catch-all."""
    try:
        return fn(*args, **kwargs)
    except catch as exc:
        raise SystemExit(f"error: {cli_text_of(exc)}") from None


#: How long after its deadline a run has to stop and write its record before
#: the process is exited outright.
STOP_GRACE_SECONDS = 30.0
