"""Every priced stage's estimate rides the resolved token prior, and no
measurement it may not trust brings a figure below the prior.

``resolve_token_priors`` reads the call logs the working root's recorded runs
left. What this package's runs measured at the model priced may tighten a
figure; what other packages or models measured may only raise one. The call
logs here are written by their own writer, not by hand: what the resolver
reads has to be what a real run leaves behind.
"""
from __future__ import annotations

import itertools
import json
from pathlib import Path

import pytest

from conftest import OTHER_LAYOUT, SAME_LAYOUT
from evenwhen.cli.run_dir import recorded_runs_of
from evenwhen.core import contracts, model_rates
from evenwhen.core.call_log import CallLog, CallRequest, call_record
from evenwhen.core.completion import ProviderCompletion
from evenwhen.core.contracts import STATUS_ACCEPTED
from evenwhen.core.judge_protocol import PROTOCOL_VERSION
from evenwhen.core.route_dialects import dialect_at
from evenwhen.episodes.model_prompt import MODEL_PROMPT_VERSION
from evenwhen.estimates import playing
from evenwhen.estimates.judging import _QUOTING_ANSWER_TOKENS, _judge_pricing, judging_estimate
from evenwhen.estimates.pages import CHARACTERS_PER_TOKEN, Judging
from evenwhen.estimates.token_priors import (
    CALLS_PER_EPISODE_BASIS,
    CHARGE_SHARE_FLOOR,
    HISTORICAL_AVG_TOKENS_PER_CALL,
    blended,
    charge_ratio,
    counterpart_call,
    resolve_token_priors,
)
from evenwhen.evaluation.estimate_interface import PricedModel
from evenwhen.evaluation.judge_reply import (
    LAYOUTS,
    PROTOCOL_LAYOUT,
    layout_versions,
    protocol_layouts,
)
from evenwhen.evaluation.page import whole_of

SMALL, LARGE = "acme/judge-small", "acme/judge-large"

MODELS = {contracts.COUNTERPART_STAGE: SMALL, contracts.JUDGE_STAGE: SMALL}

#: Every call a test logs is a call of its own, as a run's are.
_CALLS = itertools.count()

#: The version of the prompt text a role's calls are asked in today.
_CURRENT = {contracts.JUDGE_STAGE: PROTOCOL_VERSION,
            contracts.COUNTERPART_STAGE: MODEL_PROMPT_VERSION}

#: The models these tests price stand in the rate tables.
pytestmark = pytest.mark.usefixtures("tabled")


OPENROUTER = "https://openrouter.ai/api/v1"
DIRECT = "https://api.openai.com/v1"
#: A counterpart that does not reason, each reply capped at 700 tokens.
PLAIN = PricedModel(SMALL, dialect_at(OPENROUTER), "none", 700)


def played(run_dir, package=None, **config):
    """A run of ``package``, by default the directory that holds ``run_dir``,
    as its lineage records it, with ``config``; a lineage the run holds is
    kept unless either is named."""
    lineage = Path(run_dir) / contracts.LINEAGE_FILE
    if not lineage.exists() or package is not None or config:
        lineage.parent.mkdir(parents=True, exist_ok=True)
        path = Path(package) if package is not None else Path(run_dir).parent
        lineage.write_text(json.dumps({"package": {"path": str(path.resolve())},
                                       **({"config": config} if config else {})}))


def package_at(directory):
    """The identity of a package at ``directory``, as an estimate is given
    it, under a fingerprint no recorded run holds: its runs are those that
    record its directory."""
    return {"path": str(Path(directory).resolve()), "sha256": "a fingerprint no run records"}


def page_of(n, tokens):
    """A page of its own, as the call log keeps it whole, ``tokens`` long as
    it is written."""
    user = f"call {n}\n"
    return whole_of({"system": "", "schema": {},
                     "user": user.ljust(round(tokens * CHARACTERS_PER_TOKEN) - 2, "x")})


def logged_calls(run_dir, stage, count, *, prompt_tokens, output_tokens, hit=0,
                 version=None, effort=None, reasoning=None, model=SMALL,
                 status=STATUS_ACCEPTED, write=None, charge=None, total=None, trial=False,
                 page_tokens=3_000.0):
    """``count`` calls of one role, logged into ``run_dir`` by the call log's
    own writer, each with an id and a prompt of its own, asked under
    ``version`` of the prompt text, the role's current one unless named, and
    each marked as a call of the trial where ``trial``. A judging model's
    prompt is a page ``page_tokens`` long as it is written."""
    version = version or _CURRENT.get(stage)
    played(run_dir)
    log = CallLog(Path(run_dir) / contracts.CALL_LOGS_DIR / f"{stage}.jsonl", truncate=False)
    for _ in range(count):
        n = next(_CALLS)
        completion = ProviderCompletion(
            output="{}", input_tokens=prompt_tokens, output_tokens=output_tokens,
            cache_hit_tokens=hit, cache_miss_tokens=prompt_tokens - hit,
            cache_write_tokens=write, charge_usd=charge, total_tokens=total,
            reasoning_tokens=reasoning, model=model)
        prompt = (page_of(n, page_tokens) if stage != contracts.COUNTERPART_STAGE
                  else f"call {n}\n")
        log.record(call_record(stage=stage, unit_id=f"{stage}_{n:04d}", attempt=1,
                               max_attempts=1, status=status,
                               request=CallRequest(prompt, template_version=version,
                                                   reasoning_effort=effort, trial=trial),
                               completion=completion))


def runs_root_with(tmp_path, *logged, package="t"):
    """A runs root holding one finished run of ``package``, whose logs hold
    ``logged`` — each the arguments of one ``logged_calls``. Returns the
    out_dir an estimate of the next run of the package ``t`` would resolve
    from."""
    runs_root = tmp_path / ".evenwhen" / "runs"
    for args, kwargs in logged:
        logged_calls(runs_root / package / "finished", *args, **kwargs)
    out_dir = runs_root / "t" / "current"
    out_dir.mkdir(parents=True, exist_ok=True)
    return out_dir


def calls(*args, **kwargs):
    """The arguments of one ``logged_calls``, for ``runs_root_with``."""
    return args, kwargs


def priors_at(out_dir, judge=SMALL):
    """What an estimate of a run into ``out_dir`` is priced from, as the CLI
    resolves it."""
    return resolve_token_priors(
        recorded_runs_of(out_dir), package=package_at(Path(out_dir).parent),
        models={contracts.COUNTERPART_STAGE: SMALL, contracts.JUDGE_STAGE: judge},
        layouts={contracts.JUDGE_STAGE: protocol_layouts()})


#: The pages a test's run asks: twenty episodes of thirty-four, each a page
#: of 1,500 tokens.
JUDGING = Judging(20 * 34, 1_500.0, "the prompts a test counts")


def _judging(token_priors=None, effort="none", judge=SMALL, **kwargs):
    return judging_estimate(JUDGING, PricedModel(judge, dialect_at(OPENROUTER), effort,
                                                 contracts.DEFAULT_JUDGE_MAX_TOKENS),
                            token_priors=token_priors, **kwargs)


def _pricing(token_priors=None, effort="none", base_url=OPENROUTER):
    return _judge_pricing(token_priors, effort, route_dialect=dialect_at(base_url))


# -- the counterpart -------------------------------------------------------------


def test_the_episode_estimate_prices_the_counterpart_at_the_measured_prior(tmp_path):
    miss, hit, out = HISTORICAL_AVG_TOKENS_PER_CALL[contracts.COUNTERPART_STAGE]
    out_dir = runs_root_with(tmp_path, calls(
        contracts.COUNTERPART_STAGE, 40, prompt_tokens=round(3 * (miss + hit)),
        output_tokens=round(3 * out)))
    builtin = playing.estimate_episodes_usd(
        100, counterpart=PLAIN)["counterpart"]
    measured = playing.estimate_episodes_usd(
        100, counterpart=PLAIN,
        token_priors=priors_at(out_dir))["counterpart"]
    assert measured["usd"] > builtin["usd"]
    assert measured["token_prior_basis"].startswith(
        "measured on this package at this model (40 calls")
    assert builtin["token_prior_basis"].startswith("the builtin prior (survey:")
    # the call count is structural — the prior moves money, never the count
    assert measured["calls"] == builtin["calls"]


def test_the_survey_prices_every_prompt_token_as_written_to_the_cache():
    """Caching is the model's, and the survey pooled every model's calls: a
    prompt token no cache is measured serving bills at most as a write."""
    miss, hit, out = HISTORICAL_AVG_TOKENS_PER_CALL[contracts.COUNTERPART_STAGE]
    tokens, basis = counterpart_call(None, None)
    assert tokens == (0.0, 0.0, out, miss + hit)
    assert basis.endswith("every prompt token priced as a cache write")


def test_the_episode_estimate_states_the_episodes_its_ratio_pooled_over():
    """A calls-per-episode figure with no denominator reads like a property of
    the pipeline. It is a pooled measurement, and the note says over what."""
    estimate = playing.estimate_episodes_usd(
        10, counterpart=PLAIN)
    assert CALLS_PER_EPISODE_BASIS in estimate["counterpart"]["note"]
    assert CALLS_PER_EPISODE_BASIS in estimate["agent_informational"]["note"]


# -- the judge's prompt ------------------------------------------------------------


def test_the_pages_are_priced_at_what_a_run_of_this_package_measured(tmp_path):
    """The priors guess at how many tokens a page's characters come to. A
    run of this package recorded it on its own pages, so the page priced is
    scaled by the ratio of what it recorded to those pages as written."""
    out_dir = runs_root_with(tmp_path, calls(
        contracts.JUDGE_STAGE, 500, prompt_tokens=2_000, output_tokens=100,
        page_tokens=1_600.0))
    shaped = _judging()
    measured = _judging(priors_at(out_dir))
    assert measured["calls"] == shaped["calls"] == 680
    assert _pricing(priors_at(out_dir)).ratio == pytest.approx((500 * 1.25 + 10) / 510)
    assert (f"500 calls measured on this package at this model under {PROTOCOL_VERSION} "
            "used 1.25 times the tokens of their prompts as written"
            ) in measured["token_prior_basis"]


def test_the_pages_this_pass_asks_set_the_length_whatever_was_recorded(tmp_path):
    """However many short pages were recorded, pages sixteen times as long
    are priced sixteen times as long: the recorded calls measure the ratio
    of tokens to a page as written, never a page's length."""
    out_dir = runs_root_with(tmp_path, calls(
        contracts.JUDGE_STAGE, 500, prompt_tokens=2_000, output_tokens=100,
        page_tokens=2_000.0))
    priors = priors_at(out_dir)
    short, long = (judging_estimate(Judging(100, page, "the prompts a test counts"),
                                    PricedModel(SMALL, dialect_at(OPENROUTER), "none",
                                                contracts.DEFAULT_JUDGE_MAX_TOKENS),
                                    token_priors=priors)
                   for page in (2_000.0, 32_000.0))
    reply = judging_estimate(Judging(100, 0.0, "no prompt"),
                             PricedModel(SMALL, dialect_at(OPENROUTER), "none",
                                         contracts.DEFAULT_JUDGE_MAX_TOKENS),
                             token_priors=priors)["usd"]
    assert long["usd"] - reply == pytest.approx(16 * (short["usd"] - reply), rel=1e-3)
    assert long["usd_reserved"] > 10 * short["usd_reserved"]


def test_the_builtin_survey_does_not_price_a_page(tmp_path):
    """The survey's judge calls are other packages' episodes. Priced from
    them, the estimate would read as measured while standing on nobody's
    transcript, so the pages stand and say so."""
    basis = _judging(priors_at(tmp_path))["token_prior_basis"]
    assert basis.startswith(
        "the prompt priced as written; none of it served from a cache and all of it priced "
        "as written to one, the most a prompt token costs, until this package's calls at this "
        "model report their cache hits;")
    assert "measured" not in basis


def test_a_few_measured_calls_move_the_ratio_in_proportion_to_their_number(tmp_path):
    """No threshold holds a measurement back: two calls move the prompt's
    ratio to the shape a sixth of the way from 1 to what they measured."""
    judge = _pricing(priors_at(runs_root_with(tmp_path, calls(
        contracts.JUDGE_STAGE, 2, prompt_tokens=12_000, output_tokens=100))))
    assert judge.ratio == pytest.approx(1 + (4 - 1) * 2 / 12, rel=1e-4)
    assert judge.prompt(1_500.0) == pytest.approx((1_500.0 * judge.ratio, 0.0, 0.0))
    assert "2 calls measured on this package at this model" in judge.basis


def test_a_new_package_is_never_priced_below_its_pages_by_anothers_runs(tmp_path):
    """Another package's calls came to fewer tokens than their pages as
    written: a new package's pages keep their length. Where they came to
    more, a new package's pages are raised by the same ratio."""
    fewer = _pricing(priors_at(runs_root_with(tmp_path / "fewer", calls(
        contracts.JUDGE_STAGE, 400, prompt_tokens=900, output_tokens=100,
        page_tokens=1_000.0), package="other")))
    assert (fewer.ratio, fewer.prompt(9_000.0)) == (1.0, (0.0, 0.0, 9_000.0))
    assert "other packages" not in fewer.basis
    more = _pricing(priors_at(runs_root_with(tmp_path / "more", calls(
        contracts.JUDGE_STAGE, 400, prompt_tokens=1_200, output_tokens=100,
        page_tokens=1_000.0), package="other")))
    assert more.ratio == pytest.approx(1.2, rel=1e-3)
    assert more.prompt(500.0) == pytest.approx((0.0, 0.0, 600.0), rel=1e-3)
    assert "scaled by 1.20, what 400 calls of other packages or models" in more.basis


def test_another_judge_models_runs_never_lower_the_prompt_or_its_cache(tmp_path):
    """This package's runs judged by another model measured short prompts,
    almost all served from cache. Priced at this model they may only raise
    the pages, and their cache hits price nothing."""
    out_dir = runs_root_with(tmp_path, calls(
        contracts.JUDGE_STAGE, 400, prompt_tokens=900, hit=850, output_tokens=100,
        model=LARGE, version=PROTOCOL_VERSION))
    judge = _pricing(priors_at(out_dir, judge=SMALL))
    assert (judge.ratio, judge.hit_share) == (1.0, 0.0)
    assert judge.prompt(3_000.0) == (0.0, 0.0, 3_000.0)
    own = _pricing(priors_at(out_dir, judge=LARGE))
    assert own.ratio < 1.0 and own.hit_share == pytest.approx(850 / 900)


def test_the_cache_is_priced_as_an_earlier_layout_measured_it_until_this_one_does(
        tmp_path, layouts):
    """The prompt's layout decides what a provider can serve from its cache.
    This package's calls at this model in an earlier layout measured almost
    every prompt a cache hit; with no call in this layout, they price the
    cache and the basis says whose layout it was. Once calls in this layout
    report their hits, they alone price it."""
    earlier = runs_root_with(tmp_path, calls(
        contracts.JUDGE_STAGE, 40, prompt_tokens=900, hit=850, output_tokens=100,
        version=OTHER_LAYOUT))
    judge = _pricing(priors_at(earlier))
    assert judge.hit_share == pytest.approx(850 / 900)
    assert judge.ratio == 1.0
    assert (f"94% of it a cache hit, as measured on this package's 40 calls at this model on a "
            f"prefix sent before their pass under an earlier layout's {OTHER_LAYOUT}"
            ) in judge.basis
    assert (f"a figure measured under an earlier prompt layout is used where the same calls under "
            f"{' or '.join(layout_versions())} measured none, and the prompt is priced as written "
            "now") in judge.basis
    assert SAME_LAYOUT in layout_versions() and OTHER_LAYOUT not in layout_versions()
    logged_calls(earlier.parent / "finished", contracts.JUDGE_STAGE, 40, prompt_tokens=900,
                 hit=450, output_tokens=100)
    current = _pricing(priors_at(earlier))
    assert current.hit_share == pytest.approx(0.5)
    assert "earlier layout" not in current.basis


# -- the layout ----------------------------------------------------------------------


def test_the_version_asked_today_is_in_the_table_in_its_layout():
    """A version left out of the table would leave its calls measuring
    nothing, whatever layout they share."""
    assert LAYOUTS[PROTOCOL_VERSION] == PROTOCOL_LAYOUT
    assert layout_versions()[0] == PROTOCOL_VERSION
    assert all(LAYOUTS[version] == PROTOCOL_LAYOUT for version in layout_versions())


def _measuring_every_figure(tmp_path, version, *, package="t", hit=600, prompt_tokens=2_000,
                            share=0.25, reasoning=450):
    """Forty calls of the judge under ``version``, measuring every figure its
    calls price: the prompt, its cache hits and writes, the reasoning at low
    and the provider's charge."""
    rate = model_rates.BUILTIN_MODEL_RATES[SMALL]
    return runs_root_with(tmp_path, calls(
        contracts.JUDGE_STAGE, 40, prompt_tokens=prompt_tokens, hit=hit, write=200,
        output_tokens=500, version=version, effort="low", reasoning=reasoning,
        charge=share * model_rates.price_call(rate, prompt_tokens - hit - 200, hit, 500,
                                              200)), package=package)


def _figures(judge):
    return (judge.ratio, judge.hit_share, judge.write_share, judge.reasoning, judge.charged)


def test_a_version_of_the_same_layout_carries_every_measurement(tmp_path, layouts):
    """Calls under an earlier version of this layout price every figure as
    calls under this version would, and each figure names the version and
    the calls it stands on."""
    carried = _pricing(priors_at(_measuring_every_figure(tmp_path / "same", SAME_LAYOUT)),
                       effort="low")
    current = _pricing(priors_at(_measuring_every_figure(tmp_path / "current",
                                                         PROTOCOL_VERSION)), effort="low")
    assert _figures(carried) == pytest.approx(_figures(current))
    assert carried.hit_share == pytest.approx(0.3) and carried.write_share == pytest.approx(0.1)
    assert carried.charged < 1.0 and carried.ratio < 1.0
    basis = carried.basis
    for said in (f"40 calls measured on this package at this model under {SAME_LAYOUT} "
                 "used 0.67 times the tokens of their prompts as written",
                 f"30% of it a cache hit, as measured on this package's 40 calls at this model on "
                 f"a prefix sent before their pass under {SAME_LAYOUT}",
                 f"10% of it written to the cache, as measured on 40 of them that reported their "
                 f"writes under {SAME_LAYOUT}",
                 f"40 calls at low measured on this package at this model under {SAME_LAYOUT}",
                 f"OpenRouter charged this package's 40 calls at this model under "
                 f"{SAME_LAYOUT} 0.25"):
        assert said in basis
    assert PROTOCOL_VERSION not in basis


def test_an_earlier_layout_carries_the_cache_and_the_reasoning_alone(tmp_path, layouts):
    """Calls under a version of an earlier layout, where no call in this one
    is recorded, price what the cache served of a prompt and what the model
    reasoned, as calls in this layout would; the prompt is the page as it is
    written now, and the charge the table's."""
    earlier = _pricing(priors_at(_measuring_every_figure(tmp_path / "earlier", OTHER_LAYOUT)),
                       effort="low")
    current = _pricing(priors_at(_measuring_every_figure(tmp_path / "current",
                                                         PROTOCOL_VERSION)), effort="low")
    nothing = _pricing(priors_at(tmp_path / "nothing"), effort="low")
    assert (earlier.hit_share, earlier.write_share, earlier.reasoning) == pytest.approx(
        (current.hit_share, current.write_share, current.reasoning))
    assert (earlier.ratio, earlier.charged) == (nothing.ratio, nothing.charged) == (1.0, 1.0)
    for said in (f"30% of it a cache hit, as measured on this package's 40 calls at this model on "
                 f"a prefix sent before their pass under an earlier layout's {OTHER_LAYOUT}",
                 f"10% of it written to the cache, as measured on 40 of them that reported their "
                 f"writes under an earlier layout's {OTHER_LAYOUT}",
                 f"40 calls at low measured on this package at this model under an earlier "
                 f"layout's {OTHER_LAYOUT},"):
        assert said in earlier.basis
    assert "the prompt priced as written;" in earlier.basis
    assert "OpenRouter charged" not in earlier.basis


def test_the_reasoning_at_an_effort_this_layout_has_not_measured_is_an_earlier_layouts(
        tmp_path, layouts):
    """This layout's calls reasoned at high, an earlier layout's at low and at
    high. Priced at low, the reasoning is the earlier layout's at low; at
    high, this layout's alone."""
    out_dir = runs_root_with(tmp_path, calls(
        contracts.JUDGE_STAGE, 40, prompt_tokens=1_000, output_tokens=50, effort="high",
        reasoning=900), calls(
        contracts.JUDGE_STAGE, 40, prompt_tokens=1_000, output_tokens=50, effort="low",
        reasoning=350, version=OTHER_LAYOUT), calls(
        contracts.JUDGE_STAGE, 40, prompt_tokens=1_000, output_tokens=50, effort="high",
        reasoning=5_000, version=OTHER_LAYOUT))
    low = _pricing(priors_at(out_dir), effort="low")
    assert low.reasoning == pytest.approx(blended(350, 40, 50))
    high = _pricing(priors_at(out_dir), effort="high")
    assert high.reasoning == pytest.approx(blended(900, 40, 270))
    assert "earlier layout" not in high.basis
    flat = _pricing(priors_at(out_dir), effort="medium")
    assert flat.reasoning == 135.0


def test_another_packages_calls_in_an_earlier_layout_only_raise(tmp_path, layouts):
    """Another package's calls at this model in an earlier layout, cached
    and reasoning briefly, lower nothing; reasoning at length, they raise the
    reasoning."""
    nothing = _pricing(priors_at(tmp_path / "nothing"), effort="low")
    lower = _pricing(priors_at(_measuring_every_figure(
        tmp_path / "lower", OTHER_LAYOUT, package="other", reasoning=20)), effort="low")
    assert _figures(lower) == _figures(nothing)
    higher = _pricing(priors_at(_measuring_every_figure(
        tmp_path / "higher", OTHER_LAYOUT, package="other", reasoning=900)), effort="low")
    assert higher.reasoning == 900.0 and higher.hit_share == 0.0
    assert (f"raised to 900, what 40 calls of other packages at this model under an "
            f"earlier layout's {OTHER_LAYOUT} used") in higher.basis


def test_what_this_version_measured_takes_precedence_figure_by_figure(tmp_path, layouts):
    """This version's calls measured the prompt and its cache; only the
    layout's earlier version's calls reported a charge. The prompt and the
    cache are this version's, and the charge is carried."""
    out_dir = _measuring_every_figure(tmp_path, SAME_LAYOUT, hit=1_800)
    logged_calls(out_dir.parent / "finished", contracts.JUDGE_STAGE, 5, prompt_tokens=1_000,
                 hit=500, output_tokens=50)
    judge = _pricing(priors_at(out_dir), effort="low")
    assert judge.hit_share == pytest.approx(0.5)
    assert judge.charged < 1.0
    basis = judge.basis
    assert (f"5 calls measured on this package at this model under {PROTOCOL_VERSION} "
            "used 0.33 times the tokens of their prompts as written") in basis
    assert (f"50% of it a cache hit, as measured on this package's 5 calls at this model on a "
            f"prefix sent before their pass under {PROTOCOL_VERSION}") in basis
    assert f"OpenRouter charged this package's 40 calls at this model under {SAME_LAYOUT}" in (
        basis)


def test_another_packages_calls_in_the_layout_only_raise(tmp_path, layouts):
    """Another package's calls under an earlier version of this layout,
    shorter, cheaper and cached, lower nothing; longer, they raise the
    prompt, and charged more, the charge."""
    nothing = _pricing(priors_at(tmp_path / "nothing"), effort="low")
    lower = _pricing(priors_at(_measuring_every_figure(
        tmp_path / "lower", SAME_LAYOUT, package="other", reasoning=20)), effort="low")
    assert _figures(lower) == _figures(nothing)
    assert lower.prompt(1_000.0) == (0.0, 0.0, 1_000.0)
    longer = _pricing(priors_at(_measuring_every_figure(
        tmp_path / "longer", SAME_LAYOUT, package="other", prompt_tokens=6_000)),
        effort="low")
    assert longer.prompt(1_000.0) == pytest.approx((0.0, 0.0, 2_000.0), rel=1e-3)
    assert (f"scaled by 2.00, what 40 calls of other packages or models under {SAME_LAYOUT} "
            "used against their prompts as written") in longer.basis
    higher = _pricing(priors_at(_measuring_every_figure(
        tmp_path / "higher", SAME_LAYOUT, package="other", share=1.5, reasoning=900)),
        effort="low")
    assert higher.charged == pytest.approx(1.5) and higher.reasoning == 900.0
    for said in (f"the share charged on 40 calls of other packages at this model under {SAME_LAYOUT}",
                 f"raised to 900, what 40 calls of other packages at this model under "
                 f"{SAME_LAYOUT} used"):
        assert said in higher.basis


# -- the judge's reply -------------------------------------------------------------


def test_every_answer_is_priced_as_one_that_quotes():
    judge = _pricing()
    assert judge.reply() == _QUOTING_ANSWER_TOKENS >= 40
    assert "every answer priced as one that quotes" in judge.basis


# -- cache writes and the provider's charge ---------------------------------------------


def test_the_estimate_prices_cache_writes_where_the_rate_has_one():
    """Unmeasured, every prompt token the cache does not serve is priced as
    written to it: at the write rate, and at the input rate for a rate
    that has no write."""
    miss, hit, out = HISTORICAL_AVG_TOKENS_PER_CALL[contracts.COUNTERPART_STAGE]
    rate = model_rates.BUILTIN_MODEL_RATES[SMALL]
    priced = {}
    for name, rates in (("write", rate), ("no write", rate[:3])):
        counterpart = playing.estimate_episodes_usd(
            100, counterpart=PLAIN,
            model_rates={SMALL: rates})["counterpart"]
        assert counterpart["avg_tokens_per_call"]["cache_write"] == round(miss + hit, 1)
        priced[name] = counterpart["usd"] / counterpart["calls"]
    assert priced["write"] == pytest.approx(
        model_rates.price_call(rate, 0, 0, out, miss + hit), rel=1e-3)
    assert priced["no write"] == pytest.approx(
        model_rates.price_call(rate[:3], miss + hit, 0, out), rel=1e-3)


def test_the_writes_this_packages_calls_measured_are_what_the_estimate_prices(tmp_path):
    out_dir = runs_root_with(tmp_path, calls(
        contracts.JUDGE_STAGE, 30, prompt_tokens=1_000, hit=600, write=100,
        output_tokens=50, version=PROTOCOL_VERSION))
    judge = _pricing(priors_at(out_dir))
    miss, hit, write = judge.prompt(1_000.0)
    assert write == pytest.approx(judge.ratio * 1_000.0 * 0.1)
    assert hit == pytest.approx(judge.ratio * 1_000.0 * 0.6)
    assert "10% of it written to the cache" in judge.basis


def _charged(tmp_path, stage, share, *, package="t", count=40, model=SMALL):
    """``count`` calls of ``stage`` at ``model``, each charged ``share`` of what the
    rate table bills it."""
    rate = model_rates.BUILTIN_MODEL_RATES[model]
    charge = share * model_rates.price_call(rate, 1_000, 0, 50)
    return runs_root_with(tmp_path, calls(stage, count, prompt_tokens=1_000, output_tokens=50,
                                          charge=charge, model=model), package=package)


def test_this_packages_charges_bring_the_estimate_below_the_table(tmp_path):
    """The provider charged this package's calls at this model a quarter of
    the table's figure; weighed against the table as ten calls, forty calls
    bring the figure to 0.4 of it."""
    expected = (40 * 0.25 + 10 * 1.0) / 50
    counterpart_dir = _charged(tmp_path / "c", contracts.COUNTERPART_STAGE, 0.25)
    table = playing.estimate_episodes_usd(
        100, counterpart=PLAIN,
        token_priors=priors_at(counterpart_dir))["counterpart"]
    assert f"priced at {expected:.2f} of the rate table's figure" in table["token_prior_basis"]
    ratio, _ = charge_ratio(
        priors_at(counterpart_dir)["measured"][contracts.COUNTERPART_STAGE], dialect_at(OPENROUTER))
    assert ratio == pytest.approx(expected)
    judge_dir = _charged(tmp_path / "j", contracts.JUDGE_STAGE, 0.25)
    assert _pricing(priors_at(judge_dir)).charged == pytest.approx(expected)
    judged = _judging(priors_at(judge_dir))
    unscaled = _judging(priors_at(runs_root_with(tmp_path / "u", calls(
        contracts.JUDGE_STAGE, 40, prompt_tokens=1_000, output_tokens=50))))
    assert judged["usd"] == pytest.approx(unscaled["usd"] * expected, rel=1e-3)


@pytest.mark.parametrize("apart", [False, True])
def test_the_reasoning_is_counted_once_in_the_share_the_provider_charged(tmp_path, apart):
    """A judge reasoned 300 tokens a call before a 50-token answer, and the
    provider charged the table's figure for all of it: whether it counted the
    reasoning within the output tokens or apart from them, the share charged
    is the table's, and the reasoning is priced once, in the reply."""
    rate = model_rates.BUILTIN_MODEL_RATES[SMALL]
    output = 50 if apart else 350
    measured = priors_at(runs_root_with(tmp_path, calls(
        contracts.JUDGE_STAGE, 40, prompt_tokens=1_000, output_tokens=output, effort="low",
        reasoning=300, total=1_000 + output + (300 if apart else 0),
        charge=model_rates.price_call(rate, 1_000, 0, 350))))
    judge = _pricing(measured, effort="low")
    assert judge.charged == pytest.approx(1.0)
    assert judge.reply() == pytest.approx(_QUOTING_ANSWER_TOKENS + judge.reasoning)


def test_another_packages_charges_never_lower_the_estimate(tmp_path):
    lower = _charged(tmp_path / "low", contracts.JUDGE_STAGE, 0.25, package="other")
    assert _pricing(priors_at(lower)).charged == 1.0
    higher = _charged(tmp_path / "high", contracts.JUDGE_STAGE, 1.5, package="other")
    judge = _pricing(priors_at(higher))
    assert judge.charged == pytest.approx(1.5)
    assert "raised to 1.50" in judge.basis


def test_another_models_charges_and_reasoning_never_raise_the_estimate(tmp_path):
    """What a provider charged, and how long a model reasoned, are the model's
    own: another model's calls in another package raise neither."""
    dearer = _charged(tmp_path / "dear", contracts.JUDGE_STAGE, 2.5, package="other",
                      model=LARGE)
    assert _pricing(priors_at(dearer)).charged == 1.0
    longer = priors_at(runs_root_with(tmp_path / "long", calls(
        contracts.JUDGE_STAGE, 40, prompt_tokens=1_000, output_tokens=50, effort="low",
        reasoning=5_000, model=LARGE), package="other"))
    assert _pricing(longer, effort="low").reasoning == _pricing(effort="low").reasoning


def test_the_charges_measured_on_openrouter_never_price_a_direct_route(tmp_path):
    """A charge is recorded only on an OpenRouter route, so what OpenRouter
    charged never lowers the figure for a model sent to another endpoint."""
    measured = priors_at(_charged(tmp_path, contracts.JUDGE_STAGE, 0.25))
    assert charge_ratio(measured["measured"][contracts.JUDGE_STAGE],
                                    dialect_at(DIRECT))[0] == 1.0
    assert _pricing(measured, base_url=DIRECT).charged == 1.0
    counterpart = priors_at(_charged(tmp_path / "c", contracts.COUNTERPART_STAGE, 0.25))
    direct = playing.estimate_episodes_usd(
        100, counterpart=PLAIN._replace(route_dialect=dialect_at(DIRECT)), token_priors=counterpart)
    table = playing.estimate_episodes_usd(
        100, counterpart=PLAIN._replace(route_dialect=dialect_at(DIRECT)))
    assert direct["usd"] == pytest.approx(table["usd"], rel=0.5)
    assert "this route doesn't report a charge" in direct["counterpart"]["token_prior_basis"]


def test_no_run_of_charges_scales_the_estimate_below_the_floor(tmp_path):
    """Calls charged next to nothing bring the share down only as far as the
    floor, however many of them there are."""
    measured = priors_at(_charged(tmp_path, contracts.JUDGE_STAGE, 0.001, count=10_000))
    assert _pricing(measured).charged == CHARGE_SHARE_FLOOR


def test_the_figure_at_the_token_cap_stays_the_tables(tmp_path):
    """The charges scale the projection, never the worst case an approver
    reads beside it."""
    charged = _judging(priors_at(_charged(tmp_path / "a", contracts.JUDGE_STAGE, 0.25)))
    unscaled = _judging(priors_at(runs_root_with(tmp_path / "b", calls(
        contracts.JUDGE_STAGE, 40, prompt_tokens=1_000, output_tokens=50))))
    assert charged["usd"] < unscaled["usd"]
    assert charged["usd_at_the_token_cap"] == unscaled["usd_at_the_token_cap"]


def test_a_zero_charge_where_the_table_bills_above_zero_is_no_charge(tmp_path):
    """A run of zero charges on a model the table prices says nothing of what
    the calls cost: it is billed from the table and measures no share."""
    measured = priors_at(_charged(tmp_path, contracts.JUDGE_STAGE, 0.0))
    assert measured["measured"][contracts.JUDGE_STAGE]["own"]["charged"] is None
    row = {"input_tokens": 1_000, "output_tokens": 50, "charge_usd": 0.0}
    rate = model_rates.BUILTIN_MODEL_RATES[SMALL]
    assert model_rates.billed_usd(row, rate) == (model_rates.table_usd(row, rate), "rate_table")
    assert model_rates.billed_usd(row, (0.0, 0.0, 0.0)) == (0.0, "provider_charge")


def test_the_model_that_hears_is_priced_in_its_own_stage_on_its_own_page(tmp_path):
    """The audio judge is asked a page of its own: what this package's judge
    calls measured never prices it, and once its own calls measure it, they
    price it."""
    judged = runs_root_with(tmp_path / "judged", calls(
        contracts.JUDGE_STAGE, 500, prompt_tokens=6_000, output_tokens=100))
    priors = resolve_token_priors(
        recorded_runs_of(judged), package=package_at(Path(judged).parent),
        models={contracts.JUDGE_STAGE: SMALL, contracts.HEARING_STAGE: LARGE},
        layouts={contracts.JUDGE_STAGE: protocol_layouts(),
                 contracts.HEARING_STAGE: protocol_layouts()})
    hearing = _judge_pricing(priors, "none", route_dialect=dialect_at(OPENROUTER),
                             stage=contracts.HEARING_STAGE)
    assert hearing.ratio == 1.0
    assert hearing.basis.startswith("the prompt priced as written;")
    own = runs_root_with(tmp_path / "own", calls(
        contracts.JUDGE_STAGE, 500, prompt_tokens=6_000, output_tokens=100),
        calls(contracts.HEARING_STAGE, 500, prompt_tokens=1_500, output_tokens=100,
              model=LARGE, version=PROTOCOL_VERSION))
    priors = resolve_token_priors(
        recorded_runs_of(own), package=package_at(Path(own).parent),
        models={contracts.JUDGE_STAGE: SMALL, contracts.HEARING_STAGE: LARGE},
        layouts={contracts.JUDGE_STAGE: protocol_layouts(),
                 contracts.HEARING_STAGE: protocol_layouts()})
    measured = _judge_pricing(priors, "none", route_dialect=dialect_at(OPENROUTER),
                              stage=contracts.HEARING_STAGE)
    assert measured.ratio == pytest.approx(blended(0.5, 500, 1.0))
