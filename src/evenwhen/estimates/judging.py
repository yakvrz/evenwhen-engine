"""What a judging model's pages cost: each page priced against what the
package's recorded runs measured, the cold cache, the reserve and the figure
at the token cap; the brief check's pages alike."""
from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from typing import Any, NamedTuple

from evenwhen.core import model_rates, token_prior_survey
from evenwhen.core.contracts import (
    BRIEF_CHECK_STAGE,
    JUDGE_STAGE,
    NO_REASONING,
)
from evenwhen.core.reasoning_effort import REASONING_ALLOWANCE_TOKENS
from evenwhen.estimates import spread
from evenwhen.estimates import token_priors as priors
from evenwhen.estimates.pages import (
    ASKED_AGAIN_PRIOR,
    CHARACTERS_PER_TOKEN,
    PLACED_FROM,
    Judging,
    with_asked_again,
)
from evenwhen.evaluation.estimate_interface import PricedModel
from evenwhen.evaluation.judge_reply import layout_versions

#: A verdict that quotes its evidence, with its why: every reply is priced as
#: one.
_QUOTING_ANSWER_TOKENS = 49
#: What a model reasoning at each effort spends on one page before it
#: answers, a prior: high is priced at twice medium's.
_REASONING_TOKENS = {"low": 50, "medium": 135, "high": 270}


class _JudgeCalls(NamedTuple):
    """How a judge's call is priced: its page scaled by ``ratio``;
    ``hit_share`` of it a cache hit and ``write_share`` written
    to the cache, each nothing until calls measure it; the reasoning's tokens
    a call; the share of the rate table's figure a call is charged,
    ``charged``; and what the figure stands on."""

    ratio: float
    hit_share: float
    write_share: float
    reasoning: float
    charged: float
    basis: str

    def prompt(self, page: float) -> tuple[float, float, float]:
        """A call's prompt tokens: cache miss, cache hit and cache write."""
        tokens = page * self.ratio
        hit = tokens * self.hit_share
        write = min(tokens - hit, tokens * self.write_share)
        return tokens - hit - write, hit, write

    def reply(self) -> float:
        """A call's reply tokens, its answer and the reasoning before it."""
        return _QUOTING_ANSWER_TOKENS + self.reasoning


#: What a provider's cache serves of what :func:`~evenwhen.estimates.pages.placed_in_conversations`
#: says it can, before this package's calls measure it: a prior, about what providers serve of it on
#: a package's whole first pass, which is all of it.
PLACED_SCALE_PRIOR = 1.0


def _placed_scale(own: Mapping[str, Any], predicted: float,
                  asked_under: Callable[[Sequence[str]], str]) -> tuple[float, str]:
    """What the share a cache can serve by a page's place, ``predicted``, is scaled by, and what
    that stands on: the share this package's calls at the model on a prefix first sent in their
    own pass were served (``own``'s ``cold_hit_share``), over ``predicted``, weighed against
    :data:`PLACED_SCALE_PRIOR` as ``token_priors.blended`` weighs a measurement; the prior where
    none is recorded."""
    if not own.get("cold_hit_share") or predicted <= 0:
        return PLACED_SCALE_PRIOR, (f"{PLACED_SCALE_PRIOR:.2f}, an assumption: providers have "
                                    "served about that much of it on whole first passes")
    measured, calls, versions = own["cold_hit_share"]
    ratio = min(1.0 / predicted, measured / predicted)
    scale = priors.blended(ratio, calls, PLACED_SCALE_PRIOR)
    return scale, (f"{scale:.2f}: this package's {calls} calls at this model on a prefix first "
                   f"sent in their own pass{asked_under(versions)} were served {measured:.0%}, "
                   f"{ratio:.2f} of it, weighted against an assumed {PLACED_SCALE_PRIOR:.2f} as "
                   f"{priors.PRIOR_WEIGHT_CALLS} calls")


class _Layouts:
    """How a figure names the prompt layouts its calls were asked under, and whether any figure
    priced rests on calls of an earlier layout than this protocol's."""

    def __init__(self) -> None:
        self.earlier = False

    def asked_under(self, versions: Sequence[str]) -> str:
        """The layouts ``versions`` as a figure's basis names them."""
        if not set(versions) & set(layout_versions()):
            self.earlier = True
            return f" under an earlier layout's {' and '.join(versions)}"
        return priors.asked_under(versions)


def _judge_pricing(token_priors: Mapping[str, Any] | None, effort: str, *,
                   route_dialect: str, stage: str = JUDGE_STAGE,
                   new: float = 0.0,
                   placed: tuple[float, float] | None = None) -> _JudgeCalls:
    """How the calls of a judging model are priced, each from what calls in its
    own stage measured, and what each figure stands on.

    Every figure but the cache's stands at the most a call is likely to
    ledger, and only what this package's recorded runs measured at this judge
    model can bring a figure below it; what other packages measured at this
    model may only raise one, and what other models measured only the prompt,
    since the charge and the reasoning are the model's own. Every figure a
    recorded call measures is measured by the calls asked in this protocol's
    layout; where none of them measured what a cache served or what the
    model reasoned, by the calls of the latest earlier layout that did, under
    the same rules (``token_priors.resolve_token_priors``). The prompt and
    the charge are never measured in an earlier layout: the page is priced
    as it is written now.

    - The prompt is the page scaled as :func:`_prompt_ratio` says, and what a
      cache serves of it is :func:`_cache_shares`'s.
    - The answer is priced as one that quotes, ``_QUOTING_ANSWER_TOKENS``.
    - The reasoning at ``effort`` is :func:`_reasoning`'s.
    - The rate table's figure is scaled by the share of it the provider
      charged this package's calls at this model on a route that speaks the
      judge's route's dialect, ``route_dialect`` (``token_priors.charge_ratio``)."""
    by_stage = (token_priors or {}).get("measured") or {}
    measured = by_stage.get(stage) or {}
    own = (measured.get("own") or {}).get("layout") or {}
    others = (measured.get("others") or {}).get("layout") or {}
    this_model = (measured.get("this_model") or {}).get("layout") or {}
    in_this_layout = f" under {' or '.join(layout_versions())}"
    weighed = f"weighted against the assumption as {priors.PRIOR_WEIGHT_CALLS} calls"
    layouts = _Layouts()
    ratio, prompt = _prompt_ratio(own, others, weighed)
    hit_share, write_share, served = _cache_shares(own, stage, new, placed, layouts)
    prompt += served
    prompt += f"; every answer priced as one that quotes, {_QUOTING_ANSWER_TOKENS} tokens"
    reasoning, reasoned = _reasoning(effort, own, this_model, weighed, layouts)
    prompt += reasoned
    if layouts.earlier:
        prompt += ("; a figure measured under an earlier prompt layout is used where the same "
                   f"calls{in_this_layout} measured none, and the prompt is priced as written now")
    charged, charged_basis = priors.charge_ratio({"own": own, "this_model": this_model},
                                                      route_dialect)
    return _JudgeCalls(ratio, hit_share, write_share, reasoning, charged,
                       f"{prompt}; priced at {charged_basis}")


def _prompt_ratio(own: Mapping[str, Any], others: Mapping[str, Any],
                  weighed: str) -> tuple[float, str]:
    """What the page as this pass prices it is scaled by to give a call's prompt tokens, and what
    that stands on: the ratio of the prompt tokens this package's calls measured to their own
    pages' length as written (:func:`~evenwhen.estimates.pages.written_tokens`), weighed against 1
    as ``token_priors.blended`` weighs a measurement. The measurement corrects how far the
    characters-a-token prior missed on the pages it was taken on, and this pass's pages still set
    the length. With none, the ratio is raised to what other packages' or models' calls measured
    where that is more."""
    ratio = 1.0
    prompt = "the prompt priced as written"
    if own.get("prompt_per_character"):
        per_character, calls, versions = own["prompt_per_character"]
        measured_ratio = per_character * CHARACTERS_PER_TOKEN
        ratio = priors.blended(measured_ratio, calls, 1.0)
        prompt += (f", scaled by {ratio:.2f}: {calls} calls measured on this package at this "
                   f"model{priors.asked_under(versions)} used {measured_ratio:.2f} times the "
                   f"tokens of their prompts as written, a ratio {weighed}")
    elif others.get("prompt_per_character"):
        per_character, calls, versions = others["prompt_per_character"]
        if per_character * CHARACTERS_PER_TOKEN > 1.0:
            ratio = per_character * CHARACTERS_PER_TOKEN
            prompt += (f", scaled by {ratio:.2f}, what {calls} calls of other packages or "
                       f"models{priors.asked_under(versions)} used against their prompts as "
                       "written")
    return ratio, prompt


def _cache_shares(own: Mapping[str, Any], stage: str, new: float,
                  placed: tuple[float, float] | None,
                  layouts: _Layouts) -> tuple[float, float, str]:
    """The share of a call's prompt priced as a cache hit, the share priced as written to the
    cache, and what they stand on.

    What a cache serves of a page depends on how the package's pages begin alike
    (`evaluation/page.py`), and on whether a pass before has asked the page's prefix. ``new`` of
    the pages are on a prefix no recorded call at this model holds, and are priced at the cold
    cache (:func:`_cold_cache`). Of those, ``placed`` gives the share of all the pages that are in
    a conversation of :data:`PLACED_FROM` pages or more, and the share of their tokens a cache can
    serve them by their place in it (:func:`new_and_placed`): they are priced at that share,
    scaled by :func:`_placed_scale`, as served from the cache, and the rest of each as written to
    it. The rest are priced at the warm cache (:func:`_warm_cache`)."""
    warm_hit, warm_write, warm = _warm_cache(own, layouts)
    cold_hit, cold_write, cold = _cold_cache(own, stage, layouts)
    in_place = placed_hit = 0.0
    on_new = f"priced at the cold cache: {cold}"
    if placed is not None and new > 0:
        in_place, predicted = min(new, placed[0]), placed[1]
        scale, scale_basis = _placed_scale(own, predicted, layouts.asked_under)
        placed_hit = min(1.0, predicted * scale)
        on_new = (f"{in_place / new:.0%} of them in a conversation of {PLACED_FROM} or more "
                  "prompts, priced by each prompt's place in it: the first finds the cache cold "
                  "unless an earlier conversation's prompt began the same way, and each later "
                  "one is served what it shares with the conversation's other prompts, "
                  f"{predicted:.0%} of their tokens, scaled by {scale_basis}, so "
                  f"{placed_hit:.0%} a cache hit and the rest written to it"
                  + (f"; the rest priced at the cold cache: {cold}" if new - in_place > 1e-9
                     else ""))
    if new <= 0:
        served = f"; {warm}"
    elif new >= 1:
        served = f"; every prompt on a prefix no recorded call at this model used, {on_new}"
    else:
        served = (f"; {1 - new:.0%} of the prompts on a prefix a recorded call at this model "
                  f"used, {warm}; {new:.0%} on a new prefix, {on_new}")
    rest = new - in_place
    hit_share = rest * cold_hit + in_place * placed_hit + (1 - new) * warm_hit
    write_share = (rest * cold_write + in_place * (1 - placed_hit)
                   + (1 - new) * warm_write)
    return hit_share, write_share, served


def _warm_cache(own: Mapping[str, Any], layouts: _Layouts) -> tuple[float, float, str]:
    """The shares of a page on a prefix asked before served from the cache and written to it,
    and what they stand on: as this package's other calls at this model measured them; where none
    did, at the cold cache its calls measured, the least a prefix asked before is served; and
    where no call measured either, no call is priced as served from a cache, and every prompt
    token as written to one, the most a prompt token bills."""
    warm_hit, warm_write = 0.0, 1.0
    if own.get("hit_share"):
        warm_hit, calls, versions = own["hit_share"]
        warm_write = 0.0
        warm = (f"{warm_hit:.0%} of it a cache hit, as measured on this package's {calls} calls at "
                f"this model on a prefix sent before their pass{layouts.asked_under(versions)}")
        if own.get("write_share"):
            warm_write, calls, versions = own["write_share"]
            warm += (f", {warm_write:.0%} of it written to the cache, as measured on {calls} of "
                     f"them that reported their writes{layouts.asked_under(versions)}")
    elif own.get("cold_hit_share"):
        # A first pass's calls are all cold: a prefix asked before is served
        # at least as much as one its pass asked first.
        warm_hit, calls, versions = own["cold_hit_share"]
        warm_write = 0.0
        warm = (f"{warm_hit:.0%} of it a cache hit, the least a prefix sent before gets, as "
                f"measured on this package's {calls} calls at this model on a prefix first sent in "
                f"their own pass{layouts.asked_under(versions)}, until its calls on a prefix sent "
                "before their pass report their cache hits")
        if own.get("cold_write_share"):
            warm_write, calls, versions = own["cold_write_share"]
            warm += (f", {warm_write:.0%} of it written to the cache, as measured on {calls} of "
                     f"them that reported their writes{layouts.asked_under(versions)}")
    else:
        warm = ("none of it served from a cache and all of it priced as written to one, the most "
                "a prompt token costs, until this package's calls at this model report their "
                "cache hits")
    return warm_hit, warm_write, warm


def _cold_cache(own: Mapping[str, Any], stage: str,
                layouts: _Layouts) -> tuple[float, float, str]:
    """The shares of a page on a new prefix served from the cache and written to it, and what
    they stand on: as this package's calls at this model on a prefix first asked in their own
    pass measured them, and where none did, at the builtin survey's
    (``token_prior_survey.cold_cache_shares``), and every prompt token as written to the cache for
    a stage the survey did not measure."""
    cold_hit, cold_write = 0.0, 1.0
    builtin = token_prior_survey.cold_cache_shares()
    if own.get("cold_hit_share"):
        cold_hit, calls, versions = own["cold_hit_share"]
        cold_write = 0.0
        cold = (f"{cold_hit:.0%} of it a cache hit, as measured on this package's {calls} calls at "
                f"this model on a prefix first sent in their own pass"
                f"{layouts.asked_under(versions)}")
        if own.get("cold_write_share"):
            cold_write, calls, versions = own["cold_write_share"]
            cold += (f", {cold_write:.0%} written to it, as measured on {calls} of them that "
                     f"reported their writes{layouts.asked_under(versions)}")
    elif stage in builtin:
        cold_hit, cold_write = builtin[stage]
        calls, runs = token_prior_survey.cold_cache_support()[stage]
        cold = (f"{cold_hit:.0%} of it a cache hit and {cold_write:.0%} written to it, as the "
                f"built-in survey of {calls} calls across {runs} runs on a prefix first sent in "
                "their own pass found, until this package's calls at this model measure it")
    else:
        cold = ("none of it served from a cache and all of it priced as written to one, the most "
                "a prompt token costs: no call of this stage is recorded on a prefix first sent "
                "in its own pass")
    return cold_hit, cold_write, cold


def _reasoning(effort: str, own: Mapping[str, Any], this_model: Mapping[str, Any], weighed: str,
               layouts: _Layouts) -> tuple[float, str]:
    """The reasoning tokens a call at ``effort`` is priced at, and what they stand on:
    ``_REASONING_TOKENS`` a call, weighed against the mean this package's calls at that effort
    spent, and raised to what other packages' calls at this model at that effort spent where
    more."""
    reasoning = 0.0
    said = ""
    if effort != NO_REASONING:
        reasoning = float(_REASONING_TOKENS[effort])
        said += f"; the reasoning at {effort} assumed at {reasoning:.0f} tokens per call"
        spent, versions = (own.get("reasoning") or {}).get(effort) or ((), ())
        if spent:
            reasoning = priors.blended(sum(spent) / len(spent), len(spent), reasoning)
            said += (f", scaled to {reasoning:.0f} by {len(spent)} calls at {effort} measured on "
                     f"this package at this model{layouts.asked_under(versions)}, {weighed}")
        elsewhere, versions = (this_model.get("reasoning") or {}).get(effort) or ((), ())
        if elsewhere and sum(elsewhere) / len(elsewhere) > reasoning:
            reasoning = sum(elsewhere) / len(elsewhere)
            said += (f", raised to {reasoning:.0f}, what {len(elsewhere)} calls of other "
                     f"packages at this model{layouts.asked_under(versions)} used")
    return reasoning, said


def judging_estimate(judging: Judging, model: PricedModel, *,
                     token_priors: Mapping[str, Any] | None = None,
                     stage: str = JUDGE_STAGE,
                     audio: tuple[float, str] | None = None) -> dict[str, Any]:
    """What ``model``'s pages cost: each call on its page, as ``_judge_pricing``
    weighs the page against what recorded runs measured in ``token_priors``
    in ``stage``, the pages on a prefix no recorded call at the model holds
    priced at the cold cache (:func:`new_prefix_share`). Where ``audio`` is given, the
    prompt tokens of a page's recording and what they stand on
    (:func:`~evenwhen.estimates.call.audio_tokens`), each call carries them besides, none of them
    served from a cache, and ``audio_basis`` says so.

    ``usd`` is the likely cost: the calls ``judging`` counts. ``usd_reserved``,
    what the grant gate reserves, is that raised by the spread of billed over
    projected (``spread.spread_multiplier``), which ``spread_basis``
    states, and never below its likely calls with the trial's at its most,
    at the same price. Every call's reply, reasoning and all, stops at its
    token cap: the model's reply budget and its effort's reasoning
    allowance. So the figure states ``output_tokens_upper_bound``, the cap
    over every call the executor can make of the pages, each at every ask it
    can take, the trial's included, and ``usd_at_the_token_cap``, those calls
    with every reply at the cap, at the highest rate any route of the model
    bills. No USD figure is a ceiling: a call's cost is the tokens it
    carries."""
    judge_model, reasoning_effort = model.model, model.reasoning_effort
    _, rates = model_rates.rate_for_model(judge_model)
    highest = model_rates.highest_rate(judge_model, rates)
    cap = model.max_tokens + REASONING_ALLOWANCE_TOKENS[reasoning_effort]
    judge = _judge_pricing(token_priors, reasoning_effort, route_dialect=model.route_dialect,
                           stage=stage,
                           new=new_prefix_share(judging, judge_model, token_priors),
                           placed=new_and_placed(judging, judge_model, token_priors))
    calls = math.ceil(judging.calls)
    most = calls if judging.calls_at_most is None else math.ceil(judging.calls_at_most)
    floor = calls if judging.reserved_calls is None else math.ceil(judging.reserved_calls)
    miss, hit, write = judge.prompt(judging.page)
    if audio is not None:
        miss += audio[0]
    a_call = model_rates.price_call(rates, miss, hit, judge.reply(), write) * judge.charged
    usd = calls * a_call
    multiplier, spread_basis = spread.spread_multiplier(token_priors, stage)
    at_the_cap = most * model_rates.price_call(highest, miss, hit, cap, write)
    return {"calls": calls, "model": judge_model, "usd": round(usd, 6),
            "usd_reserved": round(max(usd * multiplier, floor * a_call), 6),
            "output_tokens_upper_bound": most * cap, "usd_at_the_token_cap": round(at_the_cap, 6),
            "seconds_a_call": _seconds_a_call(token_priors, stage),
            **({"dry_run_upper_bound": math.ceil(judging.upper_bound)}
               if judging.upper_bound is not None else {}),
            "basis": judging.basis, **({"ceiling": judging.ceiling} if judging.ceiling else {}),
            "token_prior_basis": judge.basis,
            **({"audio_basis": audio[1]} if audio is not None else {}),
            "spread_basis": (f"{spread_basis}; and never below {floor} calls, its likely calls "
                             "plus the smoke test's maximum" if floor > calls
                             else spread_basis)}


def _seconds_a_call(token_priors: Mapping[str, Any] | None, stage: str) -> float | None:
    """The mean seconds a call of ``stage`` at its model took on this
    package's recorded calls, or on other packages' where it has none; None
    where no call measured it."""
    measured = ((token_priors or {}).get("measured") or {}).get(stage) or {}
    layouts = [(measured.get(which) or {}).get("layout") or {} for which in ("own", "this_model")]
    for layout in layouts:
        if layout.get("seconds"):
            return round(layout["seconds"][0], 2)
    return None


def new_prefix_share(judging: Judging, model: str,
                     token_priors: Mapping[str, Any] | None) -> float:
    """The share of ``judging``'s pages, each by the calls it stands for, on
    a prefix no recorded call at ``model`` holds (``token_priors``'
    ``prefixes``, ``token_priors.resolve_token_priors``): a page whose prefix
    no pass has asked finds the provider's cache cold. Nothing where it
    counts no page by its prefix."""
    held = ((token_priors or {}).get("prefixes") or {}).get(model) or frozenset()
    every = sum(judging.prefixes.values())
    if not every:
        return 0.0
    return sum(count for prefix, count in judging.prefixes.items()
               if prefix not in held) / every


def new_and_placed(judging: Judging, model: str,
                   token_priors: Mapping[str, Any] | None) -> tuple[float, float] | None:
    """Of ``judging``'s pages on a prefix no recorded call at ``model`` holds
    (:func:`new_prefix_share`), the share of all its pages that are in a conversation of
    :data:`PLACED_FROM` pages or more, and the share of their tokens a provider's cache can
    serve them by their place in it (:func:`~evenwhen.estimates.pages.placed_in_conversations`);
    None where there are none."""
    held = ((token_priors or {}).get("prefixes") or {}).get(model) or frozenset()
    every = sum(judging.prefixes.values())
    found = [one for prefix, one in judging.placed.items() if prefix not in held]
    pages, tokens = sum(one[0] for one in found), sum(one[1] for one in found)
    if not every or not pages or not tokens:
        return None
    return min(1.0, pages / every), sum(one[2] for one in found) / tokens


def brief_checking_estimate(pages: Judging, brief_check: PricedModel, *,
                            token_priors: Mapping[str, Any] | None) -> dict[str, Any]:
    """What the brief check's calls cost: ``pages``, its pages, each priced
    at the brief check's model in its own stage, a call more for the share
    of them asked again after a reply whose quote is not found, at the
    prior."""
    asked_again = with_asked_again(
        pages, ASKED_AGAIN_PRIOR,
        f"{ASKED_AGAIN_PRIOR:.0%} of the prompts sent again after a reply whose quote wasn't "
        "found, an assumption")
    return judging_estimate(asked_again, brief_check, token_priors=token_priors,
                            stage=BRIEF_CHECK_STAGE)
