"""The command line of the commands that play and judge: what an invocation
loads before its parser is built, and what it refuses."""
from __future__ import annotations

import pytest

import lab_command


def test_env_file_preload_makes_base_url_take_effect(tmp_path, monkeypatch):
    # The parser's defaults are read when it is built, so the env file loads first: a
    # value set only in --env-file takes effect.
    from evenwhen.cli.env_profile import preload_from_argv
    from evenwhen.cli.provider_defaults import default_api_base_url
    monkeypatch.delenv("EVENWHEN_API_BASE_URL", raising=False)
    envf = tmp_path / ".env"
    envf.write_text("EVENWHEN_API_BASE_URL=https://proxy.example/v1\n")
    preload_from_argv(["run", "--env-file", str(envf)])
    assert default_api_base_url() == "https://proxy.example/v1"


def test_several_env_files_load_a_later_over_an_earlier_and_the_environment_over_both(
        tmp_path, monkeypatch, capsys):
    import os

    from evenwhen.cli.env_profile import preload_from_argv
    for name in ("BW_TEST_KEY", "BW_TEST_SETTING", "BW_TEST_SHARED", "BW_TEST_EXPORTED"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("BW_TEST_EXPORTED", "exported")
    application, package = tmp_path / "app.env", tmp_path / "evals.env"
    application.write_text("BW_TEST_KEY=key\nBW_TEST_SHARED=app\nBW_TEST_EXPORTED=app\n")
    package.write_text("BW_TEST_SETTING=setting\nBW_TEST_SHARED=evals\n")
    preload_from_argv(["run", "--env-file", str(application), "--env-file", str(package)])
    assert {name: os.environ[name] for name in (
        "BW_TEST_KEY", "BW_TEST_SETTING", "BW_TEST_SHARED", "BW_TEST_EXPORTED")} == {
        "BW_TEST_KEY": "key", "BW_TEST_SETTING": "setting", "BW_TEST_SHARED": "evals",
        "BW_TEST_EXPORTED": "exported"}
    assert capsys.readouterr() == ("", "")


def test_compare_says_what_it_takes_where_a_directory_holds_no_report(tmp_path, capsys):
    empty = tmp_path / "unjudged"
    empty.mkdir()
    assert lab_command.main(["compare", str(empty), str(empty)]) == 1
    said = capsys.readouterr().err
    assert "compare needs a judged run's directory, or a report beside a run" in said
    assert "--run" not in said


@pytest.mark.parametrize("abbreviated", [["--prof", "m.toml"], ["--prof=m.toml"],
                                         ["--env-f", "m.env"]])
def test_an_abbreviated_option_is_refused_rather_than_ignored(tmp_path, capsys, abbreviated):
    (tmp_path / "m.toml").write_text('[models]\njudge = "google/gemini-3.8-flash"\n')
    with pytest.raises(SystemExit) as refused:
        lab_command.main(["run", "--package", "p", "--out-dir", str(tmp_path / "o"), "--estimate",
              *abbreviated])
    assert refused.value.code == 2
    assert f"unrecognized arguments: {' '.join(abbreviated)}" in capsys.readouterr().err
