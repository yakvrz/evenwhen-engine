"""The checkpoints of a run played and judged through the library: a copy of its directory taken
at any of them, put back where the run was and finished, comes to the run's own report."""
from __future__ import annotations

import shutil
import time
from pathlib import Path

import order_desk_scripted as desk
from collected import Collected
from evenwhen.episodes.deadline import Deadline
from evenwhen.evaluation.package_records import PackageRecords
from evenwhen.jobs import in_process
from evenwhen.jobs.judge_again import JudgeRequest, JudgeSettings, judge
from evenwhen.jobs.play import play
from evenwhen.jobs.play_settings import RunControls
from test_a_registered_agent import RATES
from test_library_jobs import ScriptedClients, _apart_from_each_run
from test_the_price_limit import _report, _request, _without_prompts


def _compared(run: Path) -> dict:
    return _without_prompts(_apart_from_each_run(_report(run)))


def test_a_copy_taken_at_any_checkpoint_finishes_as_the_run_did(tmp_path, monkeypatch):
    monkeypatch.setenv("EVENWHEN_MODEL_RATES", RATES)
    package = desk.package(tmp_path)
    run = desk.runs_of(tmp_path) / "checked"
    copies: list[Path] = []

    def checkpoint(at: Path) -> None:
        copy = tmp_path / "copies" / str(len(copies))
        shutil.copytree(at, copy)
        copies.append(copy)

    played = play(_request(package, run, ScriptedClients(desk.Customer(), desk.judge()),
                           controls=RunControls(checkpoint=checkpoint)))
    assert not played.failed
    assert len(copies) == 2
    finished = _compared(run)
    kept = tmp_path / "finished"
    shutil.move(run, kept)
    for copy in copies:
        shutil.rmtree(run, ignore_errors=True)
        shutil.copytree(copy, run)
        if (run / "report.json").is_file():
            again = play(_request(package, run, ScriptedClients(desk.Customer([]), desk.judge()),
                                  settings={"resume": True}))
        else:
            again = judge(JudgeRequest(services=in_process.services(),
                settings=JudgeSettings(package=str(package), brief_check_model="none",
                                       second_pass_model="none", max_parallelism=1),
                run_dir=run, into=None, records=PackageRecords.beside(package),
                recorded_runs=run.parent.parent, grant=None,
                clients=ScriptedClients(desk.Customer([]), desk.judge()),
                observer=Collected(), deadline=Deadline(time.monotonic(), 1800.0)))
        assert not again.failed, copy
        assert _compared(run) == finished, copy
