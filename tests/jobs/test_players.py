"""The source of the agent's turns and of the simulated user's, as a run's settings name them:
the agent under the version the run names, and the model that plays the simulated user."""
from __future__ import annotations

import dataclasses

import pytest

from conftest import inline_package, write_profile
from evenwhen.cli import run_command
from evenwhen.cli.env_profile import NO_PROFILE, Profile, load_profile
from evenwhen.core.refusal import Refusal
from evenwhen.jobs import in_process, players
from evenwhen.jobs.direct_clients import DirectClients
from evenwhen.jobs.models import DEFAULT_COUNTERPART_TEMPERATURE, DEFAULT_MODEL
from evenwhen.jobs.play_settings import PlaySettings
from parser_tree import command_tree

SETTINGS = PlaySettings(agent_version="desk-v1", counterpart_api_key_env="KEY",
                        counterpart_api_base_url="http://127.0.0.1:9/v1",
                        counterpart_reasoning_effort="none", counterpart_timeout_seconds=30)


def _request(*argv: str, profile: Profile = NO_PROFILE):
    args = command_tree()[("run",)].parse_args(["--package", "p", "--out-dir", "o", *argv])
    args.deadline = None
    args.services = in_process.services()
    args.given = frozenset({"counterpart_model"} if "--simulated-user-model" in argv else ())
    return run_command.play_request(args, profile)


def test_the_agent_is_the_packages_reply_under_the_release_its_label_names():
    package = inline_package(name="t")
    source = players.agent_source(SETTINGS, package)
    assert source.reply is package.reply
    assert source.describe() == {"agent_version": "desk-v1"}


def test_the_model_that_plays_the_counterpart_is_its_flag_else_the_profile_else_the_default(
        tmp_path):
    profile = load_profile(write_profile(tmp_path / "profile.toml",
                                         simulated_user={"model": "m-2"}))
    assert players.counterpart_model(_request("--simulated-user-model", "m-1").settings) == "m-1"
    assert players.counterpart_model(_request().settings) == DEFAULT_MODEL
    assert players.counterpart_model(_request(profile=profile).settings) == "m-2"
    assert players.counterpart_model(
        _request("--simulated-user-model", "m-1", profile=profile).settings) == "m-1"


def test_the_counterpart_is_played_through_the_provider_its_settings_configure(monkeypatch):
    monkeypatch.setenv("KEY", "a key")
    clients = DirectClients()
    warm = dataclasses.replace(SETTINGS, counterpart_temperature=0.5)
    source = in_process.counterpart_source(clients, warm, "m-1")
    assert source.model == "m-1"
    assert source.describe()["provider"]["temperature"] == 0.5
    reasoning = in_process.counterpart_source(
        clients, dataclasses.replace(SETTINGS, counterpart_reasoning_effort="medium"),
        "m-1").provider
    assert (reasoning.reasoning_effort, reasoning.sends_temperature) == ("medium", False)


def test_the_counterpart_whose_key_is_not_set_is_refused_as_it_is_built(monkeypatch):
    monkeypatch.delenv("KEY", raising=False)
    with pytest.raises(Refusal, match="the key of the simulated user's model isn't set"):
        in_process.counterpart_source(DirectClients(), SETTINGS, "m-1")


def test_a_counterpart_without_reasoning_and_no_temperature_named_is_sent_the_default(
        monkeypatch, tmp_path):
    profile = load_profile(write_profile(tmp_path / "profile.toml",
                                         simulated_user={"reasoning_effort": "none"}))
    settings = _request(profile=profile).settings
    monkeypatch.setenv(settings.counterpart_api_key_env, "a key")
    assert settings.counterpart_temperature is None
    provider = in_process.counterpart_source(DirectClients(), settings, "m-1").provider
    assert DEFAULT_COUNTERPART_TEMPERATURE == 0.2
    assert provider.sends_temperature
    assert provider.to_run_parameters()["temperature"] == 0.2
