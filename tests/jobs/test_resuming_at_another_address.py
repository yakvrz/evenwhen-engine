"""A run resumed through the library with its models at another address: held to the model, the
effort it reasons at and the dialect its route speaks, and not to the address where its caller
says the routes moved; the command line's resume is still held to the address."""
from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

import order_desk_scripted as desk
from evenwhen.core.contracts import COUNTERPART_STAGE
from evenwhen.core.refusal import Refusal
from evenwhen.core.route_dialects import OPENROUTER
from evenwhen.episodes.deadline import Deadline
from evenwhen.jobs.direct_clients import DirectClients
from evenwhen.jobs.play import play
from test_a_registered_agent import RATES
from test_library_jobs import ScriptedClients, _apart_from_each_run
from test_the_price_limit import _report, _request, _without_prompts

#: Where the run's simulated user's model is reached after its relay moved.
MOVED = "https://relay.example.test/api/v1"


class Customer(desk.Customer):
    """The scripted customer, recording the route it is reached at as a provider there records
    it."""

    def __init__(self, conversations=desk.CONVERSATIONS) -> None:
        super().__init__(conversations)
        self.recorded: dict = {}

    def to_run_parameters(self) -> dict:
        return self.recorded


class Routed(ScriptedClients):
    """The scripted clients, the customer recording the route each job names it at."""

    def text(self, stage, model):
        if stage == COUNTERPART_STAGE:
            self.customer.recorded = DirectClients().text(stage, model).to_run_parameters()
        return super().text(stage, model)


def _stopped(package: Path, run: Path) -> None:
    """The run played until two conversations finished, and stopped there."""
    customer = Customer()
    stopped = play(_request(package, run, Routed(customer, desk.judge()), deadline=Deadline(
        time.monotonic(), 1800.0,
        cancel=customer.stop_once_drawn(desk.drawn(desk.CONVERSATIONS[:2]), "moved"))))
    assert stopped.failed and not (run / "report.json").exists()


def _left() -> Routed:
    return Routed(Customer(desk.CONVERSATIONS[2:]), desk.judge())


def test_a_run_resumed_with_its_routes_moved_finishes_as_if_never_stopped(tmp_path, monkeypatch):
    monkeypatch.setenv("EVENWHEN_MODEL_RATES", RATES)
    package = desk.package(tmp_path)
    runs = desk.runs_of(tmp_path)
    _stopped(package, runs / "moved")
    recorded = json.loads((runs / "moved" / "lineage.json").read_text())["config"]["counterpart"]
    assert recorded["provider"]["base_url"] != MOVED and "reasoning" in recorded["provider"]

    moved = {"resume": True, "counterpart_api_base_url": MOVED}
    # The command line's resume is held to the address the run recorded.
    with pytest.raises(Refusal, match=rf"through {recorded['provider']['base_url']}, and this "
                                      rf"command calls it through {MOVED}"):
        play(_request(package, runs / "moved", _left(), settings=moved))
    # Another address that speaks another dialect asks the model otherwise.
    with pytest.raises(Refusal, match="through a route that speaks openrouter, and this command "
                                      "calls it through one that speaks openai-compatible"):
        play(_request(package, runs / "moved", _left(), settings={**moved, "moved_routes": True}))
    # Another model is refused, as it always was.
    with pytest.raises(Refusal) as refused:
        play(_request(package, runs / "moved", _left(), settings={
            **moved, "moved_routes": True, "counterpart_route_dialect": OPENROUTER,
            "counterpart_model": "another-customer",
            "chosen": frozenset({"counterpart_model"})}))
    assert ("--simulated-user-model another-customer isn't what it was played with"
            in refused.value.cli_text)

    left = _left()
    resumed = play(_request(package, runs / "moved", left, settings={
        **moved, "moved_routes": True, "counterpart_route_dialect": OPENROUTER}))
    assert not resumed.failed
    assert left.customer.recorded["base_url"] == MOVED
    assert not play(_request(package, runs / "whole", Routed(Customer(), desk.judge()))).failed
    assert (_without_prompts(_apart_from_each_run(_report(runs / "moved")))
            == _without_prompts(_apart_from_each_run(_report(runs / "whole"))))
