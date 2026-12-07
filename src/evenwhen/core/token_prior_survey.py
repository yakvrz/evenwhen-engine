"""The measured spend survey the pre-spend estimate prices with.

Why this is data and not a paragraph. A token prior is a measurement, and a
measurement whose provenance lives in a prose comment cannot be re-derived,
re-weighted, or audited against the runs it came from — it can only be believed.
The rows are in ``token_prior_survey.json`` beside this module. Each token row
is one recorded run's own ``costs.json`` ``token_intensity`` section,
transcribed verbatim: the run's durable id (``ls`` resolves it to a directory),
the pricing class, the call count, and the three per-call token averages. The
constants the estimator uses are derived from these rows by the functions
below, so the derivation is the code and the citation is the data.
``scripts/survey-rows.py <run>`` adds a run's token and episode rows to the
file.

The weighting is call-count-weighted, the same weighting ``runs.cost_report``
uses for a run's own totals and ``estimates.token_priors.resolve_token_priors`` uses when a
working root's recorded runs sharpen the prior at estimate time: a larger run's
per-call intensity counts more. The two paths must weight identically or the
builtin and the self-updating measurement would state the same quantity
differently.

What the rows were measured on. Runs over packages spanning the size range, from
the ``init`` scaffold up to the airline, returns and retail agents, covering every stage.
The per-class call and run count is ``token_prior_support()``, and the estimate
prints it on every figure it projects (``estimates.token_priors.builtin_prior_basis``), so
the denominator travels with the number rather than being restated here.

What a prior is and is not. These are the best available basis for a projection,
not a prediction of the next run, and the package spread is the reason: a judge
call on a large package carries more than twice the cache-miss tokens of one on
a small package, so the call-count-weighted pooled prior sits between them and
is near neither. A large package's estimate
reads low against what it then bills and a small one's high, and the estimate says so
on every figure it prints
(``estimates.playing.PROJECTION_NOTE``). The count bounds an estimate carries are
structural guarantees; the USD figures ride these rows.

Two more measurements stand here in the same way, each a row per recorded
run or pass and derived by the functions beside it. What a provider's cache
served and wrote of the calls on a prefix first asked in their own pass, the
cold cache (``SURVEY_COLD_CACHE_ROWS``), prices a page on a prefix no
recorded call holds until a package's own calls measure it. What each
judging pass billed beside what the estimate projected for it, and what
the simulated user's model billed on runs that only played
(``SURVEY_SPREAD_ROWS``), sets how far the reserve stands above the
projection until enough of a package's passes, or every package's, are
recorded to measure it.
"""
from __future__ import annotations

import json
from importlib import resources

from evenwhen.core import contracts
from evenwhen.core.stats import nearest_rank


def _tables() -> dict[str, tuple[tuple, ...]]:
    """The survey's tables, each row a tuple, as ``token_prior_survey.json`` holds them."""
    text = resources.files(__package__).joinpath("token_prior_survey.json").read_text(
        encoding="utf-8")
    return {name: tuple(tuple(row) for row in rows) for name, rows in json.loads(text).items()}


_TABLES = _tables()

#: One row per (run, pricing class): the run's durable id, the class, the number
#: of calls the class logged, and its call-averaged (cache-miss, cache-hit,
#: output) token counts, verbatim from each run's recorded cost report. The
#: agent's turns are the operator's, never priced, so their class is absent.
#: Runs whose cost report is incomplete (judge calls with no call log) are
#: excluded — their per-call averages are over an unknown fraction of the
#: stage.
SURVEY_TOKEN_ROWS: tuple[tuple[str, str, int, float, float, float], ...] = _TABLES["token_rows"]

#: One row per run that played its episodes into its own directory: the run's
#: durable id, the episodes it played, the calls of the model that played the
#: counterpart and the agent's turns, the turn limit it ran under — the
#: agent's turns and the counterpart's together — and whether the agent's call log covers every
#: episode it played.
#:
#: That last column is the inclusion gate, and it is not bookkeeping. A
#: directory that accumulated episodes across several runs holds all of
#: them in ``episodes.jsonl`` while its call log holds only the calls that
#: landed there, so calls-per-episode computed over it divides real calls
#: by episodes whose calls are somewhere else — a ratio biased low by
#: exactly the runs it cannot see. Rows that fail the gate stay in the table
#: (the measurement happened) and out of the derivation.
SURVEY_EPISODE_ROWS: tuple[tuple[str, int, int, int, int, bool], ...] = _TABLES["episode_rows"]


def _weighted(rows) -> dict[str, tuple[float, float, float]]:
    acc: dict[str, list[float]] = {}
    for _run, cls, calls, miss, hit, out in rows:
        if calls <= 0:
            continue
        a = acc.setdefault(cls, [0.0, 0.0, 0.0, 0.0])
        a[0] += calls * miss
        a[1] += calls * hit
        a[2] += calls * out
        a[3] += calls
    return {cls: (round(a[0] / a[3], 1), round(a[1] / a[3], 1), round(a[2] / a[3], 1))
            for cls, a in acc.items() if a[3] > 0}


def token_priors() -> dict[str, tuple[float, float, float]]:
    """Call-count-weighted (cache-miss, cache-hit, output) tokens per call, per
    pricing class, over every surveyed run."""
    return _weighted(SURVEY_TOKEN_ROWS)


def token_prior_support() -> dict[str, tuple[int, int]]:
    """``{class: (calls, runs)}`` behind each prior above — the sample the figure
    rests on, so a thin class is legible as thin rather than as precise."""
    calls: dict[str, int] = {}
    runs: dict[str, set[str]] = {}
    for run, cls, n, _miss, _hit, _out in SURVEY_TOKEN_ROWS:
        calls[cls] = calls.get(cls, 0) + n
        runs.setdefault(cls, set()).add(run)
    return {cls: (n, len(runs[cls])) for cls, n in calls.items()}


def _included():
    return [row for row in SURVEY_EPISODE_ROWS if row[5]]


def calls_per_episode() -> dict[str, float]:
    """The counterpart's model's calls and the agent's turns per episode,
    pooled over the runs whose call log covers every episode they played.
    Converts a known pre-spend episode count into a call count for the agent
    or the counterpart, whose call count otherwise depends on how long each
    episode runs."""
    rows = _included()
    episodes = sum(row[1] for row in rows)
    if not episodes:
        return {}
    return {contracts.COUNTERPART_STAGE: round(sum(r[2] for r in rows) / episodes, 4),
            contracts.AGENT_STAGE: round(sum(r[3] for r in rows) / episodes, 4)}


def calls_per_episode_support() -> tuple[int, int]:
    """``(episodes, runs)`` behind the ratios above."""
    rows = _included()
    return sum(row[1] for row in rows), len(rows)


def baseline_max_turns() -> float:
    """The turn limit the calls-per-episode ratios were measured under,
    episode-weighted. A prompt's length is scaled by ``max_turns / this``
    (``estimates.token_priors.longer_by``), so this must be the surveyed limit and not a run
    number, or a run at the surveyed limit would be scaled against nothing it
    was measured at."""
    rows = _included()
    episodes = sum(row[1] for row in rows)
    if not episodes:
        return 1.0
    return round(sum(row[1] * row[4] for row in rows) / episodes, 4)


#: One row per (run, judging stage): the run's durable id, the stage, the
#: calls of the stage on a prefix first asked in their own pass, and what
#: those calls' prompts held, in tokens: served from the cache, written to
#: it, and in all, as ``model_rates.logged_tokens`` reads a call. The calls
#: are those of the run's passes judging a played run, each page judged by
#: the judge reasoning at high, the trial's left out.
SURVEY_COLD_CACHE_ROWS: tuple[tuple[str, str, int, int, int, int], ...] = _TABLES["cold_cache_rows"]


def cold_cache_shares() -> dict[str, tuple[float, float]]:
    """The share of the prompt a cache served and the share it wrote, by
    stage, on calls on a prefix first asked in their own pass, pooled over
    every surveyed run: each the tokens over the prompt tokens, so a longer
    prompt counts more, as the estimate measures a package's own cache
    shares."""
    acc: dict[str, list[int]] = {}
    for _run, stage, _calls, hit, write, prompt in SURVEY_COLD_CACHE_ROWS:
        a = acc.setdefault(stage, [0, 0, 0])
        a[0] += hit
        a[1] += write
        a[2] += prompt
    return {stage: (round(a[0] / a[2], 3), round(a[1] / a[2], 3))
            for stage, a in acc.items() if a[2] > 0}


def cold_cache_support() -> dict[str, tuple[int, int]]:
    """``{stage: (calls, runs)}`` behind each cold cache share above."""
    calls: dict[str, int] = {}
    runs: dict[str, set[str]] = {}
    for run, stage, n, _hit, _write, _prompt in SURVEY_COLD_CACHE_ROWS:
        calls[stage] = calls.get(stage, 0) + n
        runs.setdefault(stage, set()).add(run)
    return {stage: (n, len(runs[stage])) for stage, n in calls.items()}


#: One row per pass, by stage: the run's durable id, the stage, the routing session the stage's
#: calls of the pass were sent under, the USD the estimate projected for them and the USD they
#: billed. The judge's are its passes, reasoning at high, on played runs of the returns and
#: retail desks under the current prompt layout, from whole passes to passes of one rule, each
#: priced as ``judge --estimate`` prices it with no run recorded before it, as on a package's
#: first pass, the smoke test included. The simulated user's model is sent a routing session
#: for each attempt at a conversation, so its rows are chat runs that only played, each named
#: by the budget reservation its playing was held under in the session's place, with the
#: projection the run's estimate recorded and what the reservation settled.
SURVEY_SPREAD_ROWS: tuple[tuple[str, str, str, float, float], ...] = _TABLES["spread_rows"]

#: The percentile of billed over projected a builtin multiplier is.
SPREAD_PERCENTILE = 90


def spread_multipliers() -> dict[str, float]:
    """By stage, the :data:`SPREAD_PERCENTILE` th percentile of billed over
    projected over every surveyed pass, as ``stats.nearest_rank`` takes it:
    what a projection is raised by so that a reserve covers that share of
    the passes."""
    ratios: dict[str, list[float]] = {}
    for _run, stage, _session, projected, billed in SURVEY_SPREAD_ROWS:
        if projected > 0:
            ratios.setdefault(stage, []).append(billed / projected)
    return {stage: round(nearest_rank(sorted(found), SPREAD_PERCENTILE), 2)
            for stage, found in ratios.items()}


def spread_support() -> dict[str, tuple[int, int]]:
    """``{stage: (passes, runs)}`` behind each multiplier above."""
    passes: dict[str, int] = {}
    runs: dict[str, set[str]] = {}
    for run, stage, _session, projected, _billed in SURVEY_SPREAD_ROWS:
        if projected > 0:
            passes[stage] = passes.get(stage, 0) + 1
            runs.setdefault(stage, set()).add(run)
    return {stage: (n, len(runs[stage])) for stage, n in passes.items()}
