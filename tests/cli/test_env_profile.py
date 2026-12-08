"""The run profile: what each section sets, and that a malformed or mistyped profile is refused
before any model is called."""
from __future__ import annotations

import os
from pathlib import Path
from unittest import mock

import pytest

from evenwhen.cli import env_profile

_FULL = """
[provider]
api_base_url = "https://api.deepseek.com"
api_key_env = "DEEPSEEK_API_KEY"
env_file = "secrets.env"

[simulated_user]
model = "openai/gpt-5.6-luna"
temperature = 0.4

[judge]
model = "openai/gpt-5.6-luna"
reasoning_effort = "low"
max_parallelism = 4

[second_pass]
model = "none"

[tracing]
spans_wait_seconds = 0

[limits]
deadline_seconds = 90
"""


def _load(tmp_path: Path, text: str) -> env_profile.Profile:
    path = tmp_path / "profile.toml"
    path.write_text(text, encoding="utf-8")
    return env_profile.load_profile(path)


def test_each_section_sets_its_settings_and_the_provider_gives_every_model_its_route(tmp_path):
    profile = _load(tmp_path, _FULL)
    assert dict(profile.settings) == {
        "counterpart_model": "openai/gpt-5.6-luna", "counterpart_temperature": 0.4,
        "judge_model": "openai/gpt-5.6-luna", "judge_reasoning_effort": "low",
        "judging_max_parallelism": 4, "second_pass_model": "none", "spans_wait_seconds": 0.0,
        "deadline_seconds": 90.0}
    assert dict(profile.defaults) == {
        f"{role}_{key}": value for role in ("counterpart", "judge", "brief_check", "transcriber")
        for key, value in (("api_base_url", "https://api.deepseek.com"),
                           ("api_key_env", "DEEPSEEK_API_KEY"))}
    assert profile.env_file == "secrets.env"
    assert profile.chosen == frozenset(profile.settings)


@pytest.mark.parametrize("text, said", [
    ("[judges]\nmodel = 'm'\n", "unknown section [judges]"),
    ("[judge]\nreader = 'm'\n", "unknown key 'reader' in [judge]"),
    ("[provider]\nurl = 'http://127.0.0.1:9/v1/chat'\n", "unknown key 'url'"),
    ("[judge]\nmodel = 3\n", "[judge].model must be a non-empty string"),
    ("[judge]\nmodel = ''\n", "[judge].model must be a non-empty string"),
    ("[judge]\nreasoning_effort = 'very'\n", "[judge].reasoning_effort must be one of"),
    ("[limits]\ndeadline_seconds = -1\n", "[limits].deadline_seconds must be a number"),
    ('{"judge": {"model": "m"}}', "invalid TOML"),
])
def test_a_mistake_is_refused_when_the_profile_is_read(tmp_path, text, said):
    with pytest.raises(env_profile.ProfileError) as refused:
        _load(tmp_path, text)
    assert said in str(refused.value)


def test_a_missing_file_is_refused():
    with pytest.raises(env_profile.ProfileError, match="profile not found"):
        env_profile.load_profile("/nonexistent/profile.toml")


def test_a_rates_table_is_declared_as_one_rate_card(tmp_path):
    from evenwhen.core import model_rates

    profile = _load(tmp_path, '''
[rates]
"acme/own-model" = [0.5, 0.05, 1.5]
"other/x" = [3, 3, 3]
"cached/y" = [1, 0.1, 4, 1.25]
''')
    with mock.patch.dict(os.environ):
        env_profile.declare_rates(profile)
        card = os.environ[model_rates.MODEL_RATES_ENV]
    assert model_rates.parse_rate_specs(card.split(";")) == {
        "acme/own-model": (0.5, 0.05, 1.5), "other/x": (3.0, 3.0, 3.0),
        "cached/y": (1.0, 0.1, 4.0, 1.25)}


@pytest.mark.parametrize("body", ['"acme/x" = [0.5, 0.05]', '"acme/x" = [0.5, -1, 1]',
                                  '"acme/x" = "0.5,0.05,1.5"', '"acme/x" = [1, 1, 1, 1, 1, 1]',
                                  ""])
def test_a_bad_rate_entry_is_refused_when_the_profile_is_read(tmp_path, body):
    with pytest.raises(env_profile.ProfileError):
        _load(tmp_path, "[rates]\n" + body + "\n")
