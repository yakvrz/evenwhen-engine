"""The commands that play and judge, held against their design: the
top-level help lists them, and their help says what each flag does."""
from __future__ import annotations

import argparse
import io
from contextlib import redirect_stderr, redirect_stdout

import pytest

import lab_command
from evenwhen.cli import main as cli_main

#: The commands that play and judge, as an operator meets them.
PLAYING_AND_JUDGING = {"budget", "run", "judge", "label", "calibrate",
                       "approve", "compare", "cost", "health"}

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
    assert ("Playing and judging:  budget  run  judge  label  calibrate  approve  compare"
            "  cost\n                      health") in shown
    for name in PLAYING_AND_JUDGING:
        assert f"  {name}  " in shown


@pytest.mark.parametrize("name", sorted(PLAYING_AND_JUDGING))
def test_every_argument_is_documented(name):
    undocumented = [a.dest for a in _arguments(_TREE[name]) if not (a.help or "").strip()]
    assert not undocumented, f"`evenwhen {name}` has undocumented argument(s): {undocumented}"


def test_every_command_that_takes_credentials_can_be_pointed_at_an_env_file():
    missing = [name for name in sorted(PLAYING_AND_JUDGING)
               if any(o.endswith("api-key-env") for a in _arguments(_TREE[name])
                      for o in a.option_strings)
               and "--env-file" not in {o for a in _arguments(_TREE[name])
                                        for o in a.option_strings}]
    assert not missing, f"these take an API key but cannot be given an env file: {missing}"


def test_the_environment_runs_and_judging_name_says_what_each_variable_sets():
    for name in ("run", "judge"):
        epilog = _TREE[name].epilog
        assert "EVENWHEN_API_KEY_ENV names the variable the provider key is read from" in epilog
        assert "EVENWHEN_MAX_PARALLELISM is the default of run's --max-parallelism" in epilog
        assert "below" not in epilog


@pytest.mark.parametrize("name, holding", [
    ("run", "the key of the provider a model is called through, and the variables "
            "environment.py uses"),
    ("judge", "the key of the provider a model is called through"),
])
def test_the_env_file_says_what_the_command_loads_it_for(name, holding):
    """What the file holds, that it is loaded in place of .env, never beside
    it, and that a profile's env file stands in for .env."""
    (env_file,) = [a for a in _arguments(_TREE[name]) if "--env-file" in a.option_strings]
    assert f"variables to load instead of .env: {holding}." in env_file.help
    assert "Without it, the profile's env_file, else .env, is loaded." in env_file.help
    assert "a later file overrides an earlier one" in env_file.help


def test_cost_names_itself_where_it_refuses_an_unpriced_model():
    (rate,) = [a for a in _arguments(_TREE["cost"]) if "--rate" in a.option_strings]
    assert "cost names it and refuses rather than guess" in rate.help


def test_the_grants_amount_says_the_agents_side_never_counts_against_it():
    """The agent's turns and its own model calls are paid on the operator's side; the help an
    operator approves an amount by says so."""
    (approved,) = [a for a in _arguments(_TREE["budget"])
                   if "--approved-usd" in a.option_strings]
    assert ("your agent's model calls are paid on your own key: neither counts against the budget"
            in approved.help)


def test_the_grant_shown_beside_the_estimate_admits_what_the_estimate_prints(tmp_path,
                                                                              monkeypatch):
    """The first run estimates the run and then grants it: the grant it shows
    is at least what that estimate reserves over the fresh scaffold."""
    import json
    import re

    from conftest import REPO_ROOT

    for name in ("EVENWHEN_SIMULATED_USER_MODEL", "EVENWHEN_JUDGE_MODEL", "EVENWHEN_MODEL_RATES"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)
    printed = io.StringIO()
    with redirect_stdout(printed), redirect_stderr(io.StringIO()):
        assert lab_command.main(["init", "order_desk"]) == 0
        assert lab_command.main(["run", "--package", "order_desk", "--agent-version", "order-desk-v1",
                         "--simulated-user-model", "deepseek/deepseek-v4.1-flash",
                         "--judge-model", "openai/gpt-6-luna",
                         "--out-dir", ".evenwhen/runs/order_desk/first", "--estimate",
                         "--env-file", str(tmp_path / "absent.env")]) == 0
    reserved = json.loads(printed.getvalue().splitlines()[-1])[
        "estimate"]["cost_usd"]["usd_reserved"]
    page = (REPO_ROOT / "docs" / "getting-started" / "first-run.md").read_text(encoding="utf-8")
    [granted] = re.findall(r"--approved-usd (\S+)", page)
    assert float(granted) >= reserved, (
        f"the first run budgets ${granted}, and the estimate beside it reserves ${reserved}")
