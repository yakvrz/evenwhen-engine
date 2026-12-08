from __future__ import annotations

import json

import pytest

from evenwhen.core import contracts, logged_calls, model_rates
from evenwhen.core.model_rates import BUILTIN_MODEL_RATES, price_call
from evenwhen.core.route_dialects import dialect_at
from evenwhen.estimates import playing, token_priors
from evenwhen.evaluation.estimate_interface import PricedModel

DEEPSEEK = "deepseek/deepseek-v4.1-flash"


def test_price_stage_calls_multiplies_historical_tokens_by_the_builtin_rate():
    # A curated model (`DEEPSEEK`) prices at its BUILTIN_MODEL_RATES entry — the exact
    # rate cost_report.py's post-hoc rollup would give the same model, so the two numbers can
    # never drift apart.
    result = playing.price_stage_calls(contracts.JUDGE_STAGE, 100, DEEPSEEK)
    assert result["priced_from"] == "builtin"
    avg_miss, avg_hit, avg_out = token_priors.HISTORICAL_AVG_TOKENS_PER_CALL[contracts.JUDGE_STAGE]
    expected = 100 * price_call(BUILTIN_MODEL_RATES[DEEPSEEK], avg_miss, avg_hit, avg_out)
    assert result["usd"] == pytest.approx(round(expected, 4))


def test_a_gemini_call_is_priced_at_what_its_calls_are_charged():
    """A recorded call of Gemini 3.8 Flash: 870 prompt tokens and 50 of reply, charged $0.00084."""
    assert price_call(BUILTIN_MODEL_RATES["google/gemini-3.8-flash"], 870, 0, 50) == pytest.approx(
        0.00084)


def test_price_stage_calls_scales_linearly_with_call_count():
    # Compare at a scale large enough that the result's 4-decimal-place rounding does not
    # dominate the comparison (a 1-call estimate runs to 4 significant places of a very
    # small number, which is not representative of the underlying linear formula).
    #
    # The tolerance is the declared rounding, not a number tuned until it passed: the
    # smaller figure is rounded to 4dp before being multiplied by ten, so up to
    # 10 x 0.00005 of the difference is rounding and none of it is nonlinearity. A relative
    # tolerance here silently depends on the token prior's magnitude — which is measured
    # data, and changes whenever a run is added to the survey.
    hundred = playing.price_stage_calls(contracts.JUDGE_STAGE, 100, DEEPSEEK)
    thousand = playing.price_stage_calls(contracts.JUDGE_STAGE, 1000, DEEPSEEK)
    # +1e-9: the declared rounding bound is exact, but float representation of
    # a small per-call rate can land the difference right on the boundary — a
    # hair of slack for that, not a change to what's actually tolerated.
    assert thousand["usd"] == pytest.approx(hundred["usd"] * 10, abs=10 * 5e-5 + 1e-9)


def test_price_stage_calls_raises_for_an_unpriced_model():
    # No BUILTIN_MODEL_RATES entry, no override, no library resolution for a made-up
    # model name -- there is no fallback rate, so pricing it must raise rather than
    # invent a number.
    with pytest.raises(model_rates.UnpricedModelError):
        playing.price_stage_calls(
            contracts.JUDGE_STAGE, 10, "some-totally-unpriced-model-xyz"
        )


def test_price_stage_calls_honors_an_explicit_override():
    result = playing.price_stage_calls(
        contracts.JUDGE_STAGE, 10, DEEPSEEK,
        model_rates={DEEPSEEK: (1.0, 1.0, 1.0)},
    )
    assert result["priced_from"] == "override"
    avg_miss, avg_hit, avg_out = token_priors.HISTORICAL_AVG_TOKENS_PER_CALL[contracts.JUDGE_STAGE]
    expected = 10 * price_call((1.0, 1.0, 1.0), avg_miss, avg_hit, avg_out)
    assert result["usd"] == pytest.approx(round(expected, 4))


def test_price_stage_calls_rejects_a_stage_with_no_historical_basis():
    with pytest.raises(ValueError, match="no historical token basis"):
        playing.price_stage_calls("some_other_stage", 10, DEEPSEEK)


ROUTER = "https://openrouter.ai/api/v1"


def _estimate(episodes: int, *, reasoning_effort: str = "none", **kwargs):
    """An estimate for episodes between the agent and a counterpart played by
    the model ``DEEPSEEK`` names, on OpenRouter, without reasoning unless
    ``reasoning_effort`` says otherwise, and with a reply budget of 700 tokens."""
    return playing.estimate_episodes_usd(
        episodes, counterpart=PricedModel(DEEPSEEK, dialect_at(ROUTER), reasoning_effort, 700), **kwargs)


def test_the_episode_estimate_prices_the_counterpart_and_counts_the_agents_turns_unpriced():
    result = _estimate(100)
    assert result["conversations"] == 100
    assert result["simulated_user"]["stage"] == contracts.COUNTERPART_STAGE
    assert result["simulated_user"]["usd"] > 0
    assert result["usd"] == pytest.approx(result["simulated_user"]["usd"])
    # The agent is reported as a turn-count projection only -- never a dollar
    # figure: it runs on the operator's own deployment, not Evenwhen's spend.
    agent = result["agent_informational"]
    assert "usd" not in agent
    assert agent["cost_status"] == "external_unmetered"
    assert agent["turns"] > 0


def test_the_episode_estimate_scales_linearly_with_episode_count():
    ten = _estimate(10)
    hundred = _estimate(100)
    # Tolerance = the declared 4dp rounding of the smaller figure, multiplied through.
    assert hundred["simulated_user"]["usd"] == pytest.approx(
        ten["simulated_user"]["usd"] * 10, abs=10 * 5e-5)


def test_the_episode_estimate_prices_each_conversation_once_and_raises_it_by_the_spread():
    """A conversation is played again only after an attempt fails on Evenwhen's part, so the
    projection prices it once; the high figure is that raised by the measured spread."""
    estimate = _estimate(10)
    assert estimate["basis"] == "10 conversations, each priced once"
    assert estimate["usd_reserved"] >= estimate["usd"] > 0
    assert estimate["spread_basis"].startswith("the projection times ")


def test_a_counterpart_that_reasons_is_priced_at_its_measured_replies():
    """The projection of a counterpart that reasons stays the measured replies', and its basis
    says the survey's calls reasoned at none."""
    plain = _estimate(10)
    reasoned = _estimate(10, reasoning_effort="low")
    assert reasoned["usd"] == plain["usd"]
    assert "reasoning at low is priced only as far as measured calls' replies include it" in (
        reasoned["simulated_user"]["token_prior_basis"])
    assert "reasoning" not in plain["simulated_user"]["token_prior_basis"]


def test_a_turn_limit_caps_the_replies_a_conversation_and_never_scales_them_down():
    """A lower limit caps a conversation at the replies it allows; one that ends sooner isn't
    shortened, so the surveyed figure stands wherever the limit allows it."""
    surveyed = token_priors.HISTORICAL_AVG_CALLS_PER_EPISODE[contracts.COUNTERPART_STAGE]
    flat = _estimate(100)
    roomy = _estimate(100, max_turns=16)
    tight = _estimate(100, max_turns=4)
    assert roomy["simulated_user"]["usd"] == pytest.approx(flat["simulated_user"]["usd"], rel=1e-6)
    assert tight["simulated_user"]["calls"] == pytest.approx(100 * min(surveyed, 2), abs=0.1)
    assert "at most the 2 replies --max-turns=4 allows" in tight["simulated_user"]["note"]
    assert tight["agent_informational"]["turns"] == pytest.approx(
        flat["agent_informational"]["turns"] * min(surveyed, 2) / surveyed, abs=0.1)


def test_replies_measured_for_the_package_take_the_place_of_the_survey():
    measured = _estimate(10, max_turns=16, replies=(4.4, "from this package's runs"))
    assert measured["simulated_user"]["calls"] == pytest.approx(44, abs=0.1)
    assert "from this package's runs" in measured["simulated_user"]["note"]


def test_the_default_model_is_priced_builtin():
    # Priced before any call, at the route a call is sent to. Pinned here so a rate edit gets
    # caught rather than silently drifting.
    assert BUILTIN_MODEL_RATES[DEEPSEEK] == (0.03, 0.01, 0.50)
    assert model_rates.rate_for_model(DEEPSEEK) == ("builtin", BUILTIN_MODEL_RATES[DEEPSEEK])


def test_historical_averages_are_keyed_by_the_registered_stage_constants():
    # Every key must come from contracts.py (the stage-id registry), never a re-typed literal
    # -- tests/core/test_stage_id_registry.py enforces this for src, this checks the intent
    # here holds too (a typo'd key would silently make price_stage_calls unreachable for the
    # real stage id).
    assert set(token_priors.HISTORICAL_AVG_TOKENS_PER_CALL) == {
        contracts.JUDGE_STAGE,
        contracts.COUNTERPART_STAGE,
    }
    assert set(token_priors.HISTORICAL_AVG_CALLS_PER_EPISODE) == {
        contracts.COUNTERPART_STAGE,
        contracts.AGENT_STAGE,
    }


def test_rate_for_model_raises_for_an_unpriced_model():
    with pytest.raises(model_rates.UnpricedModelError):
        model_rates.rate_for_model("some-totally-unpriced-model-xyz")


def test_a_declared_rate_prices_a_model_the_tables_do_not_carry(monkeypatch):
    # The operator's own rate card, materialized by a profile's [rates] table:
    # read at call time, labelled as its own tier, beaten only by an explicit override.
    monkeypatch.delenv(model_rates.MODEL_RATES_ENV, raising=False)
    with pytest.raises(model_rates.UnpricedModelError) as refused:
        playing.price_stage_calls(contracts.JUDGE_STAGE, 10, "acme/own-model")
    said = refused.value.cli_text
    assert "[rates]" in said and model_rates.MODEL_RATES_ENV in said
    monkeypatch.setenv(model_rates.MODEL_RATES_ENV, "acme/own-model=1.0,0.1,2.0; other/x=3,3,3")
    result = playing.price_stage_calls(contracts.JUDGE_STAGE, 10, "acme/own-model")
    assert result["priced_from"] == "declared"
    avg_miss, avg_hit, avg_out = token_priors.HISTORICAL_AVG_TOKENS_PER_CALL[contracts.JUDGE_STAGE]
    assert result["usd"] == pytest.approx(round(10 * price_call((1.0, 0.1, 2.0), avg_miss, avg_hit, avg_out), 4))
    overridden = playing.price_stage_calls(
        contracts.JUDGE_STAGE, 10, "acme/own-model", model_rates={"acme/own-model": (9, 9, 9)})
    assert overridden["priced_from"] == "override"


def test_a_malformed_declared_rate_refuses_rather_than_pricing_at_nothing(monkeypatch):
    monkeypatch.setenv(model_rates.MODEL_RATES_ENV, "acme/own-model=1.0,0.1")
    with pytest.raises(ValueError, match="MODEL=in,hit,out"):
        playing.price_stage_calls(contracts.JUDGE_STAGE, 10, "acme/own-model")


def test_a_call_that_reported_nothing_and_was_charged_nothing_billed_nothing():
    """A call that reported no usage and states no charge, such as one whose
    every attempt timed out, needs no rate: it billed nothing. One that
    reported usage and needs the rate table, with no rate, is unpriced."""
    assert model_rates.call_usd({"model": "acme/unpriced", "status": "error"}, None) == 0.0
    assert model_rates.call_usd({"model": "acme/unpriced", "input_tokens": 10,
                                 "output_tokens": 1}, None) is None
    assert model_rates.call_usd({"model": "acme/unpriced", "status": "error",
                                 "network_timeout_attempts": 3}, None) == 0.0
    assert model_rates.call_usd({"model": "acme/unpriced", "charge_usd": 0.5, "input_tokens": 10,
                                 "output_tokens": 1, "network_timeout_attempts": 1},
                                None) is None
    assert model_rates.call_usd({"model": "acme/unpriced", "charge_usd": 0.5}, None) == 0.5


def test_a_logged_row_is_one_line_whatever_separators_its_text_holds(tmp_path):
    rows = [{"page": "line one line two \u0085end"}, {"page": "plain"}]
    log = tmp_path / "log.jsonl"
    log.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
                   encoding="utf-8")
    assert list(logged_calls.logged_rows(log)) == rows
