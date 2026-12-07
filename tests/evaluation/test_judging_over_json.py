"""The judge, the estimate and the simulated user a run's caller supplies, reached through JSON
text alone behind Evenwhen's service (``loopback.py``), play and judge the same conversations as
those the job builds in its own process. Each keeps its record in a folder of its own, which the
run's folder never holds: the order desk's scripted run, played and judged once each way, writes
the same reports and the same run, and every model is sent the same prompts, byte for byte; a run
whose judging its deadline stopped is finished to the same report either way."""
from __future__ import annotations

import dataclasses
import threading
import time
from pathlib import Path

import pytest

import order_desk_scripted as desk
from evenwhen.episodes.deadline import Deadline
from evenwhen.episodes.model_simulated_user import ModelSimulatedUser
from evenwhen.estimates.in_process import InProcessEstimates
from evenwhen.evaluation.judge_in_process import InProcessJudge
from evenwhen.evaluation.run_records import RunRecords
from evenwhen.jobs.play import play
from evenwhen.jobs.play_settings import PlayRequest
from loopback import Kept, estimates_over_json, judge_over_json, simulated_user_over_json
from test_library_jobs import ScriptedClients
from test_the_price_limit import _request
from test_the_simulated_user_over_json import Recording, _package, _read, _run_files

#: The files Evenwhen's side keeps of a run, which a run played in the job's process holds in its
#: own folder and a run played through JSON holds in none of it: the record of each model call,
#: the replies saved for the judge's prompts and the projection of each pass. The lineage lists
#: the run's files with them.
EVENWHENS_RECORD = {"call_logs/counterpart.jsonl", "call_logs/judge.jsonl", "answers.json",
                    "pass_estimates.jsonl", "lineage.json"}

#: Where the judge and the estimate keep their record under the service's folder, and where the
#: simulated user keeps its call log.
JUDGE_RECORDS, SIMULATED_USER = "records", "simulated_user"


class Judged:
    """The scripted judge, keeping everything each call sends it but the routing session, which
    names the run's identifier and the time its pass began."""

    def __init__(self, judge) -> None:
        self.judge, self.model = judge, judge.model
        self.sent: list[tuple[str, str, str, int]] = []
        self._lock = threading.Lock()

    def complete_with_metadata(self, page, *, system, schema, session=None, cached_prefix=0,
                               **sent):
        with self._lock:
            self.sent.append((system, page, repr(schema), cached_prefix))
        return self.judge.complete_with_metadata(page, system=system, schema=schema,
                                                 session=session, cached_prefix=cached_prefix,
                                                 **sent)


def _through_json(request: PlayRequest, service: Path, kept: list[Kept]) -> PlayRequest:
    """``request`` with the simulated user, the judge and the estimate supplied by its caller:
    the scripted ones its clients give, each played in this process behind Evenwhen's service,
    which keeps its record under ``service``; each service, as it is made, added to ``kept``."""
    clients, records = request.clients, RunRecords.under(service / JUDGE_RECORDS)

    def reached(made):
        loopback, service_kept = made
        kept.append(service_kept)
        return loopback

    def judge(asked):
        return reached(judge_over_json(InProcessJudge(
            clients.judge, at_once=request.settings.judging_max_parallelism, records=records)))

    user = reached(simulated_user_over_json(ModelSimulatedUser(clients.customer),
                                            service / SIMULATED_USER))
    estimating = reached(estimates_over_json(InProcessEstimates(service / JUDGE_RECORDS,
                                                                records)))
    return dataclasses.replace(request, services=dataclasses.replace(
        request.services, simulated_user=lambda *_: user, judge=judge,
        estimates=lambda *_: estimating))


def _assert_the_same(one: Path, other: Path, one_root: Path, other_root: Path) -> None:
    """The runs at ``one`` and ``other`` hold the same files but Evenwhen's record, and each the
    same, apart from what differs between any two runs and the model cost, which a report reads
    from the call logs Evenwhen's record of the run holds."""
    ones, others = _run_files(one), _run_files(other)
    assert set(ones) - EVENWHENS_RECORD == set(others) - EVENWHENS_RECORD
    for name in sorted(set(ones) - EVENWHENS_RECORD):
        assert _read(ones[name], str(one_root)) == _read(others[name], str(other_root)), name


def _played(tmp_path: Path, *, through_json: bool) -> dict:
    root = tmp_path / ("over_json" if through_json else "in_process")
    root.mkdir()
    service, kept = root / "service", []
    customer, the_judge = Recording(), Judged(desk.judge())
    out = desk.runs_of(root) / "run"
    request = _request(_package(root), out, ScriptedClients(customer, the_judge))
    played = play(_through_json(request, service, kept) if through_json else request)
    assert not played.failed
    record = service / JUDGE_RECORDS
    return {"root": root, "out": out, "sent": customer.sent, "judged": the_judge.sent,
            "kept": kept, "record": (record / next(path.name for path in record.iterdir())
                                     if through_json else out)}


def test_a_run_played_and_judged_through_json_is_the_run_played_and_judged_in_process(
        tmp_path):
    in_process = _played(tmp_path, through_json=False)
    through_json = _played(tmp_path, through_json=True)
    assert in_process["sent"] and through_json["sent"] == in_process["sent"]
    # The judge is asked several prompts at once, so they reach it in any order.
    assert in_process["judged"] and sorted(through_json["judged"]) == sorted(in_process["judged"])
    calls = [call for kept in through_json["kept"] for call, _ in kept.requests]
    assert {"judge.judged", "judge.describe", "estimate.run", "estimate.passed",
            "simulated_user.next_message"} <= set(calls)
    for name in EVENWHENS_RECORD - {"lineage.json"}:
        assert not (through_json["out"] / name).exists(), name
    for name in EVENWHENS_RECORD - {"lineage.json", "call_logs/counterpart.jsonl"}:
        assert (_read(through_json["record"] / name, str(through_json["root"]))
                == _read(in_process["record"] / name, str(in_process["root"]))), name
    _assert_the_same(in_process["out"], through_json["out"], in_process["root"],
                     through_json["root"])


def _passes_once(asked: threading.Event) -> Deadline:
    """A deadline that passes once ``asked`` is set, and not before."""

    class Passing(Deadline):
        @property
        def at(self) -> float:
            return self.started if asked.is_set() else self.started + self.seconds

    return Passing(time.monotonic(), 1800.0)


class _Asked:
    """The scripted judge, which marks ``asked`` once it is first called and gives its first
    answer once the stop that marking brings has reached the judge."""

    def __init__(self, judge, asked: threading.Event) -> None:
        self.judge, self.asked, self.model = judge, asked, judge.model

    def complete_with_metadata(self, page, **sent):
        if not self.asked.is_set():
            self.asked.set()
            time.sleep(0.4)
        return self.judge.complete_with_metadata(page, **sent)


def _stopped_and_finished(tmp_path: Path, *, through_json: bool) -> dict:
    root = tmp_path / ("over_json" if through_json else "in_process")
    root.mkdir()
    package, service = _package(root), root / "service"
    run = desk.runs_of(root) / "stopped"
    asked = threading.Event()

    def asked_for(request: PlayRequest) -> PlayRequest:
        return _through_json(request, service, []) if through_json else request

    stopped = play(asked_for(_request(package, run, ScriptedClients(
        desk.Customer(), _Asked(desk.judge(), asked)), deadline=_passes_once(asked))))
    assert stopped.failed and not (run / "report.json").exists()
    assert stopped.unfinished is not None and stopped.unfinished.stopped_by == "deadline"
    finished = play(asked_for(_request(package, run, ScriptedClients(
        desk.Customer([]), desk.judge()), settings={"resume": True, "finish": True})))
    assert not finished.failed
    return {"root": root, "out": run}


@pytest.mark.usefixtures("_rated")
def test_a_judging_stopped_by_its_deadline_through_json_is_finished_as_one_in_process(
        tmp_path):
    in_process = _stopped_and_finished(tmp_path, through_json=False)
    through_json = _stopped_and_finished(tmp_path, through_json=True)
    for name in ("report.json", "report.md"):
        assert (_read(through_json["out"] / name, str(through_json["root"]))
                == _read(in_process["out"] / name, str(in_process["root"]))), name


@pytest.fixture
def _rated(monkeypatch):
    from test_a_registered_agent import RATES
    monkeypatch.setenv("EVENWHEN_MODEL_RATES", RATES)
