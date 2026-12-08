"""A run's conversations are listed in the order the run planned them, whatever order they
finished playing in and whatever order its report holds them in: by ``show``, by the report and
by ``recheck``."""
from __future__ import annotations

import contextlib
import io
import json
import shutil
from pathlib import Path

import pytest

import lab_command
import order_desk_run as desk
from evenwhen.core.data import read_jsonl, write_jsonl
from evenwhen.evaluation.results_run import read_run, run_and_report
from evenwhen.runs import artifacts as run_artifacts
from evenwhen.runs import lineage, verification


@pytest.fixture(scope="module")
def finished_backwards(tmp_path_factory) -> dict:
    """The order desk's run of four conversations, judged, recorded as having finished in the
    reverse of the order it planned them."""
    tmp_path = tmp_path_factory.mktemp("finished_backwards")
    out = desk.runs_of(tmp_path) / "played"
    ran = desk.run(tmp_path, out)
    _rewritten(out, run_artifacts.EPISODES, "episodes",
               lambda path: write_jsonl(path, list(read_jsonl(path))[::-1]))
    planned = [str(one["episode"]) for one in read_jsonl(out / run_artifacts.PLANNED_EPISODES)]
    return {"out": out, "package": ran["package"], "planned": planned}


def _ran(argv: list) -> dict:
    printed, said = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(said):
        try:
            code = lab_command.main(argv)
        except SystemExit as exited:
            code = exited.code
    return {"code": code, "stdout": printed.getvalue(), "stderr": said.getvalue()}


def _rewritten(run: Path, name: str, recorded_as: str, rewrite) -> None:
    """``rewrite`` the run's file ``name``, and record its fingerprint again."""
    path = run / name
    rewrite(path)
    lineage.record_artifacts(run, {recorded_as: path}, rewritten=(recorded_as,))
    assert verification.verify_run(run)["lineage"] == verification.VERIFIED


def test_the_conversations_finished_and_were_judged_in_other_orders_than_planned(
        finished_backwards):
    out, planned = finished_backwards["out"], finished_backwards["planned"]
    finished = [str(row["episode"]) for row in read_jsonl(out / run_artifacts.EPISODES)]
    judged = [str(one["conversation_id"]) for one in
              json.loads((out / run_artifacts.REPORT).read_text())["conversations"]]
    assert len(planned) == 4
    assert finished != planned
    assert judged != planned


def test_show_lists_the_conversations_in_the_order_planned(finished_backwards):
    out, planned = finished_backwards["out"], finished_backwards["planned"]
    shown = json.loads(_ran(["show", str(out), "--json"])["stdout"])
    printed = _ran(["show", str(out)])["stdout"]
    assert [one["conversation_id"] for one in shown["conversations"]] == planned
    assert all(one in printed for one in planned)
    assert sorted(planned, key=printed.index) == planned


def test_the_report_reads_its_conversations_and_flags_in_the_order_planned(finished_backwards):
    out, planned = finished_backwards["out"], finished_backwards["planned"]
    run, _, report = run_and_report(out)
    ran = read_run(run, report)
    assert [str(row["episode"]) for row in ran.rows] == planned
    assert [str(one["conversation_id"]) for one in ran.report["conversations"]] == planned
    flagged = list(dict.fromkeys(flag.episode for flag in ran.flags))
    assert len(flagged) > 1
    assert flagged == [one for one in planned if one in flagged]


def test_recheck_lists_what_differs_in_the_order_planned(finished_backwards, tmp_path):
    out, planned = finished_backwards["out"], finished_backwards["planned"]
    run = tmp_path / "run"
    shutil.copytree(out, run)

    def every_code_outcome_turned(path: Path) -> None:
        report = json.loads(path.read_text(encoding="utf-8"))
        for episode in report["conversations"]:
            for row in episode["requirements"]:
                if row.get("decided_by") == "code" and row["outcome"] is not None:
                    row["outcome"] = "no breach" if row["outcome"] == "breach" else "breach"
        path.write_text(json.dumps(report), encoding="utf-8")

    _rewritten(run, run_artifacts.REPORT, "report", every_code_outcome_turned)
    said = _ran(["recheck", str(run), "--package", str(finished_backwards["package"]), "--json"])
    named = list(dict.fromkeys(one["conversation_id"]
                               for one in json.loads(said["stdout"])["code"]["mismatched"]))
    assert len(named) > 1
    assert named == [one for one in planned if one in named]
