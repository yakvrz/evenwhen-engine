"""What playing a run's conversations will cost, estimated before it starts."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from evenwhen.core import contracts, endings
from evenwhen.core.model_rates import highest_rate, price_call, price_calls, resolve_model_rates
from evenwhen.core.reasoning_effort import REASONING_ALLOWANCE_TOKENS
from evenwhen.core.report_format import counted
from evenwhen.estimates.spread import spread_multiplier
from evenwhen.estimates.token_priors import (
    CALLS_PER_EPISODE_BASIS,
    HISTORICAL_AVG_CALLS_PER_EPISODE,
    HISTORICAL_AVG_TOKENS_PER_CALL,
    charge_ratio,
    counterpart_call,
)
from evenwhen.evaluation.estimate_interface import PricedModel


def price_stage_calls(
    stage: str,
    calls: float,
    model: str,
    *,
    model_rates: Mapping[str, tuple[float, ...]] | None = None,
    token_priors: Mapping[str, tuple[float, ...]] | None = None,
    charged: float = 1.0,
) -> dict[str, Any]:
    """Project ``calls`` calls to ``stage`` at ``model``'s rate, using the stage's token
    prior as the token basis (never this run's real prompts). The prior is
    ``token_priors[stage]`` when given (``counterpart_call``'s, weighed against recorded
    runs), else the builtin ``HISTORICAL_AVG_TOKENS_PER_CALL`` survey constant.
    ``model_rates`` are explicit overrides, same precedence as ``resolve_model_rates``;
    ``charged`` scales the table's figure (:func:`charge_ratio`)."""
    if stage not in HISTORICAL_AVG_TOKENS_PER_CALL:
        raise ValueError(f"no historical token basis for stage {stage!r}")
    basis = (token_priors or {}).get(stage, HISTORICAL_AVG_TOKENS_PER_CALL[stage])
    return {"stage": stage, **price_calls(calls, basis, model, model_rates=model_rates,
                                           charged=charged)}


PROJECTION_NOTE = (
    "Projected from average tokens per call (the builtin survey, weighted against what recorded "
    "runs' call logs measured where available: see each figure's token_prior_basis), not this "
    "run's real prompts. A count named ``*_upper_bound`` is an upper bound from the run's "
    "structure, and a count named ``*_projected`` is an estimate. Every USD figure is a "
    "projection based on those averages, whatever bound its count has. The real figure can land "
    "well below or above the projection. Treat USD as a planning figure, never a cap."
)


def estimate_episodes_usd(
    episodes: int,
    *,
    counterpart: PricedModel,
    max_turns: int | None = None,
    model_rates: Mapping[str, tuple[float, ...]] | None = None,
    token_priors: Mapping[str, Any] | None = None,
    attempts: int = 1,
    replies: tuple[float, str] | None = None,
) -> dict[str, Any]:
    """Project the turns of the episodes a run plans: the counterpart's,
    priced at its model, ``counterpart``, and the agent's, counted
    (:func:`_agent_turns`). The counterpart's turns are Evenwhen's spend.

    ``replies`` is the simulated user's calls a conversation and what that rests on, as the
    package's recorded runs give them (:func:`_calls_a_conversation`).

    ``attempts`` is how many attempts the run may start at each episode. An
    episode is played again only after an attempt fails on Evenwhen's
    side, so the projection prices each episode once; ``usd_at_the_token_cap``
    prices every attempt, each call at the highest rate any route of the
    model bills (:func:`highest_rate`) and its reply at its token cap, the
    counterpart's reply budget and the reasoning allowance of its effort: the most the
    playing can come to at these priors, since nothing bounds a prompt.

    ``token_priors`` is ``resolve_token_priors``' return, the
    counterpart's tokens a call are ``counterpart_call``'s over it, and the
    table's figure is scaled by ``charge_ratio``'s over it at the route the
    counterpart's model is sent to.
    The playing's ``usd_reserved``, beside its ``usd_at_the_token_cap``, is
    the counterpart's projection raised by the
    spread of billed over projected (:func:`spread_multiplier`), which
    ``spread_basis`` states."""
    completion_token_cap = (counterpart.max_tokens
                            + REASONING_ALLOWANCE_TOKENS[counterpart.reasoning_effort])
    if attempts < 1:
        raise ValueError("attempts must be >= 1")
    tokens, prior_basis = counterpart_call(token_priors, max_turns, counterpart.reasoning_effort)
    charged, charged_basis = charge_ratio(
        ((token_priors or {}).get("measured") or {}).get(contracts.COUNTERPART_STAGE),
        counterpart.route_dialect)
    attempted = episodes * attempts
    surveyed = HISTORICAL_AVG_CALLS_PER_EPISODE[contracts.COUNTERPART_STAGE]
    an_episode, basis = replies if replies is not None else _calls_a_conversation(max_turns)
    calls = episodes * an_episode
    turns = calls * HISTORICAL_AVG_CALLS_PER_EPISODE[contracts.AGENT_STAGE] / surveyed
    priced = {
        **price_stage_calls(contracts.COUNTERPART_STAGE, calls, counterpart.model,
                            model_rates=model_rates,
                            token_priors={contracts.COUNTERPART_STAGE: tokens},
                            charged=charged),
        "token_prior_basis": f"{prior_basis}; priced at {charged_basis}",
        "note": PROJECTION_NOTE + f" Calls a conversation: {basis}.",
    }
    multiplier, spread_basis = spread_multiplier(token_priors, contracts.COUNTERPART_STAGE)
    return {
        "conversations": episodes,
        "attempts_per_episode": attempts,
        "attempted_episodes_upper_bound": attempted,
        "basis": _attempts_basis(episodes, attempts),
        contracts.COUNTERPART_STAGE: priced,
        f"{contracts.AGENT_STAGE}_informational": _agent_turns(turns),
        "usd": round(float(priced["usd"]), 6),
        "usd_at_the_token_cap": round(attempted * an_episode * price_call(
            highest_rate(counterpart.model,
                         resolve_model_rates(overrides=model_rates)[counterpart.model]),
            tokens[0], tokens[1], completion_token_cap, tokens[3]), 6),
        "usd_reserved": round(float(priced["usd"]) * multiplier, 6),
        "spread_basis": spread_basis,
    }

def _calls_a_conversation(max_turns: int | None) -> tuple[float, str]:
    """The simulated user's calls a conversation where the package's recorded runs give none,
    and what that rests on: ``HISTORICAL_AVG_CALLS_PER_EPISODE``, at most the replies
    ``max_turns`` allows (:func:`~evenwhen.core.endings.most_replies`). A lower limit caps a
    conversation and doesn't shorten one that ends sooner."""
    surveyed = HISTORICAL_AVG_CALLS_PER_EPISODE[contracts.COUNTERPART_STAGE]
    an_episode = (surveyed if max_turns is None
                  else min(surveyed, float(endings.most_replies(max_turns))))
    basis = CALLS_PER_EPISODE_BASIS + (
        f", at most the {endings.most_replies(max_turns)} replies --max-turns={max_turns} "
        "allows" if an_episode < surveyed else "")
    return an_episode, basis


def _agent_turns(turns: float) -> dict[str, Any]:
    """The agent's projected turns, counted in the survey's proportion to the simulated user's
    and never priced. The agent is the operator's deployment: its version name is not a
    provider/model contract and cannot establish a rate, token volume or billing arrangement, so
    its projected turns are counted separately, unmetered and outside the estimate. An operator
    paying for a development deployment must estimate its actual provider configuration
    separately before approving that spend. The environment the agent's tools reach is the
    operator's own the same way, and is not priced here."""
    return {
        "turns": round(turns, 1),
        "cost_status": "external_unmetered",
        "note": f"{CALLS_PER_EPISODE_BASIS}, in proportion to the simulated user's. This is a "
                "projected count of the agent's turns only. Its provider cost is unmetered "
                "and outside the Evenwhen estimate, and its label doesn't identify a priced "
                "model. Estimate and approve a development deployment's provider spend "
                "separately.",
    }



def _attempts_basis(episodes: int, attempts: int) -> str:
    """How the episodes are priced against the attempts the run may start,
    in the words the estimate prints beside the figures."""
    if attempts == 1:
        return f"{counted(episodes, 'conversation')}, each priced once"
    return (f"{counted(episodes, 'conversation')}, each priced once. A conversation that fails on "
            f"Evenwhen's side is played again from the start under a new ID, up to {attempts} "
            f"attempts each, and usd_at_the_token_cap prices all {episodes * attempts} attempted "
            "conversations")
