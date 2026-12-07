"""A run whose simulated user or judge is Evenwhen's service, which could not be reached or broke
off: the run stops there with what happened, as a run its caller cancels, and is finished to the
report of a run that never stopped, by resuming it where it stopped while it played and by
judging it again where it stopped while it was judged."""
from __future__ import annotations

import dataclasses
import json
from collections.abc import Iterator
from pathlib import Path

import order_desk_scripted as desk
from evenwhen.cli.main import main as dispatch
from evenwhen.core.provider_errors import RunLimitReached
from evenwhen.core.unfinished import BY_JUDGING, BY_RESUMING, Unfinished
from evenwhen.episodes.model_simulated_user import ModelSimulatedUser
from evenwhen.episodes.simulated_user import Asked, Message
from evenwhen.episodes.stops import ServiceFailed
from evenwhen.evaluation.judge_in_process import InProcessJudge
from evenwhen.evaluation.run_records import RunRecords
from evenwhen.evaluation.service import Service
from evenwhen.evaluation.service_client import ServiceClient
from evenwhen.jobs import in_process
from evenwhen.jobs.play import play
from test_a_registered_agent import RATES
from test_library_jobs import ScriptedClients, _apart_from_each_run
from test_the_price_limit import _report, _request, _without_prompts

#: What the simulated user's service says where it could not be reached.
UNREACHED = "Evenwhen's simulated user could not be reached: connection refused"


class Unreached:
    """``played``, until it has given ``given`` messages; every message after them fails, as a
    service that can no longer be reached."""

    def __init__(self, played: ModelSimulatedUser, given: int) -> None:
        self.played, self.left = played, given

    def describe(self) -> dict:
        return self.played.describe()

    def begin(self, run: str, *, resume: bool) -> None:
        self.played.begin(run, resume=resume)

    def end(self) -> None:
        self.played.end()

    def next_message(self, asked: Asked) -> Message:
        if self.left == 0:
            raise ServiceFailed(UNREACHED)
        self.left -= 1
        return self.played.next_message(asked)

    def end_conversation(self, conversation: str) -> None:
        self.played.end_conversation(conversation)


def _whole(tmp_path: Path, package: Path) -> dict:
    whole = desk.runs_of(tmp_path) / "whole"
    assert not play(_request(package, whole, ScriptedClients(desk.Customer(), desk.judge()))).failed
    return _without_prompts(_apart_from_each_run(_report(whole)))


def test_a_run_whose_simulated_user_could_not_be_reached_resumes_to_the_report_of_one_never_stopped(
        tmp_path, monkeypatch):
    monkeypatch.setenv("EVENWHEN_MODEL_RATES", RATES)
    package = desk.package(tmp_path)
    stopped = desk.runs_of(tmp_path) / "stopped"
    customer = desk.Customer()
    request = _request(package, stopped, ScriptedClients(customer, desk.judge()))
    unreached = Unreached(ModelSimulatedUser(customer), desk.drawn(desk.CONVERSATIONS[:2]))

    first = play(dataclasses.replace(request, services=dataclasses.replace(
        request.services, simulated_user=lambda *_: unreached)))

    assert first.failed and first.unfinished == Unfinished("cancelled", BY_RESUMING)
    summary = json.loads((stopped / "lineage.json").read_text())["receipt"]
    assert summary["cancelled"] == {"reason": UNREACHED, "not_played": 2, "during": "playing"}
    said = " ".join(request.observer.stated)
    assert UNREACHED in said and "Resuming the run plays the 2 left" in said
    left = ScriptedClients(desk.Customer(desk.CONVERSATIONS[2:]), desk.judge())
    assert not play(_request(package, stopped, left, settings={"resume": True})).failed
    assert _without_prompts(_apart_from_each_run(_report(stopped))) == _whole(tmp_path, package)


def _broken_off(judge: InProcessJudge):
    """``judge`` behind Evenwhen's service, reached through the service's client over a stream
    that breaks off once the first conversation judged has come through."""
    service = Service(judge=judge)

    def stream(body: str) -> Iterator[str]:
        texts = service.judged(body)
        yield next(texts)
        texts.close()

    return ServiceClient(service.answer, stream).judge()


def test_a_run_whose_judging_broke_off_is_judged_again_to_the_report_of_one_never_stopped(
        tmp_path, monkeypatch):
    monkeypatch.setenv("EVENWHEN_MODEL_RATES", RATES)
    package = desk.package(tmp_path)
    stopped = desk.runs_of(tmp_path) / "stopped"
    request = _request(package, stopped, ScriptedClients(desk.Customer(), desk.judge()))
    records = RunRecords.under(tmp_path / "service")

    def judge(asked):
        return _broken_off(InProcessJudge(request.clients.judge, at_once=1, records=records))

    first = play(dataclasses.replace(request, services=dataclasses.replace(
        request.services, judge=judge)))

    assert first.failed and first.unfinished == Unfinished("cancelled", BY_JUDGING)
    summary = json.loads((stopped / "lineage.json").read_text())["receipt"]
    assert summary["cancelled"] == {
        "reason": "Evenwhen's judge broke off the pass before it finished", "not_played": 0,
        "during": "judging"}
    assert not (stopped / "report.json").exists()
    finished = play(_request(package, stopped, ScriptedClients(desk.Customer([]), desk.judge()),
                             settings={"resume": True, "finish": True}))
    assert not finished.failed
    assert _without_prompts(_apart_from_each_run(_report(stopped))) == _whole(tmp_path, package)


class _Unanswered:
    """An estimate whose every call finds Evenwhen's service unreachable."""

    def __getattr__(self, name: str):
        def failed(*_, **__):
            raise ServiceFailed("Evenwhen's estimate could not be reached")
        return failed


def test_a_service_that_fails_before_a_run_is_said_with_what_to_do_and_no_traceback(
        tmp_path, capsys):
    package = desk.package(tmp_path)
    services = dataclasses.replace(in_process.services(), estimates=lambda *_: _Unanswered())

    code = dispatch(["run", "--package", str(package), "--out-dir", str(tmp_path / "run"),
                     "--agent-version", "desk-v1", "--estimate"], services=services)

    said = capsys.readouterr().err
    assert code == 1 and "Traceback" not in said
    assert ("error: Evenwhen's estimate could not be reached. Nothing more was played or judged: "
            "run the command again once Evenwhen's service answers") in said


#: What the simulated user's service says where the next reply would take the account's balance
#: below zero.
NO_CREDIT = RunLimitReached(
    "the run stopped: its next simulated user reply could take the account's balance below zero, "
    "with $0.01 left", ". Add credit to the balance, then resume the run.")


class OutOfCredit(Unreached):
    """``played``, until it has given ``given`` messages; every message after them is refused, as
    a service the account's balance no longer covers."""

    def next_message(self, asked: Asked) -> Message:
        if self.left == 0:
            raise NO_CREDIT
        self.left -= 1
        return self.played.next_message(asked)


def test_a_run_the_balance_stops_before_any_conversation_ends_resumes_to_the_whole_report(
        tmp_path, monkeypatch):
    monkeypatch.setenv("EVENWHEN_MODEL_RATES", RATES)
    package = desk.package(tmp_path)
    stopped = desk.runs_of(tmp_path) / "stopped"
    customer = desk.Customer()
    request = _request(package, stopped, ScriptedClients(customer, desk.judge()))
    out_of_credit = OutOfCredit(ModelSimulatedUser(customer), 0)

    first = play(dataclasses.replace(request, services=dataclasses.replace(
        request.services, simulated_user=lambda *_: out_of_credit)))

    assert first.failed and first.unfinished == Unfinished("cancelled", BY_RESUMING)
    summary = json.loads((stopped / "lineage.json").read_text())["receipt"]
    assert summary["cancelled"]["not_played"] == len(desk.CONVERSATIONS)
    said = " ".join(request.observer.stated)
    assert "could take the account's balance below zero" in said
    assert f"Resuming the run plays the {len(desk.CONVERSATIONS)} left" in said
    again = ScriptedClients(desk.Customer(), desk.judge())
    assert not play(_request(package, stopped, again, settings={"resume": True})).failed
    assert _without_prompts(_apart_from_each_run(_report(stopped))) == _whole(tmp_path, package)
