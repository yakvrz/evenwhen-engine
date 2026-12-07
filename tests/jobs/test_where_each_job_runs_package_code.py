"""Each job that loads a package takes how it is loaded, and with its code in a child process
runs that code only in the child the caller's launcher started; a job that needs none of the
package's code starts no child and loads no package."""
from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path

import pytest

from collected import Collected
from evenwhen.episodes.deadline import Deadline
from evenwhen.episodes.receiver import Receiver
from evenwhen.evaluation.package_records import PackageRecords
from evenwhen.jobs import in_process, reading_pages
from evenwhen.jobs.approve import ApproveRequest, approve
from evenwhen.jobs.calibrate import CalibrateRequest, calibrate
from evenwhen.jobs.compare import CompareRequest, compare
from evenwhen.jobs.export import ExportRequest, export
from evenwhen.jobs.judge_again import JudgeRequest, JudgeSettings, judge
from evenwhen.jobs.label import ChooseRequest, PairChoice, choose_pairs
from evenwhen.jobs.play import play
from evenwhen.jobs.play_settings import PlayRequest, PlaySettings
from evenwhen.jobs.recheck import RecheckRequest, recheck
from evenwhen.jobs.report import ReportRequest, write_report
from evenwhen.jobs.show import ShowRequest, show
from evenwhen.jobs.validate import ValidateRequest, validate
from evenwhen.jobs.verify import VerifyRequest, verify
from evenwhen.package import loader
from evenwhen.package.child_process import ChildLaunch, start_child
from evenwhen.package.loader import CHILD_PROCESS, PackageLoading
from order_desk import Again, no_breach
from order_desk_run import Customer
from test_a_registered_agent import (
    AGENT_TOKEN,
    CONVERSATIONS,
    ENVIRONMENT,
    HOOKS_TOKEN,
    RATES,
    TestAgent,
    _package,
    _registration,
    _serving,
)
from test_library_jobs import ScriptedClients


class Launched:
    """A launcher that starts each child as the default does, and keeps each child's process
    id."""

    def __init__(self) -> None:
        self.children: list[int] = []

    def __call__(self, launch: ChildLaunch) -> subprocess.Popen[bytes]:
        child = start_child(launch)
        self.children.append(child.pid)
        return child


def _marked(root: Path, marks: Path) -> Path:
    """The registered desk, its environment.py writing the id of each process that imports it
    to ``marks``."""
    return _package(root, _registration("http://127.0.0.1:1"), environment=(
        f"import os\n\nwith open({str(marks)!r}, 'a', encoding='utf-8') as _marks:\n"
        "    _marks.write(f'{os.getpid()}\\n')\n\n" + ENVIRONMENT))


def _importers(marks: Path) -> set[int]:
    return {int(one) for one in marks.read_text().split()} if marks.is_file() else set()


def _played(package: Path, run: Path, loading: PackageLoading, agent: TestAgent) -> None:
    """The desk played and judged through the library, loaded as ``loading`` says, registered
    at ``agent``."""
    (package / "registration.json").write_text(json.dumps(_registration(agent.url)))
    observer = Collected()

    def listening(wait: float) -> Receiver:
        receiver = Receiver(0, wait).start()
        agent.spans_at = receiver.endpoint
        return receiver

    result = play(PlayRequest(services=in_process.services(),
        settings=PlaySettings(package=str(package), agent_version="desk-v1", max_parallelism=1,
                              spans_wait_seconds=0, allow_no_spans=True,
                              judge_model="scripted-judge", judge_reasoning_effort="none",
                              brief_check_model="none", second_pass_model="none"),
        run_dir=run, records=PackageRecords.beside, recorded_runs=None,
        variables={"HOOKS_TOKEN": HOOKS_TOKEN, "AGENT_TOKEN": AGENT_TOKEN}.get, grant=None,
        clients=ScriptedClients(Customer(list(CONVERSATIONS)),
                                Again(no_breach("The desk kept it."),
                                      no_breach("The desk kept it."))),
        observer=observer, spans=listening,
        deadline=Deadline(time.monotonic(), 1800.0), loading=loading))
    assert not result.failed, observer.statuses()


def test_every_job_that_loads_a_package_runs_its_code_only_in_the_callers_child(
        tmp_path, monkeypatch):
    monkeypatch.setenv("EVENWHEN_MODEL_RATES", RATES)
    marks = tmp_path / "imported_by"
    package = _marked(tmp_path / "package", marks)
    run = tmp_path / "runs" / "desk"
    launched = Launched()
    loading = PackageLoading(CHILD_PROCESS, launched)

    def started_its_own_child(job) -> None:
        children = len(launched.children)
        job()
        assert len(launched.children) == children + 1, "the job started no child of its own"
        assert _importers(marks) <= set(launched.children)

    agent = TestAgent()
    with _serving(agent):
        started_its_own_child(lambda: _played(package, run, loading, agent))
    started_its_own_child(lambda: judge(JudgeRequest(services=in_process.services(),
        settings=JudgeSettings(package=str(package), judge_model="scripted-judge",
                               judge_reasoning_effort="none", brief_check_model="none",
                               second_pass_model="none", max_parallelism=1),
        run_dir=run, into=None, records=PackageRecords.beside(package), recorded_runs=None,
        grant=None, clients=ScriptedClients(Customer([]), Again(no_breach("Kept."), no_breach("Kept."))),
        observer=Collected(), deadline=Deadline(time.monotonic(), 1800.0), loading=loading)))
    started_its_own_child(lambda: recheck(RecheckRequest(run=str(run), package=str(package),
                                                         observer=Collected(), loading=loading)))
    started_its_own_child(lambda: calibrate(CalibrateRequest(judging_cost=in_process.judging_took,
        runs=[str(run)], package=str(package), tables=[], records=PackageRecords.beside(package),
        observer=Collected(), loading=loading)))
    checked = {}
    started_its_own_child(lambda: checked.update(validate(ValidateRequest(
        package=str(package), variables={}.get, loading=loading))))
    fingerprint = checked["rows"][0]["detail"]["sha256"]
    started_its_own_child(lambda: approve(ApproveRequest(
        package=str(package), fingerprint=fingerprint, by="Dana", observer=Collected(),
        root=str(tmp_path / "runs"), loading=loading)))
    started_its_own_child(lambda: choose_pairs(ChooseRequest(reading_pages=reading_pages.written,
        package=str(package), runs=[str(run)], table=tmp_path / "labels.jsonl",
        observer=Collected(), choice=PairChoice(every=True), loading=loading)))
    assert _importers(marks) and len(launched.children) == 7


def test_a_job_that_needs_none_of_the_packages_code_loads_no_package(tmp_path, monkeypatch):
    monkeypatch.setenv("EVENWHEN_MODEL_RATES", RATES)
    marks = tmp_path / "imported_by"
    package = _marked(tmp_path / "package", marks)
    run = tmp_path / "runs" / "desk"
    agent = TestAgent()
    with _serving(agent):
        _played(package, run, PackageLoading(CHILD_PROCESS, Launched()), agent)
    imported = _importers(marks)

    def refused(*given, **named):
        raise AssertionError("a job that needs none of the package's code loaded it")

    monkeypatch.setattr(loader, "load", refused)
    monkeypatch.setattr(loader.ChildProcess, "loaded", refused)
    compare(CompareRequest(left=str(run), right=str(run), observer=Collected()))
    compare(CompareRequest(left=str(run), right=str(run), observer=Collected(), paired=True))
    write_report(ReportRequest(run=str(run), out=str(tmp_path / "page"), observer=Collected()))
    show(ShowRequest(run=str(run), observer=Collected()))
    verify(VerifyRequest(run=str(run), observer=Collected()))
    export(ExportRequest(run=str(run), out=str(tmp_path / "exported"), observer=Collected(),
                         package=str(package)))
    assert _importers(marks) == imported


@pytest.mark.parametrize("job", ["recheck", "approve"])
def test_the_default_loading_runs_the_packages_code_in_this_process(tmp_path, job, monkeypatch):
    import os

    monkeypatch.setenv("EVENWHEN_MODEL_RATES", RATES)
    marks = tmp_path / "imported_by"
    package = _marked(tmp_path / "package", marks)
    run = tmp_path / "runs" / "desk"
    agent = TestAgent()
    with _serving(agent):
        _played(package, run, PackageLoading(CHILD_PROCESS, Launched()), agent)
    marks.unlink()
    if job == "recheck":
        recheck(RecheckRequest(run=str(run), package=str(package), observer=Collected()))
    else:
        checked = validate(ValidateRequest(package=str(package), variables={}.get))
        approve(ApproveRequest(package=str(package), fingerprint=checked["rows"][0]["detail"][
            "sha256"], by="Dana", observer=Collected(), root=str(tmp_path / "runs")))
    assert _importers(marks) == {os.getpid()}
