from __future__ import annotations

import json

import pytest

from evenwhen.core import contracts, logged_calls, model_rates
from evenwhen.core.model_rates import BUILTIN_MODEL_RATES, HIGHEST_ROUTE_RATES, price_call
from evenwhen.core.route_dialects import dialect_at
from evenwhen.estimates import playing, render, token_priors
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
    assert result["counterpart"]["stage"] == contracts.COUNTERPART_STAGE
    assert result["counterpart"]["usd"] > 0
    assert result["usd"] == pytest.approx(result["counterpart"]["usd"])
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
    assert hundred["counterpart"]["usd"] == pytest.approx(
        ten["counterpart"]["usd"] * 10, abs=10 * 5e-5)


def test_the_episode_estimate_projects_each_episode_once_and_every_attempt_at_the_cap():
    """An episode is played again only after an attempt fails on
    Evenwhen's part, so the projection prices it once; the figure at the
    token cap prices every attempt the run may start, at the dearest route,
    each reply at its token cap."""
    once = _estimate(10)
    reserved = _estimate(10, attempts=2)

    assert reserved["conversations"] == 10
    assert reserved["attempts_per_episode"] == 2
    assert reserved["attempted_episodes_upper_bound"] == 20
    assert reserved["counterpart"]["calls"] == once["counterpart"]["calls"]
    assert reserved["usd"] == once["usd"]
    assert reserved["agent_informational"]["turns"] == once["agent_informational"]["turns"]
    assert reserved["usd_at_the_token_cap"] == pytest.approx(
        2 * once["usd_at_the_token_cap"], abs=2e-6)
    tokens = once["counterpart"]["avg_tokens_per_call"]
    at_the_dearest = once["counterpart"]["calls"] * price_call(
        HIGHEST_ROUTE_RATES[DEEPSEEK], tokens["cache_miss"], tokens["cache_hit"], 700,
        tokens["cache_write"])
    assert once["usd_at_the_token_cap"] == pytest.approx(at_the_dearest, rel=1e-3)
    assert once["usd_at_the_token_cap"] > once["usd"]
    assert reserved["basis"].startswith("10 conversations, each priced once")
    assert "usd_at_the_token_cap prices all 20 attempted conversations" in reserved["basis"]
    rendered = render.render_estimate(reserved)
    assert "20  attempted_conversations_upper_bound" in rendered
    assert "basis:" not in rendered


def test_a_counterpart_that_reasons_is_priced_at_the_cap_with_its_reasoning_allowance():
    """A reply of a counterpart that reasons stops at its reply budget and
    the effort's reasoning allowance, and the figure at the token cap prices
    every reply there; the projection stays the measured replies', and its
    basis says the survey's calls reasoned at none."""
    from evenwhen.core.reasoning_effort import REASONING_ALLOWANCE_TOKENS

    plain = _estimate(10)
    cap = 700 + REASONING_ALLOWANCE_TOKENS["low"]
    reasoned = _estimate(10, reasoning_effort="low")
    tokens = reasoned["counterpart"]["avg_tokens_per_call"]
    assert reasoned["usd_at_the_token_cap"] == pytest.approx(
        reasoned["counterpart"]["calls"] * price_call(
            HIGHEST_ROUTE_RATES[DEEPSEEK], tokens["cache_miss"], tokens["cache_hit"], cap,
            tokens["cache_write"]), rel=1e-3)
    assert reasoned["usd_at_the_token_cap"] - plain["usd_at_the_token_cap"] == pytest.approx(
        reasoned["counterpart"]["calls"] * REASONING_ALLOWANCE_TOKENS["low"] / 1e6
        * HIGHEST_ROUTE_RATES[DEEPSEEK][2], rel=1e-3)
    assert reasoned["usd"] == plain["usd"]
    assert "reasoning at low is priced only as far as measured calls' replies include it" in (
        reasoned["counterpart"]["token_prior_basis"])
    assert "reasoning" not in plain["counterpart"]["token_prior_basis"]


def test_the_rendered_estimate_prints_each_count_as_the_estimate_holds_it():
    """A projected count carries its fraction: the text table prints the
    figure the estimate holds, never a whole number the estimate does not
    contain."""
    estimate = _estimate(4)
    calls = estimate["counterpart"]["calls"]
    assert calls != int(calls), "the sample needs a fractional projection to say anything"
    rendered = render.render_estimate(estimate)
    assert f"{calls:g}  simulated_user.calls" in rendered


def test_the_rendered_estimate_says_what_each_figure_stands_on_is_the_json_on_stdout():
    """The printed view gives the figures, never the prose they stand on: its
    last line says where that is."""
    estimate = _estimate(3)
    rendered = render.render_estimate(estimate)
    assert rendered.splitlines()[-1] == (
        "  Each stage's basis and spread_basis, which explain each figure, are in the full "
        "estimate: the JSON on stdout.")
    assert estimate["basis"] not in rendered
    assert "--json" not in rendered


def test_a_turn_limit_caps_the_replies_a_conversation_and_never_scales_them_down():
    """A lower limit caps a conversation at the replies it allows; one that ends sooner isn't
    shortened, so the surveyed figure stands wherever the limit allows it."""
    surveyed = token_priors.HISTORICAL_AVG_CALLS_PER_EPISODE[contracts.COUNTERPART_STAGE]
    flat = _estimate(100)
    roomy = _estimate(100, max_turns=16)
    tight = _estimate(100, max_turns=4)
    assert roomy["counterpart"]["usd"] == pytest.approx(flat["counterpart"]["usd"], rel=1e-6)
    assert tight["counterpart"]["calls"] == pytest.approx(100 * min(surveyed, 2), abs=0.1)
    assert "at most the 2 replies --max-turns=4 allows" in tight["counterpart"]["note"]
    assert tight["agent_informational"]["turns"] == pytest.approx(
        flat["agent_informational"]["turns"] * min(surveyed, 2) / surveyed, abs=0.1)


def test_replies_measured_for_the_package_take_the_place_of_the_survey():
    measured = _estimate(10, max_turns=16, replies=(4.4, "from this package's runs"))
    assert measured["counterpart"]["calls"] == pytest.approx(44, abs=0.1)
    assert "from this package's runs" in measured["counterpart"]["note"]


def test_the_default_model_is_priced_builtin():
    # Priced before any call, at the route a call is sent to, and at the
    # dearest route for the figure at the token cap. Pinned here so a rate
    # edit gets caught rather than silently drifting.
    assert BUILTIN_MODEL_RATES[DEEPSEEK] == (0.03, 0.01, 0.50)
    assert HIGHEST_ROUTE_RATES[DEEPSEEK] == (0.375, 0.375, 1.50)
    assert model_rates.rate_for_model(DEEPSEEK) == ("builtin", BUILTIN_MODEL_RATES[DEEPSEEK])


def test_terras_dearest_route_prices_its_figure_at_the_token_cap():
    """Terra is priced at its route's rate and capped at its dearest route's, with no cache
    discount assumed there."""
    terra = "openai/gpt-6.1-terra"
    assert HIGHEST_ROUTE_RATES[terra] == (2.00, 2.00, 10.00, 2.50)
    assert model_rates.highest_rate(terra, BUILTIN_MODEL_RATES[terra]) == HIGHEST_ROUTE_RATES[terra]


def test_the_highest_rate_is_never_below_the_rate_a_model_is_priced_at():
    """The dearest route's rate stands over the rate the projection uses,
    component by component; a rate above it, as an operator may declare,
    raises it, and a model no route table lists is its own highest."""
    assert model_rates.highest_rate(DEEPSEEK, BUILTIN_MODEL_RATES[DEEPSEEK]) == (
        0.375, 0.375, 1.50, 0.375)
    assert model_rates.highest_rate(DEEPSEEK, (0.1, 0.5, 9.0)) == (0.375, 0.5, 9.0, 0.375)
    assert model_rates.highest_rate("acme/judge", (0.5, 0.05, 1.5)) == (0.5, 0.05, 1.5)
    for model, rate in BUILTIN_MODEL_RATES.items():
        highest = model_rates.highest_rate(model, rate)
        assert all(top >= one for top, one in zip(highest, rate, strict=False))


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


def test_a_spoken_estimate_says_what_call_length_and_attempts_the_reserve_assumes():
    """On a spoken run the line after the money figures says how long each call is taken to
    last in each figure and what share of conversations played again the reserve allows for,
    so a reader planning a budget knows what it covers."""
    estimate = {"cost_usd": {"usd_projected": 0.89, "usd_reserved": 1.75,
                             "usd_at_the_token_cap": 50.0},
                "playing": {"attempts_per_episode": 2, "seconds_a_call": 92.0,
                            "seconds_a_call_reserved": 140.0, "played_again_share": 0.1,
                            "calls_measured": 19, "max_call_seconds": 150.0},
                "transcribing": {"usd": 0.07}}
    lines = render.render_estimate(estimate).splitlines()
    assert lines[0] == ("model cost: likely $0.8900, and a budget must cover $1.7500: Evenwhen's "
                        "model calls on your provider keys, which --budget limits. The agent's own "
                        "model calls aren't included")
    assert lines[1] == (
        "  The likely figure takes each call to last 92 seconds, from this package's 19 recorded "
        "calls; what a budget must cover takes 140 seconds, allows for 10% of the conversations "
        "being played again, as one that fails before the agent replies is, and for the "
        "judging's measured spread.")
    assert "seconds_a_call" not in render.render_estimate(estimate)
    del estimate["transcribing"]
    assert "The likely figure takes" not in render.render_estimate(estimate)
