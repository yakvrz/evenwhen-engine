"""The token priors an estimate prices calls at: the builtin survey's, weighed against what
recorded runs' call logs measured."""
from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

from evenwhen.core import contracts, token_prior_survey
from evenwhen.core.contracts import NO_REASONING
from evenwhen.core.logged_calls import logged_rows
from evenwhen.core.model_rates import UnpricedModelError, rate_for_model
from evenwhen.core.route_dialects import OPENROUTER
from evenwhen.estimates.call_pools import Pool
from evenwhen.estimates.recorded_runs import page_opening, recorded_calls
from evenwhen.estimates.spread import spreads

# A pre-spend estimate cannot know a stage's real per-call prompt — how much lands in the
# cached prefix, how long the output — that depends on the package and is unknowable
# before generation. These are the best available prior, and they are derived, never typed:
# ``token_prior_survey`` carries one row per (recorded run, pricing class) transcribed from
# that run's own cost report, and the weighting lives there beside the rows. A figure here
# is therefore re-derivable from the runs it came from, and a new recorded run changes it by
# adding a row rather than by someone remembering to edit a literal.
#
# Still a prior, not this run's prompts: per-call intensity varies substantially between runs
# of one package, and every figure derived from it says so (see each ``estimate_*``
# function's ``note``) rather than presenting false precision.
_SURVEY_TOKEN_PRIORS = token_prior_survey.token_priors()

HISTORICAL_AVG_TOKENS_PER_CALL: dict[str, tuple[float, float, float]] = {
    contracts.COUNTERPART_STAGE: _SURVEY_TOKEN_PRIORS[contracts.COUNTERPART_STAGE],
    # The judge, whose calls are the run's dominant judging cost.
    contracts.JUDGE_STAGE: _SURVEY_TOKEN_PRIORS[contracts.JUDGE_STAGE],
}

# Historical average calls per episode, the agent's and the counterpart's, derived from
# the same survey — converts a known pre-spend episode count into a call count for each,
# which otherwise depends on how long each episode runs (unknowable before it is played).
# The agent's turns are kept for an informational count only; they are never priced (see
# ``estimate_episodes_usd``'s docstring).
_SURVEY_CALLS_PER_EPISODE = token_prior_survey.calls_per_episode()

HISTORICAL_AVG_CALLS_PER_EPISODE: dict[str, float] = {
    contracts.COUNTERPART_STAGE: _SURVEY_CALLS_PER_EPISODE[contracts.COUNTERPART_STAGE],
    contracts.AGENT_STAGE: _SURVEY_CALLS_PER_EPISODE[contracts.AGENT_STAGE],
}

# The turn limit the surveyed runs ran under, which a prompt's length is scaled against
# (:func:`longer_by`).
HISTORICAL_BASELINE_MAX_TURNS = token_prior_survey.baseline_max_turns()

# What the two ratios above rest on, stated wherever they are used. A calls-per-episode
# figure with no denominator reads like a property of the pipeline; it is a pooled
# measurement over a countable number of recorded episodes, and the operator approving
# a projection built on it should see how many.
_EPISODES_SURVEYED, _RUNS_SURVEYED = token_prior_survey.calls_per_episode_support()
CALLS_PER_EPISODE_BASIS = (
    f"calls per conversation from the builtin survey, pooled over {_EPISODES_SURVEYED} recorded "
    f"conversations across {_RUNS_SURVEYED} runs"
)

#: How much a prior weighs against what recorded runs measured, counted in
#: calls: a figure the runs measured over ``n`` calls is priced at
#: ``(n * measured + PRIOR_WEIGHT_CALLS * prior) / (n + PRIOR_WEIGHT_CALLS)``.
#: A thin sample moves the figure in proportion to its size, and the basis
#: states that size. A role's calls in one package carry much the same
#: material each time, and their tokens vary by about a quarter from call to
#: call, so ten of them place the mean within about a tenth: past ten, what
#: was measured counts for more than the prior.
PRIOR_WEIGHT_CALLS = 10


def blended(measured: float, calls: int, prior: float) -> float:
    """A figure measured over ``calls`` calls, weighed against its prior as
    :data:`PRIOR_WEIGHT_CALLS` calls."""
    return (calls * measured + PRIOR_WEIGHT_CALLS * prior) / (calls + PRIOR_WEIGHT_CALLS)


def longer_by(max_turns: int | None, measured_under: float) -> float:
    """How much longer a call's prompt runs under ``max_turns`` than under the
    limit it was measured under: in proportion to the limit, and never
    shorter. A prompt holds the conversation so far, which a higher limit lets
    run longer; a lower one is not proven to cut it short."""
    if not max_turns or measured_under <= 0:
        return 1.0
    return max(1.0, max_turns / measured_under)


def builtin_prior_basis(pricing_class: str) -> str:
    """How a builtin prior states what it rests on — the one spelling, so a
    caller that resolved priors and one that did not describe the same figure
    identically. A class the survey never measured says so outright rather than
    borrowing the survey's credit."""
    support = token_prior_survey.token_prior_support().get(pricing_class)
    if not support:
        return "builtin prior (no recorded calls in the survey)"
    calls, runs = support
    return f"builtin prior (survey: {calls} calls across {runs} runs)"


def resolve_token_priors(runs_root: Path | None, *,
                         package: Mapping[str, Any],
                         models: Mapping[str, str],
                         layouts: Mapping[str, Sequence[Sequence[str]]] = {},
                         rows: Callable[[Path], Iterable[Mapping[str, Any]]] = logged_rows,
                         prefixes: Mapping[str, tuple[str, str]] = {},
                         recorded: Path | None = None
                         ) -> dict[str, Any]:
    """What the call logs of recorded runs measured, for an estimate to weigh
    against its priors: ``{"measured": {role: {"own": ..., "others": ...}},
    "prefixes": {model: prefixes}, "spread": {"own": {stage: ratios},
    "every": {stage: ratios}}}``.

    The recorded runs are every run beneath ``runs_root``, the folder of recorded runs, None
    for none, wherever it is kept there; a run is
    ``package``'s, the package's identity, where a package it records was
    at its directory or had its fingerprint
    (:func:`~evenwhen.estimates.recorded_runs.is_the_packages`). ``own`` is what this package's runs
    measured of the role at the model ``models`` names for it — the only measurement that may bring
    a figure below its prior, since a call's tokens are the package's prompts and the
    model's tokenizer and replies. ``others`` is every other package's and
    every other model's calls of the role, pooled, which may only raise a
    figure that the prompts set.
    ``this_model`` is the other packages' calls of the role at that model,
    which may only raise a figure that the model sets: what the provider
    charged, and what it reasoned. Each is ``{"calls", "runs",
    "turns", "prompt", "out", "hit_share", "write_share", "charged": (ratio,
    calls)}``, ``turns`` the lowest turn limit the runs played under, or None
    where no run logged the role; ``hit_share`` and ``write_share`` what a
    cache served and wrote of the calls on a prefix asked before their own
    pass (:func:`_cold_calls`), ``write_share`` the share of the prompt the
    calls that reported their cache writes wrote, or None where none did; and
    ``charged`` what the provider charged the calls whose logs hold a charge,
    as a ratio of what the rate table bills them, or None where none do.

    ``layouts`` names, for a role whose prompt text is versioned, the
    versions asked in each layout of it, the layout it is priced in first
    with its current version first, then the earlier layouts, the latest
    first; each of its ``own`` and ``others`` then also holds ``"layout"``,
    what the calls asked in that layout measured (:meth:`Pool.in_layout`).
    The layout decides what a provider's cache serves and what a reply runs
    to, so a call asked in an earlier layout measures those figures only
    where no call in the layout priced in did, and never the prompt.

    ``prefixes`` holds, for each model ``models`` names, the prefix of
    every recorded call at that model: the one its row names, or, for a row
    that names none, the one of the package's ``prefixes``, ``{fingerprint:
    (system, opening)}``, its page begins with
    (:func:`~evenwhen.estimates.recorded_runs._prefix_held`). A package's pages can have only those,
    so the set is exact for the package's pages whichever record a call was kept in, and a page on
    any prefix it does not hold finds its provider's cache cold. ``spread`` is what billed over
    projected came to on the passes recorded beneath the runs root, by
    stage: this package's, and every package's (:func:`spreads`).

    ``rows`` reads a call log's rows, as :func:`logged_rows` does.

    ``recorded``, a run carried from a recording's source (`evaluation/carried.py`),
    is read in the runs root's place, and every call it holds is this
    package's own, whatever package it records: those calls were asked on
    these conversations, so they measure these pages. ``seconds`` beside each
    figure is the mean of what the calls took, by their ``latency_ms``."""
    runs_root = recorded or runs_root
    pools: dict[str, dict[str, Pool]] = {}
    held: dict[str, set[str]] = {model: set() for model in models.values()}
    spread: dict[str, dict[str, list[float]]] = {"own": {}, "every": {}}
    if runs_root is not None:
        openings = {fingerprint: page_opening(system, opening)
                    for fingerprint, (system, opening) in prefixes.items()}
        calls = list(recorded_calls(runs_root, package, rows, openings,
                                     set(models.values()), own=recorded is not None))
        pools = _pooled(calls, models, held)
        spread = spreads(runs_root, package, rows)
    return {"measured": {stage: {which: {**pool.measured(),
                                         **({"layout": pool.in_layout(layouts[stage])}
                                            if stage in layouts else {})}
                                 for which, pool in by.items()}
                         for stage, by in pools.items()},
            "prefixes": {model: frozenset(found) for model, found in held.items()},
            "spread": spread}


def _pooled(calls: Sequence[tuple[bool, Any, Any, Mapping[str, Any]]], models: Mapping[str, str],
            held: dict[str, set[str]]) -> dict[str, dict[str, Pool]]:
    """The recorded ``calls`` pooled by stage: ``own``, this package's at the model ``models``
    names for the stage, ``others``, every other call, and ``this_model``, the other packages'
    at that model; each prefix a call at a model ``held`` names is added to that model's set."""
    pools: dict[str, dict[str, Pool]] = {}
    rates: dict[str, tuple[float, ...] | None] = {}
    cold = _cold_calls(row for _, _, _, row in calls)
    for at, (own, run, turns, row) in enumerate(calls):
        stage = row["stage"]
        at_the_model = row["model"] == models.get(stage)
        which = "own" if own and at_the_model else "others"
        if row["model"] not in rates:
            try:
                rates[row["model"]] = rate_for_model(row["model"])[1]
            except UnpricedModelError:
                rates[row["model"]] = None
        pools.setdefault(stage, {}).setdefault(which, Pool()).add(
            run, turns, row, rates[row["model"]], at in cold)
        if which == "others" and at_the_model:
            pools[stage].setdefault("this_model", Pool()).add(
                run, turns, row, rates[row["model"]], at in cold)
        prefix = row.get("prefix_sha256") or row.get("prefix_held")
        if row["model"] in held and isinstance(prefix, str) and prefix:
            held[row["model"]].add(prefix)
    return pools


def _moment(stamp: Any) -> datetime | None:
    """When a call was recorded, as its row's ``recorded_at`` states it;
    None where it states no moment."""
    if not isinstance(stamp, str):
        return None
    try:
        moment = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo is not None else None


def _cold_calls(rows: Iterable[Mapping[str, Any]]) -> set[int]:
    """The places among ``rows`` of the calls on a prefix first asked in
    their own pass: a call is cold where the first recorded call on its
    prefix, at its model, was sent under its own routing session, since
    no earlier pass can have left the prefix in a provider's cache. A call
    that names no prefix, no session or no moment it was recorded at is
    warm: nothing shows its pass asked the prefix first."""
    held = list(rows)
    first: dict[tuple[Any, str], tuple[datetime, Any]] = {}
    for row in held:
        prefix, moment = row.get("prefix_sha256"), _moment(row.get("recorded_at"))
        if not isinstance(prefix, str) or not prefix or moment is None:
            continue
        key = (row.get("model"), prefix)
        if key not in first or moment < first[key][0]:
            first[key] = (moment, row.get("routing_session"))
    cold: set[int] = set()
    for at, row in enumerate(held):
        session = row.get("routing_session")
        found = first.get((row.get("model"), row.get("prefix_sha256")))
        if (isinstance(session, str) and session and found is not None
                and found[1] == session):
            cold.add(at)
    return cold


#: The least share of the rate table's figure a role's calls are priced at,
#: however little the provider charged the calls measured. The grant gate
#: reserves from the projection, and a run of calls charged next to nothing — a free
#: tier, a promotion, a cache that served almost every prompt — says little
#: about what the next run is charged, so no run of charges scales a figure
#: below this.
CHARGE_SHARE_FLOOR = 0.1


def charge_ratio(measured: Mapping[str, Any] | None, route_dialect: str) -> tuple[float, str]:
    """What the rate table's figure for a role's calls on a route that speaks
    ``route_dialect`` is scaled by, and what it stands on. ``measured`` is the
    role's ``{"own", "this_model"}`` from :func:`resolve_token_priors`.

    A charge is recorded only on a route that speaks OpenRouter's dialect, so
    the shares measured are OpenRouter's, and a role sent to any other route
    is priced at the table. On OpenRouter: one — the table — until the charges on this
    package's calls at this model say otherwise: the share of the table's
    figure they were charged, weighed against the table as
    :data:`PRIOR_WEIGHT_CALLS` calls and never below
    :data:`CHARGE_SHARE_FLOOR`, is the only measurement that may bring the
    figure below the table. The share other packages' calls at this model
    were charged may only raise it; another model's charges say nothing of
    this one's. A charge measured in one layout
    (:meth:`Pool.in_layout`) names the versions its calls were asked
    under."""
    if route_dialect != OPENROUTER:
        return 1.0, "the rate table's figure: this route doesn't report a charge to measure"
    own, elsewhere = (measured or {}).get("own"), (measured or {}).get("this_model")
    ratio = 1.0
    said = "the rate table's figure"
    if own and own.get("charged"):
        share, calls, *versions = own["charged"]
        ratio = max(CHARGE_SHARE_FLOOR, blended(share, calls, 1.0))
        said = (f"{ratio:.2f} of the rate table's figure: OpenRouter charged this package's "
                f"{calls} calls at this model{asked_under(*versions)} {share:.2f} of the table's "
                f"price, weighted against the table as {PRIOR_WEIGHT_CALLS} calls, and never below "
                f"{CHARGE_SHARE_FLOOR}")
    if elsewhere and elsewhere.get("charged") and elsewhere["charged"][0] > ratio:
        share, calls, *versions = elsewhere["charged"]
        ratio = share
        said += (f", raised to {share:.2f}, the share charged on {calls} calls of other packages "
                 f"at this model{asked_under(*versions)}")
    return ratio, said


def asked_under(versions: Sequence[str] = ()) -> str:
    """How a figure names the versions of the prompt text the calls it
    stands on were asked under: nothing where it names none."""
    return f" under {' and '.join(versions)}" if versions else ""


def counterpart_call(token_priors: Mapping[str, Any] | None,
                     max_turns: int | None, effort: str = NO_REASONING
                     ) -> tuple[tuple[float, float, float, float], str]:
    """The counterpart's model's tokens a call — cache miss, cache hit, reply
    and cache write — and what they stand on.

    The builtin survey's, every prompt token priced as written to the cache,
    the most a prompt token bills where the cache is not measured, since
    caching is the model's and the survey pooled every model; weighed against
    what this package's runs measured at this model, whose cache hits and
    writes are then this model's own; and raised to what every other package
    or model measured where that is more. Every prompt is taken longer in
    proportion to ``max_turns`` against the limit it was measured under
    (:func:`longer_by`). A reply's measured tokens hold what its call
    reasoned, and the survey's calls reasoned at none: the basis says so
    where the model reasons at ``effort``."""
    stage = contracts.COUNTERPART_STAGE
    miss, hit, out = HISTORICAL_AVG_TOKENS_PER_CALL[stage]
    prompt = (miss + hit) * longer_by(max_turns, HISTORICAL_BASELINE_MAX_TURNS)
    hit_share = 0.0
    write_share: float | None = None
    said = (f"the {builtin_prior_basis(stage)}, with every prompt token priced as a cache write")
    measured = ((token_priors or {}).get("measured") or {}).get(stage) or {}
    own, others = measured.get("own"), measured.get("others")
    if own:
        prompt = blended(own["prompt"] * longer_by(max_turns, own["turns"]), own["calls"],
                         prompt)
        out = blended(own["out"], own["calls"], out)
        hit_share = own["hit_share"]
        write_share = own.get("write_share")
        written = (f", {write_share:.0%} written to it" if write_share is not None
                   else ", the rest priced as written to it")
        said = (f"measured on this package at this model ({own['calls']} calls across "
                f"{own['runs']} runs, {hit_share:.0%} of the prompt a cache hit{written}), "
                f"weighted as {PRIOR_WEIGHT_CALLS} calls against {said}")
    if others:
        floor = others["prompt"] * longer_by(max_turns, others["turns"])
        if floor > prompt or others["out"] > out:
            said += (f", and raised to what {others['calls']} calls of other packages or "
                     "models measured")
        prompt, out = max(prompt, floor), max(out, others["out"])
    if max_turns and max_turns > HISTORICAL_BASELINE_MAX_TURNS:
        said += f"; prompts scaled up in proportion to --max-turns={max_turns}"
    if effort != NO_REASONING:
        said += (f"; the survey's calls used no reasoning, so reasoning at {effort} is priced only "
                 "as far as measured calls' replies include it")
    unserved = prompt * (1.0 - hit_share)
    write = unserved if write_share is None else min(unserved, prompt * write_share)
    return (unserved - write, prompt * hit_share, out, write), said
