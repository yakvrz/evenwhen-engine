"""What crosses the simulated user's interface reads back from its JSON text as it was written,
and a brief shows the same whether it is read from the scenario, from JSON text or from a stored
row."""
from __future__ import annotations

import json

import pytest

from evenwhen.authoring.scenario import Brief
from evenwhen.core.data import read_jsonl, write_jsonl
from evenwhen.core.provider_errors import (
    InsufficientBalanceError,
    ProviderRefusedError,
    RunLimitReached,
)
from evenwhen.episodes.shown_brief import render_brief
from evenwhen.episodes.simulated_user import Asked, Message, NoMessage, as_written
from evenwhen.episodes.simulated_user_json import as_json, asked_from_json, message_from_json

#: A brief whose things, and the fields of each, are not in sorted order as written.
BRIEF = Brief("You want your order cancelled.", {
    "your order": {"status": "shipped", "order_id": "W4400", "items": [{"sku": "B2", "qty": 1}]},
    "the store's hours": "9 to 5"})


def _asked(brief=BRIEF) -> Asked:
    return Asked(conversation="c-1__attempt_2", turn=3, brief=as_written(brief), manner="terse",
                 names=["the desk", "the customer"],
                 messages=[{"sender": "simulated_user", "text": "Hi."},
                           {"sender": "agent", "text": "Héllo — how can I help?"}],
                 may_stop=True)


def test_what_the_simulated_user_is_asked_reads_back_as_it_was_sent():
    asked = _asked()
    again = asked_from_json(as_json(asked))
    assert again == asked
    assert render_brief(again.brief) == render_brief(asked.brief)


def test_a_brief_shows_the_same_from_the_scenario_from_json_and_from_a_stored_row(tmp_path):
    shown = render_brief(as_written(BRIEF))
    sorted_hop = json.loads(json.dumps(as_written(BRIEF), sort_keys=True))
    write_jsonl(tmp_path / "rows.jsonl", [{"brief": as_written(BRIEF)}])
    stored = next(iter(read_jsonl(tmp_path / "rows.jsonl")))["brief"]
    assert render_brief(sorted_hop) == render_brief(stored) == shown
    assert shown.index('"the store\'s hours"') < shown.index('"your order"')
    assert shown.index("order_id") < shown.index("status")


@pytest.mark.parametrize("message", [Message(text="It is W4400.", done=False),
                                     Message(text=None, done=True)])
def test_a_message_reads_back_as_it_was_sent(message):
    assert message_from_json(as_json(message)) == message


def test_no_message_reads_back_with_why():
    with pytest.raises(NoMessage, match="no usable turn in 3 attempts"):
        message_from_json(as_json(NoMessage("the model gave no usable turn in 3 attempts")))


@pytest.mark.parametrize(("kind", "read"), [
    (ProviderRefusedError, ProviderRefusedError), (InsufficientBalanceError, RunLimitReached),
    (RunLimitReached, RunLimitReached)])
def test_a_refusal_reads_back_as_the_same_refusal_a_balance_as_the_services_run_limit(kind, read):
    refused = kind("the run stopped", ": check the key", cli_statement="the run stopped here")
    with pytest.raises(ProviderRefusedError) as raised:
        message_from_json(as_json(refused))
    assert type(raised.value) is read
    assert (raised.value.statement, raised.value.advice, raised.value.cli_statement) == (
        "the run stopped", ": check the key", "the run stopped here")


@pytest.mark.parametrize("text", [
    "{}", '{"message": {"text": "Hi."}}', '{"message": {"text": "Hi.", "done": false}, '
    '"no_message": "why"}', '{"refused": "no"}', "[]"])
def test_an_answer_that_is_none_of_the_three_is_refused(text):
    with pytest.raises(ValueError):
        message_from_json(text)


def test_a_request_missing_a_field_is_refused():
    held = json.loads(as_json(_asked()))
    del held["may_stop"]
    with pytest.raises(ValueError, match="may_stop"):
        asked_from_json(json.dumps(held))
