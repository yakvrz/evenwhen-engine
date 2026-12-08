"""The agent's own model calls, as its spans record them on its turns: told
per episode and per run beside Evenwhen's figures, priced where the rate
table prices the model, and never in Evenwhen's ledger."""
from __future__ import annotations

import pytest

from evenwhen.core import model_rates
from evenwhen.core.model_rates import agent_spend

PRICED = "deepseek/deepseek-v4.1-flash"


def _turns(*model_calls: list) -> list[dict]:
    """A customer's message, then the agent's turns, each with the model
    calls its spans recorded."""
    return [{"sender": "simulated_user", "text": "Hi."},
            *({"sender": "agent", "text": "Done.", "model_calls": calls}
              for calls in model_calls)]


def test_the_agents_model_calls_are_counted_and_priced_at_their_models_rate():
    first = {"model": PRICED, "input_tokens": 4200, "output_tokens": 180,
             "cache_hit_tokens": 3800}
    second = {"model": PRICED, "input_tokens": 4600, "output_tokens": 95}
    spent = agent_spend(_turns([first, second], []))
    rate = model_rates.rate_for_model(PRICED)[1]
    assert spent == {
        "model_calls": 2, "models": [PRICED], "input_tokens": 8800, "output_tokens": 275,
        "cache_hit_tokens": 3800,
        "usd": round(model_rates.table_usd(first, rate) + model_rates.table_usd(second, rate),
                     6),
        "why": None}
    assert spent["usd"] == pytest.approx((400 * 0.03 + 3800 * 0.01 + 4600 * 0.03
                                          + 275 * 0.50) / 1e6, abs=1e-6)


@pytest.mark.parametrize("call, why", [
    ({"model": "desk-model-x", "input_tokens": 10, "output_tokens": 5},
     "no rate for desk-model-x"),
    ({"model": PRICED, "input_tokens": 10}, "1 model call without token counts"),
    ({"model": None, "input_tokens": 10, "output_tokens": 5}, "1 model call without a model name"),
])
def test_a_call_that_cannot_be_priced_leaves_the_agents_cost_unpriced(call, why):
    spent = agent_spend(_turns([call]))
    assert (spent["model_calls"], spent["usd"], spent["why"]) == (1, None, why)


def test_where_no_span_recorded_a_model_call_nothing_is_said_but_that():
    assert agent_spend(_turns([], [])) == {"model_calls": 0}
    assert agent_spend([{"sender": "agent", "text": "Done."}]) == {"model_calls": 0}


def test_a_model_named_with_openrouters_prefix_is_priced_at_openrouters_rate_for_it():
    """A client library such as LiteLLM names a model it calls through OpenRouter
    ``openrouter/<maker>/<model>``; it is the model OpenRouter names ``<maker>/<model>``."""
    call = {"model": f"openrouter/{PRICED}", "input_tokens": 4600, "output_tokens": 95}
    spent = agent_spend(_turns([call]))
    assert spent["usd"] == round(model_rates.table_usd(call, model_rates.rate_for_model(PRICED)[1]),
                                 6)
    assert spent["models"] == [f"openrouter/{PRICED}"] and spent["why"] is None
    assert model_rates.rate_key("openrouter/desk-model-x", model_rates.resolve_model_rates()) == (
        "openrouter/desk-model-x")
