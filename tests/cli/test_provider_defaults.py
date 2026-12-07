"""cli.provider_defaults — the EVENWHEN_* env-default resolution."""
from __future__ import annotations

import argparse
import tomllib
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from evenwhen.cli.provider_defaults import (
    default_max_parallelism,
    refuse_if_ambient_api_base_url,
    resolve_model,
)
from evenwhen.core.contracts import DEFAULT_JUDGE_MODEL
from evenwhen.jobs import in_process
from evenwhen.jobs.models import DEFAULT_MODEL


def test_parallelism_defaults_are_high_enough_for_live_runs():
    with patch.dict("os.environ", {}, clear=True):
        assert default_max_parallelism() == 24


def test_judging_has_its_own_limit_whatever_the_conversations_at_once_are_set_to(monkeypatch):
    """EVENWHEN_MAX_PARALLELISM is how many conversations are played at once; judging sends
    JUDGED_AT_ONCE calls at a time unless judge --max-parallelism says otherwise."""
    from evenwhen.cli.main import build_parser
    from evenwhen.evaluation.judging import JUDGED_AT_ONCE

    monkeypatch.setenv("EVENWHEN_MAX_PARALLELISM", "1")
    [commands] = [one for one in build_parser()._actions
                  if isinstance(one, argparse._SubParsersAction)]
    at_once = {name: next(one.default for one in commands.choices[name]._actions
                          if "--max-parallelism" in one.option_strings)
               for name in ("run", "judge")}
    assert JUDGED_AT_ONCE == 32
    assert at_once == {"run": 1, "judge": JUDGED_AT_ONCE}
    run = commands.choices["run"].parse_args(["--package", "p", "--agent-version", "v1", "--out-dir", "o"])
    assert run.judging_max_parallelism == JUDGED_AT_ONCE
    lowered = commands.choices["run"].parse_args(
        ["--package", "p", "--agent-version", "v1", "--out-dir", "o", "--judging-max-parallelism", "4"])
    assert lowered.judging_max_parallelism == 4


def test_malformed_parallelism_env_gives_clean_error_not_traceback(monkeypatch):
    # EVENWHEN_MAX_PARALLELISM is read as the parser is built, so a bad value must exit
    # cleanly, naming the variable, rather than raise a ValueError from every CLI call.
    monkeypatch.setenv("EVENWHEN_MAX_PARALLELISM", "16x")
    with pytest.raises(SystemExit, match="EVENWHEN_MAX_PARALLELISM"):
        default_max_parallelism()


# resolve_model: a plain flag -> env -> default resolution, shared by
# --simulated-user-model for the counterpart's model and the judge's --judge-model.


def test_resolve_model_explicit_flag_wins(monkeypatch):
    monkeypatch.setenv("EVENWHEN_JUDGE_MODEL", "env-model")
    assert resolve_model("flag-model", "EVENWHEN_JUDGE_MODEL", default="fallback") == "flag-model"


def test_resolve_model_env_wins_over_default(monkeypatch):
    monkeypatch.setenv("EVENWHEN_JUDGE_MODEL", "env-model")
    assert resolve_model(None, "EVENWHEN_JUDGE_MODEL", default="fallback") == "env-model"


def test_resolve_model_default_when_neither_set(monkeypatch):
    monkeypatch.delenv("EVENWHEN_JUDGE_MODEL", raising=False)
    assert resolve_model(None, "EVENWHEN_JUDGE_MODEL", default="fallback") == "fallback"


def test_resolve_model_none_when_no_default_given(monkeypatch):
    monkeypatch.delenv("EVENWHEN_SIMULATED_USER_MODEL", raising=False)
    assert resolve_model(None, "EVENWHEN_SIMULATED_USER_MODEL") is None


# refuse_if_ambient_api_base_url: the provider-env trap's refusal. `cli.main` calls
# this after parsing, having snapshotted `ambient_value` from `os.environ` before
# its own --env-file/--profile preload ran (the function itself cannot recover that fact
# from the environment once preload has run). These tests call the function directly;
# `tests/cli/test_provider_env_trap.py` covers the same invariant end to end through
# `cli.main`.

_FLAGS = (("judge_api_base_url", "--judge-api-base-url"),
          ("counterpart_api_base_url", "--simulated-user-api-base-url"))


def test_no_ambient_value_never_inspects_the_parsed_flags():
    """The usual setup pays nothing: with no ambient value there is nothing to
    compare a parsed flag against, so the function returns immediately."""
    args = SimpleNamespace(judge_api_base_url="https://api.deepseek.com", counterpart_api_base_url=None)
    refuse_if_ambient_api_base_url([], args, None, _FLAGS)  # does not raise


def test_ambient_value_inherited_by_an_unset_flag_refuses():
    """A guarded flag whose parsed value equals the ambient one, with no matching flag
    token on argv, is exactly the silent inheritance the trap is built to close."""
    args = SimpleNamespace(judge_api_base_url="https://ambient.example/v1", counterpart_api_base_url=None)
    with pytest.raises(SystemExit) as exc_info:
        refuse_if_ambient_api_base_url([], args, "https://ambient.example/v1", _FLAGS)
    message = str(exc_info.value)
    assert "EVENWHEN_API_BASE_URL" in message
    assert "https://ambient.example/v1" in message
    assert "--judge-api-base-url" in message
    assert "unset EVENWHEN_API_BASE_URL" in message


def test_every_affected_flag_is_named_together_in_one_refusal():
    """Two roles both silently inherited the ambient value: the refusal names both
    rather than stopping at the first, so fixing it does not cost a retry per role."""
    args = SimpleNamespace(judge_api_base_url="https://ambient.example/v1",
                            counterpart_api_base_url="https://ambient.example/v1")
    with pytest.raises(SystemExit) as exc_info:
        refuse_if_ambient_api_base_url([], args, "https://ambient.example/v1", _FLAGS)
    message = str(exc_info.value)
    assert "--judge-api-base-url" in message
    assert "--simulated-user-api-base-url" in message


def test_explicit_flag_on_argv_wins_even_at_the_ambient_value():
    """A flag the operator typed themselves is never refused, regardless of whether
    its value happens to equal the ambient one."""
    args = SimpleNamespace(judge_api_base_url="https://ambient.example/v1", counterpart_api_base_url=None)
    refuse_if_ambient_api_base_url(
        ["judge", "--judge-api-base-url", "https://ambient.example/v1"],
        args, "https://ambient.example/v1", _FLAGS,
    )  # does not raise


def test_deliberately_overridden_bypasses_the_refusal():
    """A --profile named on this invocation declared the base url itself — the one
    preload step that can replace an already-ambient value. That is the operator's
    stated intent for this run and must never be second-guessed, even where the
    parsed value happens to equal the ambient one and no flag was passed."""
    args = SimpleNamespace(judge_api_base_url="https://ambient.example/v1", counterpart_api_base_url=None)
    refuse_if_ambient_api_base_url(
        [], args, "https://ambient.example/v1", _FLAGS, deliberately_overridden=True,
    )  # does not raise


# -- the default models ----------------------------------------------------------------


REPO = Path(__file__).resolve().parents[2]


def _settings(tree, command, argv):
    """The settings the command's request is built with from ``argv``."""
    from evenwhen.cli import judge, run_command

    args = tree[(command,)].parse_args(argv)
    args.deadline = None
    args.services = in_process.services()
    return (run_command.play_request(args) if command == "run"
            else judge.judge_request(args)).settings


def test_every_model_the_engine_calls_is_a_default_through_openrouter(monkeypatch):
    """The judge and the counterpart are each their default
    model, sent to OpenRouter and priced by the rate table; the judge reasons
    at high unless a command says otherwise, and the counterpart's model reasons
    at low and is sent no temperature."""
    from evenwhen.core.model_rates import BUILTIN_MODEL_RATES, HIGHEST_ROUTE_RATES
    from evenwhen.jobs.direct_clients import DirectClients
    from evenwhen.jobs.in_process import counterpart_source
    from evenwhen.jobs.models import the_brief_check_model, the_judge_model
    from evenwhen.jobs.players import counterpart_model
    from parser_tree import command_tree

    for name in ("EVENWHEN_JUDGE_MODEL", "EVENWHEN_BRIEF_CHECK_MODEL",
                 "EVENWHEN_SIMULATED_USER_MODEL", "EVENWHEN_API_BASE_URL"):
        monkeypatch.delenv(name, raising=False)
    assert DEFAULT_MODEL == "google/gemini-3.8-flash"
    assert DEFAULT_JUDGE_MODEL == "openai/gpt-6-luna"
    for model in (DEFAULT_MODEL, DEFAULT_JUDGE_MODEL):
        assert model in BUILTIN_MODEL_RATES and model in HIGHEST_ROUTE_RATES
    tree = command_tree()
    given = {"run": ["--package", "p", "--out-dir", "o"], "judge": ["--package", "p", "--run", "r"]}
    for command, argv in given.items():
        args = _settings(tree, command, argv)
        assert the_judge_model(args) == DEFAULT_JUDGE_MODEL
        assert the_brief_check_model(args, False) is None
        assert the_brief_check_model(args, True) == "google/gemini-3.8-flash"
        assert args.brief_check_reasoning_effort == "low"
        assert args.judge_reasoning_effort == "high"
        assert args.judge_api_base_url == "https://openrouter.ai/api/v1"
    run = _settings(tree, "run", given["run"])
    assert counterpart_model(run) == DEFAULT_MODEL
    assert run.counterpart_api_base_url == "https://openrouter.ai/api/v1"
    assert (run.counterpart_reasoning_effort, run.counterpart_temperature) == ("low", None)
    assert run.counterpart_max_tokens == 700
    monkeypatch.setenv(run.counterpart_api_key_env, "a key")
    counterpart = counterpart_source(DirectClients(), run, DEFAULT_MODEL).provider
    assert (counterpart.reasoning_effort, counterpart.sends_temperature) == ("low", False)
    assert counterpart.to_run_parameters()["temperature"] is None
    profile = tomllib.loads((REPO / "profiles" / "demo.toml").read_text(encoding="utf-8"))
    assert profile["models"] == {"simulated_user": DEFAULT_MODEL, "judge": DEFAULT_JUDGE_MODEL}


def test_a_brief_check_named_reasons_at_low_by_default(monkeypatch):
    """Where a brief check's model is named, ``run`` and ``judge`` alike build it
    through OpenRouter, reasoning at low and sent no temperature."""
    from evenwhen.jobs.direct_clients import DirectClients
    from evenwhen.jobs.models import BRIEF_CHECK, text_model, the_brief_check_model
    from parser_tree import command_tree

    for name in ("EVENWHEN_BRIEF_CHECK_MODEL", "EVENWHEN_API_BASE_URL"):
        monkeypatch.delenv(name, raising=False)
    tree = command_tree()
    given = {"run": ["--package", "p", "--out-dir", "o"], "judge": ["--package", "p", "--run", "r"]}
    for command, argv in given.items():
        args = _settings(tree, command, [*argv, "--brief-check-model", "google/gemini-3.8-flash"])
        model = the_brief_check_model(args, False)
        assert model == "google/gemini-3.8-flash"
        reads = DirectClients().text("brief_check", text_model(args, model, BRIEF_CHECK))
        assert (reads.model, reads.reasoning_effort, reads.sends_temperature) == (
            "google/gemini-3.8-flash", "low", False)
        assert reads.to_run_parameters()["temperature"] is None


def test_the_audio_judge_waits_longer_for_an_answer_than_the_judge(monkeypatch):
    """``run`` and ``judge`` alike build the audio judge with a 300-second timeout a call, and
    the judge and the brief check with 120, unless a --<role>-timeout-seconds flag says
    otherwise."""
    from evenwhen.jobs.models import AUDIO_JUDGE, BRIEF_CHECK, JUDGE, text_model
    from parser_tree import command_tree

    monkeypatch.delenv("EVENWHEN_API_BASE_URL", raising=False)
    tree = command_tree()
    given = {"run": ["--package", "p", "--out-dir", "o"], "judge": ["--package", "p", "--run", "r"]}
    for command, argv in given.items():
        args = _settings(tree, command, argv)
        waits = {role: text_model(args, "google/gemini-3.8-flash", role).timeout_seconds
                 for role in (JUDGE, BRIEF_CHECK, AUDIO_JUDGE)}
        assert waits == {JUDGE: 120, BRIEF_CHECK: 120, AUDIO_JUDGE: 300}
        args = _settings(tree, command, [*argv, "--audio-judge-timeout-seconds", "600"])
        assert text_model(args, "google/gemini-3.8-flash", AUDIO_JUDGE).timeout_seconds == 600


def test_a_variable_evenwhen_does_not_read_is_refused_naming_the_one_it_reads(
        tmp_path, monkeypatch):
    from lab_command import main

    name, read = "EVENWHEN_MODEL_DRAWS", "EVENWHEN_SIMULATED_USER_ATTEMPTS"
    monkeypatch.setenv(name, "none")
    with pytest.raises(SystemExit) as refused:
        main(["cost", str(tmp_path)])
    said = str(refused.value.code)
    assert said.startswith(f"error: {name} is set, but Evenwhen doesn't read it")
    assert f"Set {read} to its value instead, and unset {name}" in said


def test_a_variable_evenwhen_does_not_read_is_refused_from_an_env_file(tmp_path,
                                                                         monkeypatch):
    from lab_command import main

    monkeypatch.delenv("EVENWHEN_MODEL_DRAWS", raising=False)
    env_file = tmp_path / "run.env"
    env_file.write_text("EVENWHEN_MODEL_DRAWS=none\n", encoding="utf-8")
    with pytest.raises(SystemExit) as refused:
        main(["cost", str(tmp_path), "--env-file", str(env_file)])
    said = str(refused.value.code)
    assert said.startswith(f"error: EVENWHEN_MODEL_DRAWS is set by {env_file}, but "
                           "Evenwhen doesn't read it")
    assert "Set EVENWHEN_SIMULATED_USER_ATTEMPTS to its value instead, and unset " \
           "EVENWHEN_MODEL_DRAWS there" in said
