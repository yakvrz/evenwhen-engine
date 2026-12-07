"""What stops a judging pass crosses as JSON text as itself (``evaluation/judging_json.py``): the
deadline, the spend, the price limit, the caller's cancelling and each refusal, its words kept."""
from __future__ import annotations

import pytest

from evenwhen.core.price_limit import PriceLimitReached
from evenwhen.core.provider_errors import InsufficientBalanceError, ProviderRefusedError
from evenwhen.core.refusal import Refusal, RefusedValue
from evenwhen.episodes.deadline import Cancelled
from evenwhen.evaluation.judging_json import given_from_json, raised_as_json
from evenwhen.evaluation.judging_stopped import DeadlinePassed, JudgingStopped, SpendReached


@pytest.mark.parametrize("stop", [DeadlinePassed(), SpendReached(), PriceLimitReached(0.25),
                                  Cancelled("the customer's subscription ended")])
def test_a_stop_crosses_as_itself(stop):
    with pytest.raises(type(stop)) as crossed:
        given_from_json(raised_as_json(stop))
    assert crossed.value.args == stop.args


@pytest.mark.parametrize("refused", [
    InsufficientBalanceError("the balance ran out", ". Add credits", cli_statement="ran out"),
    ProviderRefusedError("the key was refused"), JudgingStopped("judging stopped"),
    RefusedValue("not a rule"), Refusal("refused", ". Do this")])
def test_a_refusal_crosses_as_its_kind_with_its_words(refused):
    with pytest.raises(type(refused)) as crossed:
        given_from_json(raised_as_json(refused))
    assert type(crossed.value) is type(refused)
    assert (crossed.value.statement, crossed.value.advice, crossed.value.cli_statement) == (
        refused.statement, refused.advice, refused.cli_statement)


def test_a_price_limit_crosses_with_what_the_next_charge_needs_and_the_limit_leaves():
    with pytest.raises(PriceLimitReached) as crossed:
        given_from_json(raised_as_json(PriceLimitReached(2.5, needs_usd=0.38, left_usd=0.12)))
    assert (crossed.value.limit_usd, crossed.value.needs_usd, crossed.value.left_usd) == (
        2.5, 0.38, 0.12)
    assert crossed.value.least_limit_usd() == 2.76


def test_what_is_no_stop_does_not_cross():
    with pytest.raises(TypeError):
        raised_as_json(RuntimeError("a bug"))
