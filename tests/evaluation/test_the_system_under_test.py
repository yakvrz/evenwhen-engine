"""The system under test, as the agent's spans report it: the models its
model calls name and the services they came from, at the head of the
report; and, where no call names a model, why which models it used is not
known, never a silent count of zero, an agent that exported no spans as the
protocol allows noted with what the run played."""
from __future__ import annotations

import pytest

from evenwhen.core.pricing import charges
from evenwhen.episodes.reported_system import system_under_test
from evenwhen.episodes.run_messages import system_said
from evenwhen.evaluation.results_head import agent_said

DESK = {"name": "order-desk", "version": "2.4.1"}


def _agent(*, spans=0, services=(), model_calls=(), calls=(), instructions=""):
    return {"sender": "agent", "spans": spans, "services": list(services),
            "model_calls": list(model_calls), "calls": list(calls),
            "instructions": instructions}


def _episode(*turns):
    return {"turns": [{"sender": "counterpart"}, *turns]}


def test_the_models_are_those_the_agents_calls_name_with_the_services_they_came_from():
    rows = [_episode(_agent(spans=3, services=[DESK], model_calls=[
                {"model": "desk-model-mini"}, {"model": "desk-model"}])),
            _episode(_agent(spans=2, services=[DESK, {"name": "router", "version": None}],
                            model_calls=[{"model": "desk-model"}, {"model": None}]))]
    assert system_under_test(rows) == {
        "models": ["desk-model", "desk-model-mini"],
        "services": [DESK, {"name": "router", "version": None}],
        "spans": 5, "model_calls": 4, "why": None}
    assert system_said(system_under_test(rows)) == (
        "the system under test, as the agent's spans report it: the models desk-model and "
        "desk-model-mini, from the service order-desk at version 2.4.1 and the service "
        "router")


@pytest.mark.parametrize("rows, why", [
    ([{"turns": [{"sender": "counterpart"}]}], "no turn of the agent's was played"),
    ([_episode(_agent()), _episode(_agent())], "no span from the agent's turns reached the run"),
    ([_episode(_agent()), _episode(_agent(calls=[{"name": "look_up_order", "via": "channel"}]))],
     "the agent exported no spans, and `--agent-version` records what you say it runs"),
    ([_episode(_agent(instructions="You are the order desk."))],
     "the agent exported no spans, and `--agent-version` records what you say it runs"),
    ([_episode(_agent(spans=4))],
     "the agent's turns sent 4 spans, and none records a model call"),
    ([_episode(_agent(spans=2, model_calls=[{"model": None}, {"input_tokens": 3}]))],
     "its spans report 2 model calls, and none has a model name"),
])
def test_where_no_call_names_a_model_it_says_why_the_models_are_not_known(rows, why):
    system = system_under_test(rows)
    assert (system["models"], system["why"]) == ([], why)
    assert system_said(system) == f"which models the agent used isn't known: {why}"


def test_episodes_that_do_not_record_their_spans_are_read_by_their_model_calls():
    """An episode whose turns do not record how many spans arrived is read by
    the model calls it records, and where it records none, says so rather
    than that no span arrived."""
    named = [{"sender": "agent", "model_calls": [{"model": "desk-model"}]}]
    assert system_under_test([{"turns": named}])["models"] == ["desk-model"]
    system = system_under_test([{"turns": [{"sender": "agent", "model_calls": []}]}])
    assert system["spans"] is None
    assert system["why"] == ("the conversations don't record how many of the agent's spans "
                             "arrived, and none records a model call")


def test_a_service_its_spans_do_not_name_is_said_by_its_version():
    system = system_under_test([_episode(_agent(
        spans=1, services=[{"name": None, "version": "9"}]))])
    assert system_said(system) == (
        "which models the agent used isn't known: the agent's turns sent 1 span, and none records "
        "a model call; its spans came from an unnamed service, at version 9")


def _report(system):
    return {"package_name": "order_desk", "system_under_test": system,
            "result": "pass", "not_decided": [], "approval": None,
            "run_summary": {"requested": 1, "planned": 1, "played": 1},
            "truncated": {"interrupted": 0, "invalid": 0}, "charges": charges(()),
            "cost": {"usd": 0.0, "calls": 0, "input_tokens": 0, "output_tokens": 0,
                     "models": []},
            "conversations": [], "requirements": [], "scenarios": []}


def test_the_report_opens_with_the_system_under_test():
    """The models, or why they are not known, stand in the run details; an agent that reported
    itself and exported no spans, as the protocol allows, says nothing against itself there."""
    known = system_under_test([_episode(_agent(spans=1, services=[DESK],
                                               model_calls=[{"model": "desk-model"}]))])
    assert agent_said(_report(known)) == "order-desk 2.4.1, on desk-model"
    unknown = system_under_test([_episode(_agent())])
    assert agent_said(_report(unknown)) == (
        "order_desk. Which models it used isn't known: no span from the agent's turns reached the "
        "run.")
    reported = system_under_test([_episode(_agent(instructions="You are the order desk."))])
    assert agent_said(_report(reported)) == "order_desk"
