"""What a run or a judging that stopped short of its report says, as data on its result, of how
it is finished from the files it left: played and judged through the library on the scripted
order desk, each stop it can reach, and the finishing it names done, to a report."""
from __future__ import annotations

import dataclasses
import threading
import time
from pathlib import Path

import pytest

import order_desk_scripted as desk
from collected import Collected
from evenwhen.core.refusal import Refusal
from evenwhen.core.unfinished import BY_JUDGING, BY_RESUMING, REFUSED, Unfinished
from evenwhen.episodes.deadline import Deadline
from evenwhen.evaluation.stop_watcher import CHECKED_EVERY
from evenwhen.jobs.judge_again import judge
from evenwhen.jobs.play import play
from evenwhen.jobs.play_settings import PlayRequest
from four_files import variant
from test_a_registered_agent import RATES
from test_a_run_with_no_episode import _failing
from test_library_jobs import ScriptedClients
from test_the_price_limit import _request
from test_what_a_statement_names import _judging


@pytest.fixture(autouse=True)
def _priced(monkeypatch):
    # A run resumed is priced at the models it recorded, so the scripted ones have rates.
    monkeypatch.setenv("EVENWHEN_MODEL_RATES", RATES)


#: How long the first call waits once it marks itself asked: the judge is told of a stop the
#: developer's side sees within :data:`~evenwhen.evaluation.stop_watcher.CHECKED_EVERY`.
TOLD_WITHIN = 20 * CHECKED_EVERY


class Asked:
    """A scripted judge that marks ``asked`` once it is first called, and gives its first answer
    once a stop that marking brings has reached the judge."""

    def __init__(self, judge, asked: threading.Event, fails: bool = False) -> None:
        self.judge, self.asked, self.fails = judge, asked, fails
        self.model = judge.model

    def complete_with_metadata(self, page, **sent):
        if not self.asked.is_set():
            self.asked.set()
            time.sleep(TOLD_WITHIN)
        if self.fails:
            raise RuntimeError("the provider answered 503: Service Unavailable")
        return self.judge.complete_with_metadata(page, **sent)


def _passes_once(asked: threading.Event) -> Deadline:
    """A deadline that passes once ``asked`` is set, and not before."""

    class Passing(Deadline):
        @property
        def at(self) -> float:
            return self.started if asked.is_set() else self.started + self.seconds

    return Passing(time.monotonic(), 1800.0)


def _cancelled_once(asked: threading.Event) -> Deadline:
    return Deadline(time.monotonic(), 1800.0,
                    cancel=lambda: "the customer asked" if asked.is_set() else None)


def _finished(package: Path, run: Path) -> None:
    """The run resumed as a caller finishes it, judged where every conversation is recorded, to
    its report."""
    resumed = play(_request(package, run, ScriptedClients(desk.Customer([]), desk.judge()),
                            settings={"resume": True, "finish": True}))
    assert not resumed.failed and resumed.unfinished is None
    assert (run / "report.json").is_file()


@pytest.mark.parametrize("deadline, stopped_by", [(_passes_once, "deadline"),
                                                  (_cancelled_once, "cancelled")],
                         ids=["the deadline", "the caller"])
def test_a_run_stopped_while_it_is_judged_is_finished_by_judging(tmp_path, deadline,
                                                                 stopped_by):
    package = desk.package(tmp_path)
    run = desk.runs_of(tmp_path) / "stopped"
    asked = threading.Event()
    told = Collected()
    request = _request(package, run, ScriptedClients(desk.Customer(), Asked(desk.judge(), asked)),
                       deadline=deadline(asked))
    stopped = play(dataclasses.replace(request, observer=told))
    assert stopped.failed
    assert stopped.unfinished == Unfinished(stopped_by, BY_JUDGING)
    assert not any(one.startswith("run: ") for one in told.stated), told.stated
    assert "\nrun: " in "\n" + told.statuses()
    _finished(package, run)


def test_a_run_stopped_while_it_plays_is_finished_by_resuming(tmp_path):
    package = desk.package(tmp_path)
    run = desk.runs_of(tmp_path) / "late"
    stopped = play(_request(package, run, ScriptedClients(desk.Customer(), desk.judge()),
                            deadline=Deadline(time.monotonic() - 60.0, 1.0)))
    assert stopped.failed and stopped.unfinished == Unfinished("deadline", BY_RESUMING)
    resumed = play(_request(package, run, ScriptedClients(desk.Customer(), desk.judge()),
                            settings={"resume": True}))
    assert not resumed.failed and (run / "report.json").is_file()


def test_a_run_whose_agent_stops_answering_part_way_is_finished_by_resuming(tmp_path):
    package = desk.package(tmp_path)
    run = desk.runs_of(tmp_path) / "unreachable"
    with _failing():
        stopped = play(_request(package, run,
                                ScriptedClients(desk.Customer([(desk.FIRST[0],)]), desk.judge())))
    assert stopped.failed and stopped.unfinished == Unfinished("unreachable", BY_RESUMING)
    resumed = play(_request(package, run, ScriptedClients(desk.Customer(), desk.judge()),
                            settings={"resume": True}))
    assert not resumed.failed and (run / "report.json").is_file()


def test_a_run_no_span_reached_is_finished_by_resuming_with_no_spans_allowed(tmp_path):
    # The desk reports no tool call of its own, and exports no span.
    silent = desk.SCRIPTED_AGENT.replace("        if call is None:\n", "        if True:\n")
    package = variant(tmp_path, files={"agent.py": silent})
    run = desk.runs_of(tmp_path) / "no_spans"
    def asked(customer, *, spans: bool, **settings) -> PlayRequest:
        request = _request(package, run, ScriptedClients(customer, desk.judge()),
                           settings={"no_judge": True, **settings})
        return dataclasses.replace(request, settings=dataclasses.replace(
            request.settings, allow_no_spans=not spans))

    stopped = play(asked(desk.Customer(), spans=True))
    assert stopped.failed
    assert stopped.unfinished == Unfinished("no_spans", BY_RESUMING, allow_no_spans=True)
    with pytest.raises(Refusal):
        play(asked(desk.Customer(), spans=True, resume=True))
    resumed = play(asked(desk.Customer(desk.CONVERSATIONS[1:]), spans=False, resume=True))
    assert not resumed.failed and resumed.unfinished is None


def test_a_run_whose_judging_a_provider_failed_is_finished_by_judging(tmp_path):
    package = desk.package(tmp_path)
    run = desk.runs_of(tmp_path) / "refused"
    failing = Asked(desk.judge(), threading.Event(), fails=True)
    with pytest.raises(Refusal) as refused:
        play(_request(package, run, ScriptedClients(desk.Customer(), failing)))
    assert refused.value.unfinished == Unfinished(REFUSED, BY_JUDGING)
    _finished(package, run)


def test_a_judging_stopped_short_is_finished_by_judging_again(tmp_path):
    package = desk.package(tmp_path)
    run = desk.runs_of(tmp_path) / "unjudged"
    assert not play(_request(package, run, ScriptedClients(desk.Customer(), desk.judge()),
                             settings={"no_judge": True})).failed
    found = {"package": package, "runs": run.parent}
    told = Collected()
    stopped = judge(_judging(found, run, told, deadline=Deadline(time.monotonic() - 60.0, 1.0)))
    assert stopped.failed and stopped.unfinished == Unfinished("deadline", BY_JUDGING)
    assert told.stated and not any(one.startswith("judge: ") for one in told.stated)
    assert "judge: the 1s limit from --deadline-seconds" in told.statuses()
    finished = judge(_judging(found, run, Collected()))
    assert not finished.failed and finished.unfinished is None
