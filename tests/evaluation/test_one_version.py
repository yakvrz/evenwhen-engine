"""Figures stated together come from one version of Evenwhen: every command that combines runs
refuses runs played or judged by different versions, naming each difference, each run's value
and what to do; a run from a tree with uncommitted changes, or a copy that doesn't record what
played it, is never combined; `judge --into` records what played its source; and `judge
--requirements` builds only on a report judged under this version. Every model is scripted
(``order_desk_run.py``), and every run is played and judged by the commit the test session
pins (``conftest.ONE_COMMIT``)."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from unittest import mock

import pytest

import order_desk_run as desk
from conftest import ONE_COMMIT
from deadline_run import command
from evenwhen.core.judge_protocol import PROTOCOL_VERSION
from evenwhen.package.loader import load
from evenwhen.runs import artifacts as run_artifacts
from evenwhen.runs import code_revision, lineage_schema
from order_desk import Judge

C = "tells_the_customer_whether_it_was_cancelled"
#: The commit the session plays and judges by, as a refusal shows it, and another one.
THIS = ONE_COMMIT["git_sha"][:12]
OTHER = "9f8e7d6c5b4a3f2e1d0c9b8a7f6e5d4c3b2a1f0e"
#: The models every judging here asks, as the command that judges a run again names them.
#: The models the command that judges a run again names: the brief check and the second pass,
#: and not the judge, which it takes from the run.
MODELS = "--brief-check-model none --second-pass-model none"
SCRIPTED = ("--judge-model", "scripted-judge", "--judge-reasoning-effort", "none",
            "--brief-check-model", "none", "--second-pass-model", "none", "--max-parallelism", "1")


class Another(Judge):
    """The scripted judge, another model."""

    model = "scripted-judge-2"

    def __init__(self) -> None:
        super().__init__(*desk.judge().script)


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    """Two runs of the order desk, each played and judged by the scripted judge under one
    package, by the commit the session pins."""
    root = tmp_path_factory.mktemp("one_version")
    package = desk.package(root)
    for name in ("first", "second"):
        desk.run(root, desk.runs_of(root) / name, package_dir=package)
    return root, package.name


@pytest.fixture
def runs(built, tmp_path, monkeypatch):
    """A copy of the two runs and their package for one test, the scripted judge priced."""
    root, package = built
    shutil.copytree(root, tmp_path, dirs_exist_ok=True)
    monkeypatch.setenv("EVENWHEN_MODEL_RATES",
                       "scripted-customer=0.2,0.02,0.9;scripted-judge=0.2,0.02,1.2;"
                       "scripted-judge-2=0.2,0.02,1.2")
    return {"package": tmp_path / package, "first": desk.runs_of(tmp_path) / "first",
            "second": desk.runs_of(tmp_path) / "second", "tmp_path": tmp_path}


def _ran(runs: dict, *argv: str | Path) -> dict:
    return command(runs["tmp_path"], [str(one) for one in argv])


def _refused(said: dict) -> str:
    assert said["code"] == 1, said["stderr"]
    return said["stderr"]


def _lineage_edited(run: Path, edit) -> None:
    held = json.loads((run / run_artifacts.LINEAGE).read_text(encoding="utf-8"))
    edit(held)
    (run / run_artifacts.LINEAGE).write_text(json.dumps(held), encoding="utf-8")


def _report_edited(run: Path, edit) -> None:
    path = run / run_artifacts.REPORT
    report = json.loads(path.read_text(encoding="utf-8"))
    edit(report)
    path.write_text(json.dumps(report), encoding="utf-8")


def _judged_by(run: Path, sha: str = OTHER, dirty: bool = False) -> None:
    """The run's last judging recorded as judged by commit ``sha``."""
    _lineage_edited(run, lambda held: held["judgings"][-1]["code_revision"].update(
        git_sha=sha, dirty=dirty))


def _played_by(run: Path, sha: str = OTHER, dirty: bool = False) -> None:
    _lineage_edited(run, lambda held: held["code_revision"].update(git_sha=sha, dirty=dirty))


def _calibrated(runs: dict, *named: Path) -> dict:
    return _ran(runs, "calibrate", "--package", runs["package"],
                *[arg for run in named for arg in ("--run", run)], "--resamples", "50")


def _judge_again(runs: dict, run: Path, package: Path | None = None) -> str:
    """The command that judges ``run`` again under this version, under the package the command
    was given, or, by default, the one ``calibrate`` and ``label`` are given."""
    return f"evenwhen judge --package {package or runs['package']} --run {run} {MODELS}"


def _judged_under(run: Path) -> Path:
    """The package the run's report was judged under, by the directory it records."""
    return Path(desk.report(run)["package"]["path"])


# -- calibrate ----------------------------------------------------------------------------------


def test_calibrate_refuses_runs_judged_by_two_commits_naming_both_and_the_command(runs):
    _judged_by(runs["second"])
    said = _refused(_calibrated(runs, runs["first"], runs["second"]))
    assert ("These runs weren't played and judged by one version of Evenwhen, so they can't be "
            "combined:\n"
            f"- the commit that judged it: {THIS} for {runs['first']}; {OTHER[:12]} for "
            f"{runs['second']}\n"
            "Judge these runs again under this version, with the same models:\n"
            f"  {_judge_again(runs, runs['second'])}") in said
    assert f"--run {runs['first']}" not in said


def test_calibrate_names_every_difference_in_how_the_runs_were_played_and_judged(runs):
    second = runs["second"]
    _played_by(second)
    _lineage_edited(second, lambda held: held["config"]["counterpart"]["provider"].update(
        temperature=0.3))

    def judged_otherwise(report: dict) -> None:
        report["prompt_version"] = "evenwhen.prompt.judge.v44"
        for one in report["judgings"]:
            one["prompt_version"] = "evenwhen.prompt.judge.v44"

    _report_edited(second, judged_otherwise)
    said = _refused(_calibrated(runs, runs["first"], second))
    first = runs["first"]
    for line in (f"- the commit that played it: {THIS} for {first}; {OTHER[:12]} for {second}",
                 f"- the simulated user's temperature: none for {first}; 0.3 for {second}",
                 f"- the judge's prompt version: {PROTOCOL_VERSION} for {first}; "
                 f"evenwhen.prompt.judge.v44 for {second}"):
        assert line in said, said
    assert ("Judging a run again doesn't change how it was played: play them again under one "
            "version of Evenwhen, with the same simulated user.") in said
    assert _judge_again(runs, second) in said


def test_calibrate_refuses_runs_of_one_judge_configuration_with_two_brief_checks(runs):
    """Within one judge configuration, every model of the judging is part of its version, and
    the command it gives judges the run without the brief check again with it, never the other
    way round."""
    _report_edited(runs["second"], lambda report: report.update(
        brief_check={"model": "scripted-brief reasoning at low"}))
    said = _refused(_calibrated(runs, runs["first"], runs["second"]))
    assert (f"- the brief check: none for {runs['first']}; scripted-brief reasoning at low for "
            f"{runs['second']}") in said
    with_it = MODELS.replace("--brief-check-model none",
                             "--brief-check-model scripted-brief "
                             "--brief-check-reasoning-effort low")
    assert (f"evenwhen judge --package {runs['package']} --run {runs['first']} {with_it}"
            in said), said
    assert f"--run {runs['second']}" not in said.split("with the same models:")[1]


def test_calibrate_compares_two_judge_configurations_that_differ_only_in_their_models(runs):
    """A run judged again by another judge is another judge configuration, whose figures stand
    apart: the two may differ in their models."""
    run = runs["first"]
    said = command(runs["tmp_path"], ["judge", "--package", str(runs["package"]), "--run",
                                      str(run), "--judge-model", Another.model, *SCRIPTED[2:]],
                   the_judge=Another())
    assert said["code"] in (0, None), said["stderr"]
    beside = next(path for path in run_artifacts.reports(run) if path.name != run_artifacts.REPORT)
    calibrated = _ran(runs, "calibrate", "--package", runs["package"], "--run", run,
                      "--resamples", "50", "--compare", run / run_artifacts.REPORT, beside)
    assert calibrated["code"] in (0, None), calibrated["stderr"]
    # Everything else about the two judgings still has to match.
    _judged_by(run)
    said = _refused(_ran(runs, "calibrate", "--package", runs["package"], "--run", run,
                         "--resamples", "50", "--compare", run / run_artifacts.REPORT, beside))
    assert (f"- the commit that judged it: {THIS} for {run} (scripted-judge); {OTHER[:12]} for "
            f"{run} (scripted-judge-2)") in said


def test_calibrate_measures_runs_of_one_version_and_shows_that_version(runs):
    said = _calibrated(runs, runs["first"], runs["second"])
    assert said["code"] in (0, None), said["stderr"]
    [table] = [line for line in said["stdout"].splitlines()
               if line.startswith("| ") and PROTOCOL_VERSION in line]
    assert table.count(PROTOCOL_VERSION) == 1
    assert f"| {THIS} |" in table


def test_a_run_judged_from_a_tree_with_uncommitted_changes_is_never_combined(runs):
    _judged_by(runs["second"], ONE_COMMIT["git_sha"], dirty=True)
    said = _refused(_calibrated(runs, runs["first"], runs["second"]))
    assert (f"- {runs['second']} was judged from a tree with uncommitted changes, so it can't be "
            "told apart from another version") in said
    assert _judge_again(runs, runs["second"]) in said
    alone = _calibrated(runs, runs["second"])
    assert alone["code"] in (0, None), alone["stderr"]


def test_a_run_played_from_a_tree_with_uncommitted_changes_is_never_combined(runs):
    _played_by(runs["second"], ONE_COMMIT["git_sha"], dirty=True)
    said = _refused(_calibrated(runs, runs["first"], runs["second"]))
    assert (f"- {runs['second']} was played from a tree with uncommitted changes, so it can't be "
            "told apart from another version") in said
    assert f"Commit the changes and play {runs['second']} again." in said


# -- a copy carried with judge --into -----------------------------------------------------------


def _carried(runs: dict, into: Path) -> Path:
    said = _ran(runs, "judge", "--package", runs["package"], "--run", runs["first"],
                "--into", into, *SCRIPTED)
    assert said["code"] in (0, None), said["stderr"]
    return into


def test_a_copy_records_what_played_its_source(runs):
    source = lineage_schema.load_lineage(runs["first"])
    other = {"vcs": "git", "git_sha": OTHER, "dirty": False}
    with mock.patch.object(code_revision, "capture_code_revision", lambda: dict(other)):
        copy = _carried(runs, runs["tmp_path"] / "copy")
    held = lineage_schema.load_lineage(copy)
    assert held["code_revision"] == other
    schema = json.loads((runs["first"] / run_artifacts.EPISODES).read_text().splitlines()[0])[
        "schema"]
    assert held["carried"]["played"] == {
        "code_revision": source["code_revision"],
        "evenwhen": source["environment"]["evenwhen"], "episode_schema": schema,
        "simulated_user": source["config"]["counterpart"], "transcriber": None}
    # Copied again, the copy of a copy is played by what played the first.
    again = runs["tmp_path"] / "again"
    said = _ran(runs, "judge", "--package", runs["package"], "--run", copy, "--into", again,
                *SCRIPTED)
    assert said["code"] in (0, None), said["stderr"]
    assert lineage_schema.load_lineage(again)["carried"]["played"] == held["carried"]["played"]


def test_a_copy_is_played_by_its_source_and_combines_with_runs_of_that_version(runs):
    other = {"vcs": "git", "git_sha": OTHER, "dirty": False}
    with mock.patch.object(code_revision, "capture_code_revision", lambda: dict(other)):
        copy = _carried(runs, runs["tmp_path"] / "copy")
    _judged_by(copy, ONE_COMMIT["git_sha"])
    said = _calibrated(runs, copy, runs["second"])
    assert said["code"] in (0, None), said["stderr"]


def test_a_copy_that_does_not_record_what_played_its_source_is_refused(runs):
    copy = _carried(runs, runs["tmp_path"] / "copy")
    _lineage_edited(copy, lambda held: held["carried"].pop("played"))
    said = _refused(_calibrated(runs, copy, runs["second"]))
    assert (f"- {copy} was copied forward with `judge --into` by a version that didn't record "
            "what played its source, so it can't show what played it") in said
    assert (f"Copy {copy} forward again, which records what played it: `evenwhen judge "
            f"--package {runs['package']} --run {runs['first']} --into <new directory>`."
            ) in said


# -- label ----------------------------------------------------------------------------------


def _labelled(runs: dict, *argv: str | Path) -> dict:
    return _ran(runs, "label", "--package", runs["package"], "--run", runs["first"], "--run",
                runs["second"], *argv)


def test_label_pools_runs_of_one_version_into_one_sample(runs):
    said = _labelled(runs, "--all")
    assert said["code"] in (0, None), said["stderr"]


def test_label_refuses_runs_played_by_two_commits(runs):
    _played_by(runs["second"])
    said = _refused(_labelled(runs, "--all"))
    assert (f"- the commit that played it: {THIS} for {runs['first']}; {OTHER[:12]} for "
            f"{runs['second']}") in said


def test_label_refuses_runs_judged_by_two_commits_where_it_reads_their_reports(runs):
    _judged_by(runs["second"])
    assert _labelled(runs, "--all")["code"] in (0, None)
    said = _refused(_labelled(runs, "--all-flags"))
    assert (f"- the commit that judged it: {THIS} for {runs['first']}; {OTHER[:12]} for "
            f"{runs['second']}") in said
    assert _judge_again(runs, runs["second"]) in said


def test_label_refuses_a_run_played_from_a_tree_with_uncommitted_changes(runs):
    _played_by(runs["second"], ONE_COMMIT["git_sha"], dirty=True)
    said = _refused(_labelled(runs, "--all"))
    assert f"- {runs['second']} was played from a tree with uncommitted changes" in said


# -- compare and report --baseline --------------------------------------------------------------


@pytest.mark.parametrize("mode", [(), ("--paired",), ("--new",), ("--reliability",)],
                         ids=["side by side", "paired", "new", "reliability"])
def test_compare_refuses_runs_judged_by_two_commits(runs, mode):
    _judged_by(runs["second"])
    said = _refused(_ran(runs, "compare", *mode, runs["first"], runs["second"]))
    assert (f"- the commit that judged it: {THIS} for {runs['first']}; {OTHER[:12]} for "
            f"{runs['second']}") in said
    assert _judge_again(runs, runs["second"], _judged_under(runs["second"])) in said


@pytest.mark.parametrize("mode", [(), ("--paired",), ("--new",)],
                         ids=["side by side", "paired", "new"])
def test_compare_compares_runs_of_one_version(runs, mode):
    said = _ran(runs, "compare", *mode, runs["first"], runs["second"])
    assert said["code"] in (0, None), said["stderr"]


def test_compare_refuses_a_run_judged_from_a_tree_with_uncommitted_changes(runs):
    _judged_by(runs["first"], ONE_COMMIT["git_sha"], dirty=True)
    said = _refused(_ran(runs, "compare", "--paired", runs["first"], runs["second"]))
    assert f"- {runs['first']} was judged from a tree with uncommitted changes" in said


def test_report_refuses_a_baseline_played_by_another_commit(runs):
    _played_by(runs["first"])
    said = _refused(_ran(runs, "report", runs["second"], "--baseline", runs["first"], "--out",
                         runs["tmp_path"] / "page"))
    assert (f"- the commit that played it: {OTHER[:12]} for {runs['first']}; {THIS} for "
            f"{runs['second']}") in said


def test_approve_measures_nothing_over_runs_of_two_versions_and_says_why(runs):
    _judged_by(runs["second"])
    fingerprint = load(runs["package"]).identity()["sha256"]
    said = _ran(runs, "approve", "--package", runs["package"], "--fingerprint", fingerprint,
                "--by", "Dana Reyes", "--root", runs["tmp_path"])
    assert said["code"] in (0, None), said["stderr"]
    behind = json.loads(said["stdout"])["behind"]
    assert behind["judging_error"] == []
    assert behind["not_measured"].startswith("These runs weren't played and judged by one "
                                             "version of Evenwhen")


# -- judge --requirements -----------------------------------------------------------------------


def test_judging_some_rules_judges_every_rule_in_full_over_a_report_of_another_version(runs):
    run = runs["first"]
    _judged_by(run)
    began = desk.report(run)["judgings"][-1]["judged_at"]
    said = _ran(runs, "judge", "--package", runs["package"], "--run", run, *SCRIPTED,
                "--requirements", C)
    assert said["code"] in (0, None), said["stderr"]
    assert (f"note: --requirements replaces rows only in a report judged under this version of "
            f"Evenwhen, and {run / run_artifacts.REPORT} wasn't, because it was judged under "
            f"another version of Evenwhen: the commit that judged it, {OTHER[:12]} against {THIS} "
            "now. Every rule is judged in full, and the earlier report is kept") in said["stderr"]
    written = desk.report(run)
    requirements = [one.name for one in load(runs["package"]).requirements]
    assert sorted(written["run_summary"]["requirements_in_scope"]) == sorted(requirements)
    assert [sorted(one["requirements"]) for one in written["judgings"]] == [sorted(requirements)]
    kept = run / run_artifacts.set_aside_name(run_artifacts.REPORT, began)
    assert kept.is_file()
    # Judged under this version now, the next pass builds on it.
    said = _ran(runs, "judge", "--package", runs["package"], "--run", run, *SCRIPTED,
                "--requirements", C)
    assert said["code"] in (0, None), said["stderr"]
    assert "--requirements replaces rows only" not in said["stderr"]
    assert [one["requirements"] for one in desk.report(run)["judgings"]][-1] == [C]


def test_judging_some_rules_from_a_tree_with_uncommitted_changes_judges_in_full(runs):
    dirty = {**ONE_COMMIT, "dirty": True}
    with mock.patch.object(code_revision, "capture_code_revision", lambda: dict(dirty)):
        said = _ran(runs, "judge", "--package", runs["package"], "--run", runs["first"],
                    *SCRIPTED, "--requirements", C)
    assert said["code"] in (0, None), said["stderr"]
    assert ("because this checkout has uncommitted changes, so a judging from it can't be told "
            "apart from another version") in said["stderr"]
    assert len(desk.report(runs["first"])["judgings"][-1]["requirements"]) > 1


def test_a_commit_that_changes_only_the_notes_is_the_same_version():
    """Two commits whose engine code is the same name one version; one that changed the code
    names another. This repository's own history: the second commit changed only a note kept
    beside the code."""
    from evenwhen.evaluation.versions import _engine_commit

    code, notes = "e9051f032539", "e6134c7206a4"
    full = {sha: subprocess.run(["git", "rev-parse", "--verify", "--quiet", f"{sha}^{{commit}}"],
                                capture_output=True, text=True,
                                cwd=Path(__file__).resolve().parents[2]).stdout.strip()
            for sha in (code, notes)}
    if not all(full.values()):
        pytest.skip("this checkout doesn't hold the commits")
    assert _engine_commit(full[notes]) == full[code]
    assert _engine_commit(full[code]) == full[code]
    assert _engine_commit("0" * 40) == "0" * 40


def test_the_command_that_judges_a_run_again_names_the_judge_where_it_was_judged_by_another(runs):
    """A judging takes its judge from the run, so the command names the judge only for the run
    judged by another."""
    _report_edited(runs["second"], lambda report: [
        one.update(judge_model="scripted-judge-2") for one in report["judgings"]])
    said = _refused(_ran(runs, "compare", runs["first"], runs["second"]))
    assert (f"--run {runs['second']} --judge-model scripted-judge --judge-reasoning-effort none "
            f"{MODELS}") in said, said
    assert f"--run {runs['first']}" not in said.split("with the same models:")[-1]
