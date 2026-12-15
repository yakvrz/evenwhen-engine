"""``init``: a package scaffolded for an example order agent, with mocks of
the store's systems beside it; one that reaches the author's own chat agent; or a
kit for a common kind of agent."""
from __future__ import annotations

import argparse
from pathlib import Path

from evenwhen.cli.args import delegate as _delegate
from evenwhen.package import skeleton
from evenwhen.package.agent_kinds import AGENT_KINDS
from evenwhen.package.kits import KITS


def add_parser(sub) -> None:
    init = sub.add_parser(
        "init",
        help="Scaffold a package that reaches your own chat agent, with --agent; for an example "
             "order agent, with mocks of the store's systems beside it; or from a kit, with --kit")
    init.add_argument("directory", metavar="DIR", nargs="?",
                      help="The package's directory, named for the package: lowercase letters, "
                           "digits and underscores, starting with a letter, such as bank_evals. "
                           "It's created and never overwritten. The mocks are written beside "
                           "it, in DIR-mocks")
    init.add_argument("--agent", nargs="?", const="", metavar="KIND",
                      help="Write a package that reaches your own chat agent as it is, with two "
                           "rules and two scenarios that work with any agent, and no mocks. The "
                           "kind is how the agent is served. Without one, list the kinds")
    init.add_argument("--voice", action="store_true",
                      help="Scaffold the order agent reached on a call: registration.json "
                           "declares its voice endpoint and the same test hooks, and the agent "
                           "speaks first. The mocks beside the package are the store's staging "
                           "API, the test hooks, the agent service and a live voice line in front "
                           "of it")
    init.add_argument("--kit", nargs="?", const="", metavar="NAME",
                      help="Write the kit of this name instead: the rules a kind of agent "
                           "usually owes, with the figures that differ between companies as "
                           "parameters, the scenarios that press them and the library rules it "
                           "takes, for you to adapt to your own agent. Its README.md says what to "
                           "set. Without a name, list the kits")
    init.set_defaults(func=run)


def run(args: argparse.Namespace) -> None:
    """Write the scaffold, the package for a kind of agent or the kit, then say where its
    walkthrough is; with ``--kit`` or ``--agent`` and no name, list what each writes. The
    anticipated refusals — a name that is not snake_case, and a file already there — go through
    `_delegate` for the CLI's own one-line `error:` rather than a traceback."""
    if args.kit == "":
        for kit in KITS.values():
            print(f"{kit.name}: {kit.summary}")
        print("\n`evenwhen init <dir> --kit <name>` writes one into <dir>.")
        return
    if args.agent == "":
        for one in AGENT_KINDS.values():
            print(f"{one.name}: {one.summary}")
        print("\n`evenwhen init <dir> --agent <kind>` writes a package that reaches one.")
        return
    if args.directory is None:
        raise SystemExit("error: name the package's directory: `evenwhen init <dir>`")
    if args.agent is not None:
        _write_agent_kind(args)
        return
    if args.kit is not None:
        _write_kit(args)
        return
    written = _delegate(skeleton.write, args.directory,
                        skeleton.VOICE if args.voice else skeleton.CHAT, catch=ValueError)
    for path in written:
        print(f"wrote {path}")
    package = Path(args.directory)
    systems = ("staging API, agent service and voice line" if args.voice
               else "staging API, agent service and test hooks")
    print(f"\n{package.resolve().name} is scaffolded, and the mocks of its {systems} "
          f"are beside it. {package / skeleton.README} walks through validating it and "
          "running it against them, step by step.")
    if args.voice:
        print("Evenwhen also publishes ready-made rules for what every call shares, such as who "
              "speaks when, silences, pace and keeping one voice, which apply only where a "
              "package takes them: `evenwhen standards \"Spoken conversation\"` lists their "
              "versions, and naming a version gives each rule's sentence.")
    else:
        print("For a package that reaches your own chat agent, use `evenwhen init <dir> --agent "
              "<kind>`; `evenwhen init --agent` lists the kinds.")


def _write_agent_kind(args: argparse.Namespace) -> None:
    if args.voice or args.kit is not None:
        raise SystemExit("error: --agent is given without --voice and --kit, which each write a "
                         "package of their own")
    if args.agent not in AGENT_KINDS:
        raise SystemExit(f"error: there is no kind {args.agent!r}; the kinds are "
                         f"{', '.join(AGENT_KINDS)}, and `evenwhen init --agent` lists them")
    written = _delegate(skeleton.write, args.directory, AGENT_KINDS[args.agent].scaffold,
                        catch=ValueError)
    for path in written:
        print(f"wrote {path}")
    package = Path(args.directory)
    print(f"\n{package.resolve().name} reaches {AGENT_KINDS[args.agent].summary}. Set what the top "
          f"of {package / 'agent.py'} names, start your agent, and check the connection:\n"
          f"  evenwhen validate --package {package} --connect")


def _write_kit(args: argparse.Namespace) -> None:
    if args.voice:
        raise SystemExit("error: a kit is written without --voice, which scaffolds the order "
                         "agent on a call")
    if args.kit not in KITS:
        raise SystemExit(f"error: there is no kit {args.kit!r}; the kits are "
                         f"{', '.join(KITS)}, and `evenwhen init --kit` lists them")
    written = _delegate(skeleton.write, args.directory, KITS[args.kit].scaffold,
                        catch=ValueError)
    for path in written:
        print(f"wrote {path}")
    package = Path(args.directory)
    print(f"\n{package.resolve().name} holds the {args.kit} kit. {package / skeleton.README} "
          "lists what to set and map before it reaches your agent.")
