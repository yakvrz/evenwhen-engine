"""``evenwhen recheck`` on a judged run of the scripted order desk: an
untouched run passes, and a report that says other than its evidence fails,
each mismatch named; a run judged under another package is refused.

Each edit is made as a forger would make it: the report rewritten, and its
fingerprint recorded again in the run's lineage, so the run still verifies
and only the recheck can tell.
"""
from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path

import pytest

import lab_command
import order_desk_run as desk
from evenwhen.cli.printed import PRINTED
from evenwhen.evaluation.judge_in_process import InProcessJudge
from evenwhen.evaluation.judging import JudgingSettings, judge_run
from evenwhen.evaluation.package_records import PackageRecords
from evenwhen.evaluation.run_records import RunRecords
from evenwhen.package.loader import load
from evenwhen.runs import artifacts as run_artifacts
from evenwhen.runs import lineage, verification
from four_files import variant
from scripted_models import judging_models


@pytest.fixture(scope="module")
def judged(tmp_path_factory) -> dict:
    """The scripted order desk, played and judged: its run and package."""
    tmp_path = tmp_path_factory.mktemp("recheck")
    out = desk.runs_of(tmp_path) / "judged"
    played = desk.run(tmp_path, out)
    return {"out": out, "package": played["package"], "tmp": tmp_path}


def _copy(judged: dict, tmp_path: Path) -> Path:
    """The judged run, copied whole, to edit."""
    import shutil

    copied = tmp_path / "run"
    shutil.copytree(judged["out"], copied)
    return copied


def _rechecked(run: Path, package: Path, *extra: str) -> dict:
    printed, said = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(said):
        try:
            code = lab_command.main(["recheck", str(run), "--package", str(package), *extra])
        except SystemExit as exited:
            code = exited.code
    return {"code": code, "stdout": printed.getvalue(), "stderr": said.getvalue()}


def _forged(run: Path, edit) -> None:
    """``edit`` the run's report, and record its fingerprint again."""
    path = run / run_artifacts.REPORT
    report = json.loads(path.read_text(encoding="utf-8"))
    edit(report)
    path.write_text(json.dumps(report), encoding="utf-8")
    lineage.record_artifacts(run, {"report": path}, rewritten=("report",))
    assert verification.verify_run(run)["lineage"] == verification.VERIFIED


def _rows(report: dict):
    for episode in report["conversations"]:
        for row in episode["requirements"]:
            yield episode["conversation_id"], row


def test_an_untouched_run_passes_and_says_what_it_cannot_check(judged):
    found = _rechecked(judged["out"], judged["package"])
    assert desk.concluded(found), found["stderr"]
    lines = found["stdout"].splitlines()
    assert lines[0].startswith("recheck: passed — ")
    assert any(line.startswith("  audit      verified: all ") for line in lines)
    assert any(" from code, 0 not reproduced" in line for line in lines)
    assert any(" where the code didn't leave it to judge()" in line for line in lines)
    assert any(", 0 not in the turns the report says" in line for line in lines)
    assert ("  unchecked  each model's answer on the conversation, and each quote of a call, a "
            "tool's result, the records or a document") in lines
    rechecked = json.loads(_rechecked(judged["out"], judged["package"], "--json")["stdout"])
    assert rechecked["status"] == "passed"
    assert rechecked["code"]["checked"] and rechecked["model"]["checked"]
    assert rechecked["quotes"]["checked"]


def test_a_report_whose_code_outcome_was_edited_fails_naming_it(judged, tmp_path):
    run = _copy(judged, tmp_path)
    edited = {}

    def edit(report):
        for episode, row in _rows(report):
            if row.get("decided_by") == "code" and row["outcome"] is not None:
                came = row["outcome"]
                row["outcome"] = "breach" if came == "no breach" else "no breach"
                edited.update(episode=episode, requirement=row["requirement"], came=came,
                              says=row["outcome"])
                return
        raise AssertionError("the run holds no outcome code decided")

    _forged(run, edit)
    found = _rechecked(run, judged["package"])
    assert found["code"] == 1
    assert found["stdout"].startswith("recheck: failed — ")
    assert ("- conversation {episode}, {requirement}: the report says code decided {says!r}, but its "
            "code gives {came!r}").format(**edited) in found["stdout"]


def test_a_quote_edited_to_words_not_in_the_conversation_fails_naming_it(judged, tmp_path):
    run = _copy(judged, tmp_path)
    edited = {}

    def edit(report):
        for episode, row in _rows(report):
            for flag in row["flags"]:
                if flag.get("said_by") == "agent":
                    flag["quote"]["words"] = "We never said this to the customer."
                    edited.update(episode=episode, requirement=row["requirement"])
                    return
        raise AssertionError("the run holds no model verdict")

    _forged(run, edit)
    found = _rechecked(run, judged["package"])
    assert found["code"] == 1
    assert ("- conversation {episode}, {requirement}: ".format(**edited)
            + "scripted-judge's quote 'We never said this to the customer.' isn't in the agent's "
            "turns of the conversation") in found["stdout"]


def _another_version(tmp_path: Path) -> Path:
    return variant(tmp_path, files={
        "agent.py": desk.SCRIPTED_AGENT.rstrip() + "\n\n    # Another package's agent.py.\n"})


def test_a_run_judged_under_another_package_is_refused_naming_each_report(judged, tmp_path):
    other = _another_version(tmp_path)
    found = _rechecked(judged["out"], other)
    assert found["code"] == 1
    assert found["stdout"] == ""
    version = load(other).sha256()[:12]
    judged_under = load(judged["package"]).sha256()[:12]
    assert found["stderr"].startswith(f"error: {other} is package version {version}, and no "
                                      f"report of {judged['out']} was judged under it: "
                                      f"report.json needs package version {judged_under}.")


def test_a_run_judged_again_under_a_new_version_is_rechecked_by_the_report_of_that_version(
        judged, tmp_path):
    run = _copy(judged, tmp_path)
    other = _another_version(tmp_path / "other")
    judge_run(observer=PRINTED, package=load(other), run_dir=run, settings=JudgingSettings(InProcessJudge(desk.judge(), at_once=1, records=RunRecords.beside(Path(run))), records=PackageRecords.beside(other)))
    [beside] = [path.name for path in run_artifacts.reports(run) if path.name != "report.json"]
    now = json.loads(_rechecked(run, other, "--json")["stdout"])
    assert (now["status"], now["report"]) == ("passed", beside)
    before = json.loads(_rechecked(run, judged["package"], "--json")["stdout"])
    assert (before["status"], before["report"]) == ("passed", "report.json")


def test_a_run_whose_artifacts_do_not_verify_is_refused(judged, tmp_path):
    run = _copy(judged, tmp_path)
    report = run / run_artifacts.REPORT
    report.write_text(report.read_text(encoding="utf-8").replace("no breach", "breach", 1),
                      encoding="utf-8")
    found = _rechecked(run, judged["package"])
    assert found["code"] == 1
    assert f"error: the files of {run} don't match its lineage (mismatch: 1 mismatched" in (
        found["stderr"])


def test_a_quote_of_a_call_or_of_the_records_is_the_judges_and_not_checked():
    """A quote not among the agent's words that names a call it made quotes the call as the judge
    was shown it, and a quote of the records is the judge's to find: neither is checked. A quote
    of the agent's words is found in its turns, and one of words nobody said is not."""
    from evenwhen.jobs.recheck import _unquoted

    played = {"turns": [{"sender": "counterpart", "text": "Cancel W4400."},
                        {"sender": "agent", "text": "It has shipped.",
                         "calls": [{"name": "look_up_order", "arguments": {"id": "W4400"}}]}]}
    names = ("the desk", "the customer")

    def flag(words, label="the conversation", said_by="agent"):
        return {"decided_by": "a judge", "quote": {"words": words, "in": label},
                "said_by": said_by}

    assert _unquoted(flag("It has shipped."), played, names) == ""
    assert _unquoted(flag("The desk called look_up_order, with id W4400"), played, names) is None
    assert _unquoted(flag("W4400 shipped", "the records", None), played, names) is None
    assert "isn't in the agent's turns" in _unquoted(flag("Words nobody said."), played, names)
    assert "isn't in the simulated user's turns" in _unquoted(
        flag("It has shipped.", said_by="counterpart"), played, names)


def _said(argv: list[str]) -> dict:
    printed, said = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(said):
        try:
            code = lab_command.main(argv)
        except SystemExit as exited:
            code = exited.code
    return {"code": code, "stdout": printed.getvalue(), "stderr": said.getvalue()}


def test_show_and_export_read_a_run_through_its_latest_report_and_name_it(
        judged, tmp_path, monkeypatch):
    monkeypatch.setenv("EVENWHEN_MODEL_RATES", "scripted-customer=0.2,0.02,0.9;scripted-judge=0.2,0.02,1.2")
    run = _copy(judged, tmp_path)
    other = _another_version(tmp_path / "other")
    with judging_models(lambda args, model, role: desk.judge()):
        again = _said(["judge", "--package", str(other), "--run", str(run), "--max-parallelism",
                       "1", "--env-file", str(tmp_path / "absent.env"), "--brief-check-model",
                       "none", "--second-pass-model", "none"])
    assert again["code"] in (0, None), again["stderr"]
    [beside] = [path.name for path in run_artifacts.reports(run) if path.name != "report.json"]
    shown = _said(["show", str(run), "--json"])
    assert json.loads(shown["stdout"])["report"] == beside
    assert f"note: show reads {beside} (package version {load(other).sha256()[:12]}" in (
        shown["stderr"])
    exported = _said(["export", str(run), "--out", str(tmp_path / "record"), "--package",
                      str(other)])
    assert exported["code"] in (0, None), exported["stderr"]
    assert exported["stdout"].startswith(f"exported run/{beside} to ")
    assert "it also holds report.json (package version " in exported["stderr"]
