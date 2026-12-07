"""Through the library: every form of comparison writes its files to the folder its caller names;
a run resumed with every conversation played and none judged is judged when its caller asks to
finish it; and a package with no registration loads into a child process for a job that reaches
neither its agent nor its systems, and is refused there for one that plays it."""
from __future__ import annotations

import dataclasses
import json
import time
from pathlib import Path

import pytest

import order_desk_scripted as desk
from collected import Collected
from evenwhen.core.refusal import Refusal
from evenwhen.episodes.deadline import Deadline
from evenwhen.evaluation.package_records import PackageRecords
from evenwhen.jobs import in_process
from evenwhen.jobs.compare import CompareRequest, compare
from evenwhen.jobs.judge_again import JudgeRequest, JudgeSettings, judge
from evenwhen.jobs.play import play
from evenwhen.jobs.recheck import RecheckRequest, recheck
from evenwhen.package.loader import CHILD_PROCESS, PackageLoading
from test_library_jobs import ScriptedClients
from test_the_price_limit import _report, _request
from test_where_each_job_runs_package_code import Launched


def _played(tmp_path: Path, name: str, **settings) -> tuple[Path, Path]:
    package = desk.package(tmp_path / name)
    run = desk.runs_of(tmp_path) / name
    assert not play(_request(package, run, ScriptedClients(desk.Customer(), desk.judge()),
                             settings=settings)).failed
    return package, run


@pytest.mark.parametrize("form", [{}, {"paired": True}, {"new": True}, {"reliability": True}])
def test_every_form_of_comparison_writes_its_files_to_the_folder_named(tmp_path, form):
    _, first = _played(tmp_path, "first")
    _, second = _played(tmp_path, "second")
    folder = tmp_path / "compared"
    # A comparison of passes reads one pass alone, which is all a single pass shows.
    right = None if form.get("reliability") else str(second)
    compared = compare(CompareRequest(left=str(first), right=right, observer=Collected(),
                                      out_dir=str(folder), **form))
    assert json.loads((folder / "comparison.json").read_text()) == json.loads(
        json.dumps(compared.comparison))
    assert (folder / "comparison.md").read_text() == compared.rendered


def test_a_played_run_not_judged_is_judged_when_its_caller_asks_to_finish_it(tmp_path):
    package = desk.package(tmp_path)
    run = desk.runs_of(tmp_path) / "unjudged"
    stopped = play(_request(package, run, ScriptedClients(desk.Customer(), desk.judge()),
                            deadline=Deadline(time.monotonic(), 1800.0, cancel=lambda: (
                                "stop" if (run / "episodes.jsonl").is_file() else None))))
    receipt = json.loads((run / "lineage.json").read_text())["receipt"]
    assert stopped.failed and receipt["cancelled"]["during"] == "judging"
    said = Collected()
    told = play(dataclasses.replace(_request(
        package, run, ScriptedClients(desk.Customer([]), desk.judge()),
        settings={"resume": True}), observer=said))
    assert not told.failed and not (run / "report.json").exists()
    assert "The run isn't judged" in said.statuses()
    finished = play(_request(package, run, ScriptedClients(desk.Customer([]), desk.judge()),
                             settings={"resume": True, "finish": True}))
    assert not finished.failed
    assert finished.charged_usd == _report(run)["charges"]["price_usd"] > 0


def test_a_package_with_no_registration_loads_into_a_child_only_for_a_job_that_does_not_play_it(
        tmp_path, monkeypatch):
    monkeypatch.setenv("EVENWHEN_MODEL_RATES", "scripted-customer=0.2,0.02,0.9;scripted-judge=0.2,0.02,1.2")
    package, run = _played(tmp_path, "unregistered")
    launched = Launched()
    loading = PackageLoading(CHILD_PROCESS, launched)
    judged = judge(JudgeRequest(services=in_process.services(),
        settings=JudgeSettings(package=str(package), brief_check_model="none",
                               second_pass_model="none", max_parallelism=1),
        run_dir=run, into=None, records=PackageRecords.beside(package), recorded_runs=None,
        grant=None, clients=ScriptedClients(desk.Customer(), desk.judge()), observer=Collected(),
        deadline=Deadline(time.monotonic(), 1800.0), loading=loading))
    assert not judged.failed
    assert recheck(RecheckRequest(run=str(run), package=str(package), observer=Collected(),
                                  loading=loading))["status"] == "passed"
    assert len(launched.children) == 2
    with pytest.raises(Refusal, match="has no registration.json"):
        play(_request(package, desk.runs_of(tmp_path) / "played", ScriptedClients(
            desk.Customer(), desk.judge()), loading=loading))
