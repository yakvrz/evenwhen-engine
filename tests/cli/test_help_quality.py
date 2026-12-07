"""`--help` is the CLI's only always-current documentation. These gates keep it that way.

Three properties:

1. **Every argument carries help text**, the flags typed every day most of all.
2. **Operator-facing text carries no internal references**: backlog ids, `dev/`
   paths, dated "as of" parentheticals. Help describes what a flag does; what
   changed belongs in the changelog.
3. **One shape for "which run"**: every command that acts on one run names it
   `run`.

The first two are enforced over every argument; the third over every command.
"""
from __future__ import annotations

import argparse
import re

import pytest

from parser_tree import command_tree

_TREE = command_tree()
_COMMANDS = sorted(_TREE)
_IDS = [" ".join(p) for p in _COMMANDS]

def _arguments(parser: argparse.ArgumentParser) -> list[argparse.Action]:
    return [a for a in parser._actions
            if not isinstance(a, (argparse._HelpAction, argparse._VersionAction))]


def _name(action: argparse.Action) -> str:
    return action.option_strings[0] if action.option_strings else f"<{action.dest}>"


@pytest.mark.parametrize("path", _COMMANDS, ids=_IDS)
def test_every_argument_is_documented(path):
    """No argument may reach an operator without help. `--help` is where the surface is
    learned, and a blank entry teaches nothing about a flag someone still has to pass."""
    undocumented = [_name(a) for a in _arguments(_TREE[path]) if not (a.help or "").strip()]
    assert not undocumented, (
        f"`evenwhen {' '.join(path)}` has undocumented argument(s): {undocumented}"
    )


# Patterns that mean "this sentence was written for a maintainer, not an operator".
_INTERNAL = (
    (re.compile(r"\bB-\d+"), "a backlog id"),
    (re.compile(r"\bdev/"), "a dev/ path"),
    (re.compile(r"\bR-\d+\b"), "an internal ticket id"),
    (re.compile(r"\(\s*20\d\d-\d\d-\d\d"), "a dated parenthetical"),
)


@pytest.mark.parametrize("path", _COMMANDS, ids=_IDS)
def test_help_text_carries_no_internal_references(path):
    """Help describes behaviour. A reader cannot open a dev doc or look up a backlog
    id, so citing one spends their attention on something they cannot act on."""
    parser = _TREE[path]
    texts = [("<command help>", parser.description or ""), ("<command help>", parser.format_usage())]
    texts += [(_name(a), a.help or "") for a in _arguments(parser)]
    offenders = [
        f"{where}: {reason} in {text.strip()[:90]!r}"
        for where, text in texts
        for pattern, reason in _INTERNAL
        if pattern.search(text)
    ]
    assert not offenders, (
        f"`evenwhen {' '.join(path)}` help cites internal references:\n  "
        + "\n  ".join(offenders)
    )


def test_the_run_is_always_the_same_shape():
    """Every command that acts on one run names it `run` — the `--run` flag, or the
    positional `run` where the run is the subject — so no operator has to ask which
    spelling this one wants."""
    wrong = []
    for path, parser in _TREE.items():
        positionals = [a for a in _arguments(parser) if not a.option_strings]
        for action in positionals:
            if action.dest == "run_dir":
                wrong.append(f"{' '.join(path)}: positional <{action.dest}> should be <run>")
    assert not wrong, "\n".join(wrong)


def test_out_is_a_file_and_out_dir_is_a_directory():
    """Both flags exist on purpose and the distinction carries meaning, so it has to hold
    everywhere: `--out` names a file the command writes, `--out-dir` a directory it fills.
    A command with `--out` alone must therefore describe a file."""
    offenders = []
    for path, parser in _TREE.items():
        for action in _arguments(parser):
            if "--out" in action.option_strings:
                help_text = (action.help or "").lower()
                if "director" in help_text and "file" not in help_text and "path" not in help_text:
                    offenders.append(f"{' '.join(path)}: --out help describes a directory")
            if "--out-dir" in action.option_strings:
                help_text = (action.help or "").lower()
                if not any(word in help_text for word in ("director", "dir ", "where")):
                    offenders.append(f"{' '.join(path)}: --out-dir help does not name a directory")
    assert not offenders, "\n".join(offenders)


def test_top_level_help_stays_readable():
    """The map has to fit on a screen: past that, reading it is worse than guessing,
    and the surface stops being discoverable at all."""
    from evenwhen.cli import main as cli_main

    parser_help = cli_main.build_parser().format_help()
    assert len(parser_help.splitlines()) < 90, (
        f"top-level --help is {len(parser_help.splitlines())} lines — regroup rather than "
        "adding another top-level command"
    )


def test_every_command_the_top_level_help_shows_parses():
    """An example is a command a reader types: one missing a required flag
    teaches the wrong line."""
    import shlex

    from evenwhen.cli import main as cli_main

    parser = cli_main.build_parser()
    shown = [line.strip() for line in parser.description.splitlines()
             if line.strip().startswith("evenwhen ")]
    assert shown
    for line in shown:
        spelled = re.sub(r"<([a-z]+)>", lambda m: {"url": "http://127.0.0.1:1/v1/chat"}.get(
            m.group(1), m.group(1)), line)
        parser.parse_args(shlex.split(spelled)[1:])


def test_the_environment_the_top_level_help_names_says_what_each_variable_sets():
    from evenwhen.cli import main as cli_main

    epilog = cli_main.build_parser().epilog
    assert "EVENWHEN_DEBUG=1 prints full tracebacks" in epilog


@pytest.mark.parametrize("path, holding", [
    (("validate",), "the variables environment.py uses"),
])
def test_the_env_file_says_what_the_command_loads_it_for(path, holding):
    """What the file holds, and that it is loaded in place of .env, never
    beside it."""
    (env_file,) = [a for a in _arguments(_TREE[path]) if "--env-file" in a.option_strings]
    assert f"variables to load instead of .env: {holding}." in env_file.help
    assert "a later file overrides an earlier one" in env_file.help
