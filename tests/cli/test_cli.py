from __future__ import annotations

import argparse
import io
import unittest
from contextlib import redirect_stdout

import pytest

import lab_command
from evenwhen.cli import main as cli


class CliTest(unittest.TestCase):
    def test_help_names_every_command(self) -> None:
        """Top-level help is the map: every command an operator types is named in
        it, so nothing is unreachable by reading `--help` alone."""
        from parser_tree import command_tree

        out = io.StringIO()
        with self.assertRaises(SystemExit), redirect_stdout(out):
            lab_command.main(["--help"])
        help_text = out.getvalue()
        for (command, *_rest) in command_tree():
            self.assertIn(f"  {command}  ", help_text)


if __name__ == "__main__":
    unittest.main()


def test_validate_renders_the_failing_and_flagged_rows_first():
    from evenwhen.cli.validate import render_validation

    report = {"status": "failed", "rows": [
        {"name": "agent", "status": "passed", "detail": {}},
        {"name": "load", "status": "failed",
         "detail": {"error": "RECORDS titles a value 'desk'"}},
        {"name": "warnings", "status": "flagged",
         "detail": {"error": "requirements.py:12: no synthetic conversation ran this line"}},
        {"name": "environment", "status": "skipped", "detail": {"reason": "refused"}},
    ]}
    lines = render_validation(report).splitlines()
    assert lines[0] == "validate: failed — 4 rows"
    assert lines[1:5] == ["- load: failed", "    RECORDS titles a value 'desk'",
                          "- warnings: flagged",
                          "    requirements.py:12: no synthetic conversation ran this line"]
    # Past the failed and the flagged rows, the rest stand in the order of their names.
    assert lines.index("- agent: passed") < lines.index("- environment: skipped")
    assert lines[-1] == "(--json prints every row in full)"


def test_validate_renders_what_a_row_says_beside_its_warnings():
    from evenwhen.cli.validate import render_validation

    acknowledged = "requirements.py: 2 line(s) no synthetic conversation ran are marked"
    report = {"status": "passed", "rows": [
        {"name": "warnings", "status": "flagged",
         "detail": {"error": "requirements.py:12: no synthetic conversation ran this line",
                    "message": acknowledged}}]}
    assert render_validation(report).splitlines()[1:4] == [
        "- warnings: flagged", "    requirements.py:12: no synthetic conversation ran this line",
        f"    {acknowledged}"]
    report["rows"][0] = {"name": "warnings", "status": "passed",
                           "detail": {"error": "", "message": acknowledged}}
    assert render_validation(report).splitlines()[1:3] == ["- warnings: passed",
                                                           f"    {acknowledged}"]


def _order_desk(tmp_path):
    import shutil

    from four_files import ORDER_DESK

    package = tmp_path / "order_desk"
    shutil.copytree(ORDER_DESK, package, ignore=shutil.ignore_patterns("__pycache__"))
    return package


def test_validate_reads_the_package_once_and_writes_the_stub_for_the_editor(tmp_path):
    """environment.py is the client's code and may reach their systems when it
    is imported: validating a package imports it once."""
    package = _order_desk(tmp_path)
    imports = tmp_path / "imports.log"
    environment = package / "environment.py"
    environment.write_text(environment.read_text()
                           + f"\nopen({str(imports)!r}, 'a').write('imported\\n')\n")
    out = io.StringIO()
    with redirect_stdout(out):
        lab_command.main(["validate", "--package", str(package)])
    assert out.getvalue().startswith("validate: passed")
    assert imports.read_text().splitlines() == ["imported"]
    assert (package / "typings" / "evenwhen" / "authoring" / "__init__.pyi").is_file()


def test_no_command_speaks_of_accepting_a_breach():
    """Accepted breaches aren't part of the product, so no command offers one."""
    for parser in _parsers(cli.build_parser()):
        assert "accepts" not in parser.format_help()
        assert not any("accept" in action.dest for action in parser._actions)


def test_validate_says_how_many_manners_there_are_and_that_each_episode_draws_one(tmp_path):
    import json

    package = _order_desk(tmp_path)
    plain = io.StringIO()
    with redirect_stdout(plain):
        lab_command.main(["validate", "--package", str(package), "--json"])
    [row] = [one for one in json.loads(plain.getvalue())["rows"] if one["name"] == "scenarios"]
    assert row["detail"]["manners"] == [] and "message" not in row["detail"]
    scenarios = package / "scenarios.py"
    scenarios.write_text(scenarios.read_text() + '\nMANNERS = ["You write tersely.", '
                                                 '"You write at length."]\n')
    out = io.StringIO()
    with redirect_stdout(out):
        lab_command.main(["validate", "--package", str(package)])
    lines = out.getvalue().splitlines()
    assert lines[lines.index("- scenarios: passed") + 1] == (
        "    2 manners in MANNERS: each conversation picks one by its seed, and its simulated "
        "user writes in it")


def test_validate_says_the_rows_after_a_refused_load_were_skipped(tmp_path):
    import json

    import pytest

    package = _order_desk(tmp_path)
    (package / "requirements.py").write_text("raise ValueError('no requirements here')\n")
    out = io.StringIO()
    with redirect_stdout(out), pytest.raises(SystemExit):
        lab_command.main(["validate", "--package", str(package), "--json"])
    rows = {row["name"]: row for row in json.loads(out.getvalue())["rows"]}
    assert rows["load"]["status"] == "failed"
    assert "no requirements here" in rows["load"]["detail"]["error"]
    for name in ("warnings", "agent", "environment", "scenarios", "stub"):
        assert rows[name]["status"] == "skipped"
    assert not (package / "typings").exists()


def _parsers(parser):
    yield parser
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for command in action.choices.values():
                yield from _parsers(command)


def test_no_parser_takes_an_abbreviated_option():
    parsers = list(_parsers(cli.build_parser()))
    assert len(parsers) >= 8
    assert all(parser.allow_abbrev is False for parser in parsers)


@pytest.mark.parametrize("abbreviated", [["--pack", "p"], ["--pack=p"], ["--env-f", "m.env"]])
def test_an_abbreviated_option_is_refused_rather_than_ignored(tmp_path, capsys, abbreviated):
    with pytest.raises(SystemExit) as refused:
        lab_command.main(["validate", "--package", str(tmp_path / "p"), *abbreviated])
    assert refused.value.code == 2
    assert f"unrecognized arguments: {' '.join(abbreviated)}" in capsys.readouterr().err


def _validated_text(package) -> str:
    out = io.StringIO()
    with redirect_stdout(out):
        try:
            lab_command.main(["validate", "--package", str(package)])
        except SystemExit:
            pass
    return out.getvalue()


def test_validate_prints_the_whole_fingerprint_approve_names_on_its_load_row(tmp_path):
    from evenwhen.package.loader import load

    package = _order_desk(tmp_path)
    lines = _validated_text(package).splitlines()
    assert lines[lines.index("- load: passed") + 1] == f"    fingerprint {load(package).sha256()}"


def test_a_run_that_is_no_path_is_refused_by_the_path_given_without_a_flood(
        tmp_path, monkeypatch, capsys):
    import pytest

    for number in range(5):
        broken = tmp_path / ".evenwhen" / "runs" / "pkg" / f"old{number}"
        broken.mkdir(parents=True)
        (broken / "lineage.json").write_text("{not a lineage")
    monkeypatch.chdir(tmp_path)
    missing = ".evenwhen/runs/pkg/first"
    for argv in (["verify", missing], ["export", missing, "--out", "record"]):
        with pytest.raises(SystemExit) as stopped:
            lab_command.main(argv)
        said = str(stopped.value.code)
        assert said.startswith(f"error: {missing} doesn't exist"), said
        assert "5 runs there skipped" in said and "old0" not in said
        assert len(said) < 400, said


def test_compare_says_the_left_run_is_the_baseline():
    from evenwhen.cli.main import build_parser

    sub = next(action for action in build_parser()._actions
               if isinstance(action, argparse._SubParsersAction))
    compare = sub.choices["compare"].format_help()
    import re

    assert re.search(r"left\s+The baseline:", compare)
    assert re.search(r"right\s+The new version to compare against the baseline", compare)


def test_validate_json_gives_each_requirements_statement(tmp_path):
    import json

    from evenwhen.package.loader import load

    package = _order_desk(tmp_path)
    printed = io.StringIO()
    with redirect_stdout(printed):
        lab_command.main(["validate", "--package", str(package), "--json"])
    [row] = [one for one in json.loads(printed.getvalue())["rows"] if one["name"] == "load"]
    assert row["detail"]["statements"] == [
        {"name": one.name, "statement": one.statement, "section": one.section}
        for one in load(package).requirements]
