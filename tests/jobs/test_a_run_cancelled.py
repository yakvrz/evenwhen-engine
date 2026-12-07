"""A run its caller stops part way, through the library: recorded with the caller's reason, and
resumed to the report of the run played without a stop, whether it stopped between two
conversations or in the middle of one, apart from what the discarded attempt cost to play."""
from __future__ import annotations

import json
import time

import order_desk_scripted as desk
from evenwhen.core.unfinished import BY_RESUMING, Unfinished
from evenwhen.episodes.deadline import Deadline
from evenwhen.jobs.play import play
from test_a_registered_agent import RATES
from test_library_jobs import ScriptedClients, _apart_from_each_run
from test_the_price_limit import _report, _request, _without_prompts

#: Why the caller stops the run.
REASON = "the customer's subscription ended"


def test_a_run_its_caller_stops_part_way_resumes_to_the_report_of_one_never_stopped(
        tmp_path, monkeypatch):
    # A run resumed is priced at the models it recorded, so the scripted ones have rates.
    monkeypatch.setenv("EVENWHEN_MODEL_RATES", RATES)
    package = desk.package(tmp_path)
    runs = desk.runs_of(tmp_path)
    stopped = runs / "stopped"
    customer = desk.Customer()
    cancel = customer.stop_once_drawn(desk.drawn(desk.CONVERSATIONS[:2]), REASON)
    first = play(_request(package, stopped, ScriptedClients(customer, desk.judge()),
                          deadline=Deadline(time.monotonic(), 1800.0, cancel=cancel)))
    assert first.failed and first.unfinished == Unfinished("cancelled", BY_RESUMING)
    summary = json.loads((stopped / "lineage.json").read_text())["receipt"]
    assert summary["cancelled"] == {"reason": REASON, "not_played": 2, "during": "playing"}
    assert not (stopped / "report.json").exists()

    left = ScriptedClients(desk.Customer(desk.CONVERSATIONS[2:]), desk.judge())
    resumed = play(_request(package, stopped, left, settings={"resume": True}))
    assert not resumed.failed
    whole = runs / "whole"
    assert not play(_request(package, whole,
                             ScriptedClients(desk.Customer(), desk.judge()))).failed
    assert "cancelled" not in _report(stopped)["run_summary"]
    assert (_without_prompts(_apart_from_each_run(_report(stopped)))
            == _without_prompts(_apart_from_each_run(_report(whole))))


def test_a_run_stopped_in_the_middle_of_a_conversation_resumes_to_the_same_conversations_and_charges(
        tmp_path, monkeypatch):
    monkeypatch.setenv("EVENWHEN_MODEL_RATES", RATES)
    package = desk.package(tmp_path)
    runs = desk.runs_of(tmp_path)
    stopped = runs / "stopped"
    customer = desk.Customer()
    # The customer has sent the third conversation's first message and the desk has answered it
    # when the caller stops the run.
    cancel = customer.stop_once_drawn(desk.drawn(desk.CONVERSATIONS[:2]) + 1, REASON)
    assert play(_request(package, stopped, ScriptedClients(customer, desk.judge()),
                         deadline=Deadline(time.monotonic(), 1800.0, cancel=cancel))).failed
    summary = json.loads((stopped / "lineage.json").read_text())["receipt"]
    assert summary["cancelled"] == {"reason": REASON, "not_played": 2, "during": "playing"}

    left = ScriptedClients(desk.Customer(desk.CONVERSATIONS[2:]), desk.judge())
    assert not play(_request(package, stopped, left, settings={"resume": True})).failed
    whole = runs / "whole"
    assert not play(_request(package, whole,
                             ScriptedClients(desk.Customer(), desk.judge()))).failed
    resumed, uninterrupted = (_without_prompts(_apart_from_each_run(_report(run)))
                              for run in (stopped, whole))
    # The conversation stopped in the middle is played again from its start: the report holds
    # the same conversations and charges the customer the same. What the stopped attempt cost to
    # play, one reply of the simulated user's and one turn of the desk's, stays in the run's cost.
    cost, whole_cost = resumed.pop("cost"), uninterrupted.pop("cost")
    assert resumed == uninterrupted
    assert cost["simulated_user"]["calls"] == whole_cost["simulated_user"]["calls"] + 1
    assert cost["agent"]["turns"] == whole_cost["agent"]["turns"] + 1
    assert cost["calls"] == whole_cost["calls"] + 1
