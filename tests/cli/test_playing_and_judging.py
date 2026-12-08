"""The command line of the commands that play and judge: what an invocation
loads before its parser is built, and what it refuses."""
from __future__ import annotations

import pytest

import lab_command


def test_compare_says_what_it_takes_where_a_directory_holds_no_report(tmp_path, capsys):
    empty = tmp_path / "unjudged"
    empty.mkdir()
    assert lab_command.main(["compare", str(empty), str(empty)]) == 1
    said = capsys.readouterr().err
    assert "compare needs a judged run's directory, or a report beside a run" in said
    assert "--run" not in said


@pytest.mark.parametrize("abbreviated", [["--prof", "m.toml"], ["--prof=m.toml"]])
def test_an_abbreviated_option_is_refused_rather_than_ignored(tmp_path, capsys, abbreviated):
    (tmp_path / "m.toml").write_text('[models]\njudge = "google/gemini-3.8-flash"\n')
    with pytest.raises(SystemExit) as refused:
        lab_command.main(["run", "--package", "p", "--out-dir", str(tmp_path / "o"), "--estimate", "--json",
              *abbreviated])
    assert refused.value.code == 2
    assert f"unrecognized arguments: {' '.join(abbreviated)}" in capsys.readouterr().err
