"""The judge's reasoning effort: what each route is sent, the routes that
cannot take one, how the estimate prices it and how the cost records it."""
from __future__ import annotations

import json
import os
from unittest import mock

import pytest

from conftest import refuses
from evenwhen.cli.run_dir import recorded_runs_of
from evenwhen.core import contracts, model_rates
from evenwhen.core.call_log import CallRequest, call_record
from evenwhen.core.contracts import STATUS_ACCEPTED
from evenwhen.core.judge_protocol import PROTOCOL_VERSION
from evenwhen.core.model_provider import OpenAICompatibleProvider, reasoning_effort_refusal
from evenwhen.core.provider_transport import _ChatTransport
from evenwhen.core.reasoning_effort import REASONING_ALLOWANCE_TOKENS
from evenwhen.core.route_dialects import dialect_at
from evenwhen.episodes.settings import PlayingLimits
from evenwhen.estimates import render
from evenwhen.estimates.token_priors import HISTORICAL_AVG_CALLS_PER_EPISODE, PRIOR_WEIGHT_CALLS
from evenwhen.evaluation.estimate_interface import PricedJudges, PricedModel
from evenwhen.evaluation.estimate_request import synthetic_conversations
from evenwhen.runs.cost_markdown import to_markdown
from evenwhen.runs.cost_report import analyze_cost
from four_files import ORDER_DESK
from test_estimate_prior_reaches_every_stage import (
    JUDGING,
    SMALL,
    calls,
    priors_at,
    runs_root_with,
)

ROUTER = "https://openrouter.ai/api/v1"
OPENAI = "https://api.openai.com/v1"
EFFORTS = ("low", "medium", "high")


def _reply(usage: dict | None = None) -> bytes:
    body: dict = {"choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}]}
    if usage is not None:
        body["usage"] = usage
    return json.dumps(body).encode("utf-8")


def _sent(model: str, base_url: str, effort: str, *, usage: dict | None = None):
    """The payload one call sends, and the completion it returns."""
    provider = OpenAICompatibleProvider(keys=os.environ.get, model=model, api_key_env="K", base_url=base_url, route_dialect=dialect_at(base_url),
                                        max_tokens=3200, reasoning_effort=effort)
    with mock.patch.dict(os.environ, {"K": "secret"}, clear=True), mock.patch.object(
            _ChatTransport, "post", return_value=(200, _reply(usage), {})) as post:
        completion = provider.complete_with_metadata("prompt", system="s")
    return json.loads(post.call_args.args[2]), completion


# -- what each route is sent -----------------------------------------------------


@pytest.mark.parametrize("effort", EFFORTS)
def test_openrouter_is_sent_the_effort_in_place_of_reasoning_off(effort):
    for model in ("openai/gpt-5.6-luna", "deepseek/deepseek-v4.1-flash"):
        payload, _ = _sent(model, ROUTER, effort)
        assert payload["reasoning"] == {"effort": effort}
        cap = payload.get("max_completion_tokens", payload.get("max_tokens"))
        assert cap == 3200 + REASONING_ALLOWANCE_TOKENS[effort]


@pytest.mark.parametrize("effort", EFFORTS)
def test_an_openai_endpoint_is_sent_reasoning_effort(effort):
    for model in ("gpt-5.1-mini", "o3-mini"):
        payload, _ = _sent(model, OPENAI, effort)
        assert payload["reasoning_effort"] == effort
        assert payload["max_completion_tokens"] == 3200 + REASONING_ALLOWANCE_TOKENS[effort]
        assert "reasoning" not in payload and "max_tokens" not in payload


def test_no_reasoning_is_sent_as_it_always_was():
    payload, _ = _sent("openai/gpt-5.6-luna", ROUTER, "none")
    assert payload["reasoning"] == {"enabled": False}
    assert payload["reasoning_effort"] == "none"
    assert payload["max_completion_tokens"] == 3200
    assert "temperature" in payload


@pytest.mark.parametrize("model, base_url", [
    ("gpt-5.1-mini", OPENAI), ("o3-mini", OPENAI), ("gpt-5", OPENAI),
    ("openai/gpt-5.6-luna", ROUTER), ("openai/gpt-oss-120b", ROUTER),
    ("deepseek/deepseek-v4.1-flash", ROUTER),
])
def test_a_judge_that_reasons_is_sent_no_temperature_on_any_route(model, base_url):
    for effort in EFFORTS:
        payload, _ = _sent(model, base_url, effort)
        assert "temperature" not in payload, (model, effort)
    provider = OpenAICompatibleProvider(keys=os.environ.get, model=model, api_key_env="K", base_url=base_url, route_dialect=dialect_at(base_url),
                                        temperature=0.0, reasoning_effort="low")
    assert provider.to_run_parameters()["temperature"] is None


def test_a_temperature_beside_reasoning_is_refused_before_it_estimates(tmp_path):
    from lab_command import main

    (tmp_path / "episodes.jsonl").write_text("")
    with refuses("a judge with reasoning isn't sent a temperature"):
        main(["judge", "--package", str(tmp_path), "--run", str(tmp_path),
              "--judge-model", "openai/gpt-5.6-luna", "--judge-api-base-url", ROUTER,
              "--judge-reasoning-effort", "low", "--judge-temperature", "0.3", "--estimate",
              "--env-file", str(tmp_path / "absent.env")])


@pytest.mark.parametrize("command", ["run", "judge"])
def test_a_brief_check_that_must_reason_is_refused_effort_none_before_it_estimates(
        tmp_path, monkeypatch, command):
    """OpenRouter refuses a brief check of Gemini 3.8 Flash reasoning off, so
    ``--brief-check-reasoning-effort none`` is refused in the words
    :func:`reasoning_effort_refusal` gives it, and a temperature beside an
    effort is refused offering only to drop it."""
    import re

    from lab_command import main

    named = "google/gemini-3.8-flash"
    monkeypatch.delenv("EVENWHEN_BRIEF_CHECK_MODEL", raising=False)
    (tmp_path / "episodes.jsonl").write_text("")
    from four_files import variant

    package = variant(tmp_path)
    argv = {"run": ["run", "--package", str(package), "--out-dir", str(tmp_path / "run")],
            "judge": ["judge", "--package", str(package), "--run", str(tmp_path)]}[command]
    tail = ["--brief-check-model", named, "--estimate",
            "--env-file", str(tmp_path / "absent.env")]
    refusal = reasoning_effort_refusal(named, ROUTER, dialect_at(ROUTER), "none")
    assert refusal is not None
    with refuses(re.escape(f"--brief-check-reasoning-effort: {refusal}")):
        main([*argv, "--brief-check-reasoning-effort", "none", *tail])
    with refuses(
            "--brief-check-temperature 0.3 with --brief-check-reasoning-effort low: a brief "
            "check with reasoning isn't sent a temperature") as refused:
        main([*argv, "--brief-check-temperature", "0.3", *tail])
    assert str(refused.value).endswith("Drop the temperature")


def test_a_call_cut_off_at_its_cap_before_a_reply_raises_with_its_usage():
    from evenwhen.core.provider_errors import TruncatedReplyError

    body = json.dumps({"choices": [{"message": {"content": ""}, "finish_reason": "length"}],
                       "usage": {"prompt_tokens": 900, "completion_tokens": 11_200,
                                 "total_tokens": 12_100, "completion_tokens_details": {
                                     "reasoning_tokens": 11_200}}}).encode()
    provider = OpenAICompatibleProvider(keys=os.environ.get, model="openai/gpt-5.6-luna", api_key_env="K",
                                        base_url=ROUTER, route_dialect=dialect_at(ROUTER), max_tokens=3200,
                                        reasoning_effort="low")
    with mock.patch.dict(os.environ, {"K": "secret"}, clear=True), mock.patch.object(
            _ChatTransport, "post", return_value=(200, body, {})), pytest.raises(
                TruncatedReplyError, match="token limit of 11200") as raised:
        provider.complete_with_metadata("prompt", system="s")
    cut_off = raised.value.completion
    assert (cut_off.output_tokens, cut_off.reasoning_tokens, cut_off.input_tokens) == (
        11_200, 11_200, 900)


def test_every_allowance_leaves_the_reply_its_budget_where_openrouter_takes_a_share():
    """OpenRouter spends up to four fifths of the cap on reasoning at high, half
    at medium and a fifth at low for families it budgets by share."""
    for effort, share in (("low", 0.2), ("medium", 0.5), ("high", 0.8)):
        cap = 3200 + REASONING_ALLOWANCE_TOKENS[effort]
        assert cap * (1 - share) >= 3200


def test_the_run_parameters_record_the_effort_the_cap_and_the_router_control():
    provider = OpenAICompatibleProvider(keys=os.environ.get, model="openai/gpt-5.6-luna", api_key_env="K",
                                        base_url=ROUTER, route_dialect=dialect_at(ROUTER), max_tokens=3200,
                                        reasoning_effort="medium")
    params = provider.to_run_parameters()
    assert params["reasoning_effort"] == "medium"
    assert params["completion_token_cap"] == 3200 + REASONING_ALLOWANCE_TOKENS["medium"]
    assert params["reasoning"] == {"effort": "medium"}


# -- the routes that cannot take one ---------------------------------------------


@pytest.mark.parametrize("model, base_url", [
    ("gpt-4o-mini", OPENAI),
    ("deepseek-chat", "https://api.deepseek.com/v1"),
    ("openai/gpt-4.1", ROUTER),
])
def test_a_route_that_cannot_reason_is_refused_before_the_call(model, base_url):
    assert "can't reason at 'low'" in reasoning_effort_refusal(model, base_url, dialect_at(base_url), "low")
    assert reasoning_effort_refusal(model, base_url, dialect_at(base_url), "none") is None
    provider = OpenAICompatibleProvider(keys=os.environ.get, model=model, api_key_env="K", base_url=base_url, route_dialect=dialect_at(base_url),
                                        reasoning_effort="low")
    with mock.patch.dict(os.environ, {"K": "secret"}, clear=True), mock.patch.object(
            _ChatTransport, "post") as post, pytest.raises(ValueError, match="can't reason at"):
        provider.complete_with_metadata("prompt", system="s")
    post.assert_not_called()


def test_openais_open_weight_reasoning_models_are_not_refused():
    assert reasoning_effort_refusal("openai/gpt-oss-120b", ROUTER, dialect_at(ROUTER), "high") is None
    assert reasoning_effort_refusal("openai/gpt-oss-20b", ROUTER, dialect_at(ROUTER), "low") is None
    assert reasoning_effort_refusal("openai/gpt-4o", ROUTER, dialect_at(ROUTER), "low") is not None


def test_a_pass_asked_to_reason_whose_calls_reported_none_says_so():
    from evenwhen.evaluation.judge_setup import reasoning_not_reported
    from evenwhen.evaluation.report_text import NO_REASONING_REPORTED

    def cost(**row):
        return {"calls": 2, "input_tokens": 10, "output_tokens": 90, "usd": 0.001,
                "why": None, "models": [{"stage": "judge", "model": "luna", "calls": 2,
                                         "output_tokens": 90, "usd": 0.001, "why": None,
                                         **row}]}

    silent = cost(reasoning_effort="high", reasoning_tokens=0)
    assert reasoning_not_reported(silent) == ["luna reasoning at high"]
    assert reasoning_not_reported(cost(reasoning_effort="high", reasoning_tokens=40)) == []
    assert reasoning_not_reported(cost(reasoning_effort="high")) == [], (
        "a provider that reports no reasoning tokens says nothing either way")
    assert reasoning_not_reported(cost(reasoning_effort="none", reasoning_tokens=0)) == []
    assert NO_REASONING_REPORTED == "its calls reported no reasoning; the model may not reason"


def test_an_effort_that_is_not_one_is_refused_at_construction():
    with pytest.raises(ValueError, match="'extreme' is not one of none, low, medium, high"):
        OpenAICompatibleProvider(keys=os.environ.get, model="m", api_key_env="K", base_url=ROUTER, route_dialect=dialect_at(ROUTER),
                                 reasoning_effort="extreme")


def test_the_judge_command_refuses_a_route_that_cannot_reason_before_it_estimates(tmp_path):
    from lab_command import main

    (tmp_path / "episodes.jsonl").write_text("")
    with refuses("--judge-reasoning-effort: 'openai/gpt-4.1'"):
        main(["judge", "--package", str(tmp_path), "--run", str(tmp_path),
              "--judge-model", "openai/gpt-4.1", "--judge-api-base-url", ROUTER,
              "--judge-reasoning-effort", "high", "--estimate",
              "--env-file", str(tmp_path / "absent.env")])


def test_run_refuses_an_effort_the_counterparts_route_cannot_take_before_it_estimates(
        tmp_path):
    """The counterpart's model is refused an effort as the judge's is, in the
    words :func:`reasoning_effort_refusal` gives it."""
    import re

    from lab_command import main

    refusal = reasoning_effort_refusal("openai/gpt-4.1", ROUTER, dialect_at(ROUTER), "low")
    assert refusal is not None
    with refuses(re.escape(f"--simulated-user-reasoning-effort: {refusal}")):
        main(["run", "--package", str(ORDER_DESK), "--out-dir", str(tmp_path / "run"),
              "--simulated-user-model", "openai/gpt-4.1", "--simulated-user-api-base-url", ROUTER,
              "--simulated-user-reasoning-effort", "low", "--no-judge", "--estimate",
              "--env-file", str(tmp_path / "absent.env")])


def test_run_refuses_a_counterpart_temperature_beside_reasoning_before_it_estimates(tmp_path):
    from lab_command import main

    with refuses(
            "--simulated-user-temperature 0.2 with --simulated-user-reasoning-effort low: a "
            "simulated user with reasoning isn't sent a temperature") as refused:
        main(["run", "--package", str(ORDER_DESK), "--out-dir", str(tmp_path / "run"),
              "--simulated-user-model", "google/gemini-3.8-flash",
              "--simulated-user-reasoning-effort", "low",
              "--simulated-user-temperature", "0.2", "--no-judge", "--estimate",
              "--env-file", str(tmp_path / "absent.env")])
    # That model is refused reasoning off, so the refusal offers only dropping
    # the temperature; a model that takes none is offered it too.
    assert str(refused.value).endswith("Drop the temperature")
    with refuses("or run it with --simulated-user-reasoning-effort none"):
        main(["run", "--package", str(ORDER_DESK), "--out-dir", str(tmp_path / "run"),
              "--simulated-user-model", "deepseek/deepseek-v4.1-flash",
              "--simulated-user-reasoning-effort", "low",
              "--simulated-user-temperature", "0.2", "--no-judge", "--estimate",
              "--env-file", str(tmp_path / "absent.env")])


# -- the estimate ----------------------------------------------------------------


def _judging(effort, token_priors):
    from evenwhen.estimates.judging import judging_estimate

    return judging_estimate(JUDGING, PricedModel(SMALL, dialect_at(ROUTER), effort,
                                                 contracts.DEFAULT_JUDGE_MAX_TOKENS),
                            token_priors=token_priors)


def test_the_estimate_rises_with_the_effort_and_names_its_prior(tmp_path, tabled):
    priors = priors_at(tmp_path)
    priced = {effort: _judging(effort, priors) for effort in ("none", *EFFORTS)}
    usd = [priced[effort]["usd"] for effort in ("none", *EFFORTS)]
    assert usd == sorted(usd) and len(set(usd)) == 4
    assert "reasoning" not in priced["none"]["token_prior_basis"]
    for effort in EFFORTS:
        assert f"the reasoning at {effort} assumed at" in priced[effort]["token_prior_basis"]


def test_the_estimate_states_the_token_cap_beside_the_projection(tmp_path, tabled):
    from evenwhen.estimates.judging import _REASONING_TOKENS

    priors = priors_at(tmp_path)
    for effort in ("none", *EFFORTS):
        judging = _judging(effort, priors)
        cap = 3200 + REASONING_ALLOWANCE_TOKENS[effort]
        assert judging["output_tokens_upper_bound"] == judging["calls"] * cap
        assert judging["usd_at_the_token_cap"] > judging["usd"]
    basis = _judging("high", priors)["token_prior_basis"]
    assert f"assumed at {_REASONING_TOKENS['high']} tokens per call" in basis


def test_a_call_is_priced_at_its_efforts_prior_until_calls_measure_it():
    """A call puts one question, and with nothing measured it reasons the
    prior of its effort, more at each effort above."""
    from evenwhen.estimates.judging import _QUOTING_ANSWER_TOKENS, _REASONING_TOKENS, _judge_pricing

    spent = [_judge_pricing(None, effort, route_dialect=dialect_at(ROUTER))
             for effort in EFFORTS]
    for effort, judge in zip(EFFORTS, spent, strict=True):
        assert judge.reply() - _QUOTING_ANSWER_TOKENS == _REASONING_TOKENS[effort]
    assert [judge.reasoning for judge in spent] == sorted(
        judge.reasoning for judge in spent)


def test_what_this_packages_calls_reasoned_is_weighed_against_the_prior(tmp_path):
    """Five calls at low that reasoned 340 tokens on average move the prior
    toward them as five calls weigh against it."""
    from evenwhen.estimates.judging import _REASONING_TOKENS, _judge_pricing

    spent = (482, 296, 277, 286, 356)
    out_dir = runs_root_with(tmp_path, *(
        calls(contracts.JUDGE_STAGE, 1, prompt_tokens=300, output_tokens=r + 20,
              version=PROTOCOL_VERSION, effort="low", reasoning=r)
        for r in spent))
    judge = _judge_pricing(priors_at(out_dir), "low", route_dialect=dialect_at(ROUTER))
    k = PRIOR_WEIGHT_CALLS
    assert judge.reasoning == pytest.approx(
        (5 * 339.4 + k * _REASONING_TOKENS["low"]) / (5 + k))
    assert "by 5 calls at low measured on this package at this model" in judge.basis


def test_the_grant_gate_reserves_usd_reserved_and_the_projection_and_the_cap_are_shown_beside_it():
    from evenwhen.estimates.run_total import cost_usd
    from evenwhen.jobs.grant_gate import reserved_usd

    priced = cost_usd(0.25, 1.5, 0.4)
    assert reserved_usd({"estimate": {"cost_usd": priced}}) == 0.4
    assert (priced["usd_projected"], priced["usd_at_the_token_cap"]) == (0.25, 1.5)
    rendered = render.render_estimate({"cost_usd": priced})
    first, second = rendered.splitlines()[:2]
    assert first == ("model cost: likely $0.2500, and a budget must cover $0.4000: Evenwhen's "
                     "model calls on your provider keys, which --budget limits. The agent's own "
                     "model calls aren't included")
    assert second.startswith("model cost upper bound: $1.5000. This isn't a forecast, and a budget "
                             "doesn't have to cover it:")
    assert "with its reply at the token limit" in second and "--max-call-seconds" not in second
    assert "1.5000  cost_usd.usd_at_the_token_cap" in rendered
    assert "what a budget must cover is estimate.cost_usd.usd_reserved" in rendered


def test_a_run_judged_at_the_effort_prices_only_that_effort(tmp_path):
    from evenwhen.estimates.judging import _judge_pricing

    out_dir = runs_root_with(tmp_path, calls(
        contracts.JUDGE_STAGE, 4, prompt_tokens=3_000, output_tokens=900,
        version=PROTOCOL_VERSION, effort="high", reasoning=800))
    high = _judge_pricing(priors_at(out_dir), "high", route_dialect=dialect_at(ROUTER))
    assert "4 calls at high measured on this package at this model" in high.basis
    low = _judge_pricing(priors_at(out_dir), "low", route_dialect=dialect_at(ROUTER))
    assert "measured" not in low.basis.split("the reasoning")[1], \
        "reasoning measured at high prices no other effort"


# -- the cost --------------------------------------------------------------------


def test_reasoning_tokens_are_read_off_the_usage_block_and_recorded(tmp_path):
    _, completion = _sent("openai/gpt-5.6-luna", ROUTER, "low", usage={
        "prompt_tokens": 900, "completion_tokens": 700, "total_tokens": 1600,
        "completion_tokens_details": {"reasoning_tokens": 550}})
    assert completion.reasoning_tokens == 550
    row = call_record(stage=contracts.JUDGE_STAGE, unit_id="judge_0001", attempt=1,
                      max_attempts=1, status=STATUS_ACCEPTED,
                      request=CallRequest("prompt", reasoning_effort="low"),
                      completion=completion).to_dict()
    assert row["reasoning_tokens"] == 550 and row["reasoning_effort"] == "low"
    log = tmp_path / "call_logs" / "judge.jsonl"
    log.parent.mkdir()
    log.write_text(json.dumps(row) + "\n" + json.dumps({**row, "reasoning_tokens": 50}) + "\n")
    report = analyze_cost(tmp_path, model_rates={"openai/gpt-5.6-luna": (0.0, 0.0, 0.0)})
    (stage,) = report.to_dict()["stages"]
    assert stage["reasoning_tokens"] == 600 and stage["output_tokens"] == 1400
    assert report.to_dict()["token_intensity"]["judge"]["reasoning_efforts"] == ["low"]
    assert "- judge: 600 of its 1,400 output tokens were reasoning" in to_markdown(report)


def test_a_usage_block_without_reasoning_records_none():
    _, completion = _sent("openai/gpt-5.6-luna", ROUTER, "none", usage={
        "prompt_tokens": 900, "completion_tokens": 70, "total_tokens": 970})
    assert completion.reasoning_tokens is None


def _run_estimate(model, out_dir, *, counterpart_reasoning_effort="none",
                  judge_reasoning_effort=contracts.DEFAULT_JUDGE_REASONING_EFFORT):
    from evenwhen.core.pricing import DEFAULT_RATES
    from evenwhen.estimates.run_total import run_estimate
    from evenwhen.package.loader import load

    package = load(ORDER_DESK)
    return run_estimate(package, scenarios=["asks_to_cancel_a_shipped_order"] * 2,
                        counterpart=PricedModel(model, dialect_at(ROUTER), counterpart_reasoning_effort, 700),
                        judges=PricedJudges(PricedModel(model, dialect_at(ROUTER), judge_reasoning_effort,
                                                        contracts.DEFAULT_JUDGE_MAX_TOKENS)),
                        limits=(8, PlayingLimits().max_call_seconds),
                        synthetic=synthetic_conversations(package, spoken=False, max_turns=8),
                        runs_root=recorded_runs_of(out_dir),
                        rates=DEFAULT_RATES)["estimate"]


def test_a_runs_estimate_states_the_token_cap_in_its_cost_alone(tmp_path, tabled):
    estimate = _run_estimate(SMALL, tmp_path, judge_reasoning_effort="medium")
    assert set(estimate) == {"price", "conversations", "playing", "judging", "cost_usd"}
    priced = estimate["cost_usd"]
    assert priced["usd_at_the_token_cap"] == pytest.approx(
        estimate["playing"]["usd_at_the_token_cap"]
        + estimate["judging"]["usd_at_the_token_cap"], abs=1e-5)
    assert priced["usd_at_the_token_cap"] > priced["usd_projected"]


def test_a_runs_estimate_prices_the_counterpart_at_its_token_cap_with_its_reasoning(
        tmp_path, tabled):
    """The playing's figure at the token cap prices each of the
    counterpart's replies at its reply budget and the reasoning allowance of
    its effort, as a judging model's is."""
    plain = _run_estimate(SMALL, tmp_path / "plain")["playing"]
    low = _run_estimate(SMALL, tmp_path / "low", counterpart_reasoning_effort="low")["playing"]
    # Every attempt the run may start at each of the two episodes, of eight
    # turns at most, which allow four replies.
    calls = (low["attempted_episodes_upper_bound"]
             * min(HISTORICAL_AVG_CALLS_PER_EPISODE[contracts.COUNTERPART_STAGE], 4))
    assert low["usd_at_the_token_cap"] - plain["usd_at_the_token_cap"] == pytest.approx(
        calls * REASONING_ALLOWANCE_TOKENS["low"] / 1e6
        * model_rates.HIGHEST_ROUTE_RATES[SMALL][2], rel=1e-3)
    assert low["counterpart"]["usd"] == plain["counterpart"]["usd"]


def test_the_projection_is_priced_at_the_route_and_the_cap_at_the_dearest(tmp_path, tabled):
    """A model priced at another's route but listing no dearer one projects
    what the other projects; only the figure at the token cap takes the
    other's dearest route, in the judging and in the playing."""
    route = ",".join(str(one) for one in model_rates.BUILTIN_MODEL_RATES[SMALL])
    with mock.patch.dict(os.environ, {model_rates.MODEL_RATES_ENV: f"acme/one-route={route}"}):
        tabled_route = _run_estimate(SMALL, tmp_path / "small")
        one_route = _run_estimate("acme/one-route", tmp_path / "one_route")
    assert tabled_route["cost_usd"]["usd_projected"] == one_route["cost_usd"]["usd_projected"]
    for part in ("judging", "playing"):
        assert tabled_route[part]["usd_at_the_token_cap"] > one_route[part][
            "usd_at_the_token_cap"]


def test_the_judge_reasons_at_high_unless_told_otherwise():
    import argparse

    from evenwhen.cli.model_args import add_judging_provider_args

    parser = argparse.ArgumentParser()
    add_judging_provider_args(parser, "judge")
    assert parser.parse_args([]).judge_reasoning_effort == "high"
    assert parser.parse_args(["--judge-reasoning-effort", "none"]).judge_reasoning_effort == "none"


def test_a_model_openrouter_refuses_reasoning_off_is_refused_none():
    openrouter = "https://openrouter.ai/api/v1"
    assert "can't run with reasoning off" in reasoning_effort_refusal("google/gemini-3.8-flash", openrouter, dialect_at(openrouter), "none")
    assert reasoning_effort_refusal("google/gemini-3.8-flash", openrouter, dialect_at(openrouter), "low") is None
    assert reasoning_effort_refusal("deepseek/deepseek-v4.1-flash", openrouter, dialect_at(openrouter), "none") is None
