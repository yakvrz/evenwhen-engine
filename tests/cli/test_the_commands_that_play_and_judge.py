"""The commands that play and judge, held against their design: the
top-level help lists them, and their help says what each flag does."""
from __future__ import annotations

import argparse
import io
from contextlib import redirect_stdout

import pytest

import lab_command
from evenwhen.cli import main as cli_main

#: The commands that play and judge, as an operator meets them.
PLAYING_AND_JUDGING = {"run", "judge"}

_TREE = {name: parser for action in cli_main.build_parser()._actions
         if isinstance(action, argparse._SubParsersAction)
         for name, parser in action.choices.items()}


def _arguments(parser: argparse.ArgumentParser) -> list[argparse.Action]:
    return [a for a in parser._actions
            if not isinstance(a, (argparse._HelpAction, argparse._VersionAction))]


def test_each_is_one_word_with_nothing_nested_under_it():
    for name in PLAYING_AND_JUDGING:
        assert "-" not in name and "_" not in name
        assert not any(isinstance(action, argparse._SubParsersAction)
                       for action in _TREE[name]._actions), name


def test_the_top_level_help_lists_them():
    out = io.StringIO()
    with pytest.raises(SystemExit), redirect_stdout(out):
        lab_command.main(["--help"])
    shown = out.getvalue()
    assert "Playing and judging:  run  judge\n" in shown
    for name in PLAYING_AND_JUDGING:
        assert f"  {name}  " in shown


@pytest.mark.parametrize("name", sorted(PLAYING_AND_JUDGING))
def test_every_argument_is_documented(name):
    undocumented = [a.dest for a in _arguments(_TREE[name]) if not (a.help or "").strip()]
    assert not undocumented, f"`evenwhen {name}` has undocumented argument(s): {undocumented}"
