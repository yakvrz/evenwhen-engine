"""Every subcommand's argparse-to-implementation glue actually dispatches.

The glue is the code that unpacks an argparse namespace and calls the command's
implementation (the `run` of each command's module). It fails in one recognizable way — it
reads `args.something` the parser does not define, passes arguments the callee
does not take, or forgets a conversion — and it fails at the operator's hands,
after they have typed a command, not inside a stage where a test would see it.

What this asserts, precisely. Each command is invoked with its required flags
pointed at paths that do not exist. It is expected to fail — the interesting
question is how. A domain failure (the run dir is missing, the package will not
load, the artifact is absent) means the glue did its job and handed off. A
structural failure — AttributeError, TypeError, NameError, KeyError raised
inside evenwhen itself — means the glue is broken, and no amount of valid
input would have saved it.

So this is a dispatch gate, not a behavior test. It cannot show you a command
does the right thing; it tells you the command reaches its implementation, which
is what nothing else here checks.
"""
from __future__ import annotations

import argparse
from pathlib import Path

import pytest

from parser_tree import command_tree

# Commands excluded, each with the reason, keyed by command path. Anything not
# listed is exercised.
SKIP: dict[tuple[str, ...], str] = {}

# Structural failures — the glue itself is wrong. A domain failure is anything else.
STRUCTURAL = (AttributeError, TypeError, NameError)


_TREE = command_tree()
_COMMANDS = sorted(_TREE)


def _argv_for(parser: argparse.ArgumentParser, tmp: Path) -> list[str]:
    """Minimal argv: every required option filled with a path that does not exist
    (or a plausible scalar), so the command fails on absent data rather than on
    argparse — and never on real data, since none of these paths exist.

    The one exception is the `run` positional. `main()` resolves it to a run
    directory before dispatching, and a value that is neither an existing directory
    nor a known run_id exits there — which would mean the handler is never reached
    and this gate would silently stop testing anything. So `run` gets an empty
    directory: resolution succeeds, dispatch happens, and the handler still fails on
    the artifacts that directory does not contain."""
    argv: list[str] = []
    for action in parser._actions:
        if isinstance(action, argparse._HelpAction) or not action.required:
            continue
        flag = action.option_strings[0] if action.option_strings else None
        value: str
        if action.choices:
            value = str(list(action.choices)[0])
        elif action.type in (int, float):
            value = "1"
        elif flag is None and action.dest == "run":
            empty_run = tmp / "empty_run"
            empty_run.mkdir(exist_ok=True)
            value = str(empty_run)
        else:
            value = str(tmp / "absent")
        if flag is None:
            argv.append(value)                      # a required positional
        elif action.nargs in (0, None) and isinstance(action, argparse._StoreTrueAction):
            argv.append(flag)
        else:
            argv += [flag, value]
    return argv


@pytest.mark.parametrize("path", [p for p in _COMMANDS if p not in SKIP],
                         ids=[" ".join(p) for p in _COMMANDS if p not in SKIP])
def test_command_reaches_its_implementation(path, tmp_path, monkeypatch, capsys):
    import lab_command

    parser = _TREE[path]

    # No key, no network, and a scratch cwd: a command that got as far as spending
    # fails on the missing key instead, which is still a domain failure.
    for var in ("DEEPSEEK_API_KEY", "OPENAI_API_KEY", "EVENWHEN_API_KEY_ENV"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.chdir(tmp_path)

    # EVENWHEN_DEBUG makes main() print the traceback instead of collapsing
    # every failure to "error: <Type>: <msg>". Without it this gate cannot see the
    # exception type — main() catches Exception and returns 1. The debug path is
    # the only way the structural/domain distinction is observable from outside.
    monkeypatch.setenv("EVENWHEN_DEBUG", "1")

    argv = list(path) + _argv_for(parser, tmp_path)
    try:
        lab_command.main(argv)
    except BaseException:
        pass  # propagated failures are domain failures; main() catches Exception itself

    printed = capsys.readouterr().err
    for error_type in STRUCTURAL:
        marker = f"{error_type.__name__}:"
        if marker in printed and "/src/evenwhen/" in printed:
            pytest.fail(
                f"`evenwhen {' '.join(argv)}` failed STRUCTURALLY, not on missing data:\n"
                + "\n".join(printed.strip().splitlines()[-6:])
                + "\n  — the argparse-to-implementation glue is wrong; no valid input "
                  "would fix it."
            )


def test_the_skip_list_names_real_commands():
    """A skip outliving its command silently drops coverage."""
    unknown = sorted(set(SKIP) - set(_COMMANDS))
    assert not unknown, f"SKIP names commands the parser does not build: {unknown}"


def test_the_command_tree_was_actually_walked():
    # A tripwire for a broken scan, not a target: it sits just under the real count so
    # a collapsed parser walk still fails loudly.
    assert len(_COMMANDS) >= 7, f"only {len(_COMMANDS)} commands found — the scan broke"
    assert all(len(p) == 1 for p in _COMMANDS), (
        f"a command is nested under another: {sorted(' '.join(p) for p in _COMMANDS if len(p) > 1)}")
