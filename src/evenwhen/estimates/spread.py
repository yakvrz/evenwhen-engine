"""The spread of billed over projected on recorded passes, and the reserve it sets."""
from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from typing import Any

from evenwhen.core import contracts, token_prior_survey
from evenwhen.core.contracts import READABLE_CALL_RECORD_SCHEMAS
from evenwhen.core.logged_calls import logged_rows
from evenwhen.core.model_rates import UnpricedModelError, call_usd, rate_for_model
from evenwhen.core.stats import nearest_rank
from evenwhen.estimates.recorded_runs import is_the_packages

#: The fewest recorded passes of a stage its spread is measured over: with
#: fewer, the 90th percentile of billed over projected is one or two passes.
SPREAD_PASSES = 20

#: The share of the passes measured, in percent, that a stage's reserve
#: covers, the builtin survey's and a measured spread's alike.
SPREAD_PERCENTILE = token_prior_survey.SPREAD_PERCENTILE


def spreads(runs_root: Path, package: Mapping[str, Any],
             rows: Callable[[Path], Iterable[Mapping[str, Any]]]
             ) -> dict[str, dict[str, list[float]]]:
    """Billed over projected on every pass recorded beneath ``runs_root``, by
    stage: ``{"own": {stage: ratios}, "every": {stage: ratios}}``, ``own``
    the passes of ``package``'s runs (:func:`is_the_packages`). A pass is a line
    of a run's ``pass_estimates.jsonl``: each stage's projection and the routing
    session its calls were sent under; what the stage billed is what the
    run's call log of the stage records under that session, each call billed
    as ``cost`` bills it (:func:`call_usd`). A pass is counted once, by its
    session, wherever a copy of its run holds it; one whose calls billed
    nothing, as one stopped before its first call, or whose bill names a
    model no rate prices, measures nothing."""
    spread: dict[str, dict[str, list[float]]] = {"own": {}, "every": {}}
    seen: set[tuple[str, str]] = set()
    rates: dict[str, tuple[float, ...] | None] = {}
    for path in sorted(runs_root.rglob(contracts.PASS_ESTIMATES_FILE)):
        run_dir = path.parent
        projected: dict[str, dict[str, float]] = {}
        for line in logged_rows(path):
            stages = (line.get("stages")
                      if line.get("schema") == contracts.PASS_ESTIMATE_SCHEMA else None)
            for stage, priced in (stages.items() if isinstance(stages, Mapping) else ()):
                session = priced.get("routing_session") if isinstance(priced, Mapping) else None
                usd = priced.get("usd_projected") if isinstance(priced, Mapping) else None
                if (not isinstance(stage, str) or not isinstance(session, str) or not session
                        or isinstance(usd, bool) or not isinstance(usd, (int, float))
                        or not usd > 0 or (stage, session) in seen):
                    continue
                seen.add((stage, session))
                projected.setdefault(stage, {})[session] = float(usd)
        whose = "own" if is_the_packages(run_dir, package) else None
        for stage, by_session in projected.items():
            billed = _billed_by_session(run_dir / contracts.CALL_LOGS_DIR / f"{stage}.jsonl",
                                        set(by_session), rows, rates)
            for session, usd in by_session.items():
                if billed.get(session):
                    for which in ("every", whose):
                        if which is not None:
                            spread[which].setdefault(stage, []).append(billed[session] / usd)
    return spread


def _billed_by_session(log: Path, sessions: set[str],
                       rows: Callable[[Path], Iterable[Mapping[str, Any]]],
                       rates: dict[str, tuple[float, ...] | None]) -> dict[str, float]:
    """What the calls ``log`` holds under each of ``sessions`` billed, as
    ``cost`` bills them; a session one of whose calls cannot be billed, its
    model priced by no rate, is left out."""
    billed: dict[str, float] = {}
    unbilled: set[str] = set()
    if not log.is_file():
        return billed
    for row in rows(log):
        session, model = row.get("routing_session"), row.get("model")
        if session not in sessions or row.get("schema") not in READABLE_CALL_RECORD_SCHEMAS:
            continue
        if isinstance(model, str) and model and model not in rates:
            try:
                rates[model] = rate_for_model(model)[1]
            except UnpricedModelError:
                rates[model] = None
        usd = call_usd(row, rates.get(model) if isinstance(model, str) else None)
        if usd is None:
            unbilled.add(session)
            continue
        billed[session] = billed.get(session, 0.0) + usd
    return {session: usd for session, usd in billed.items() if session not in unbilled}


def spread_multiplier(token_priors: Mapping[str, Any] | None, stage: str
                      ) -> tuple[float, str]:
    """What a stage's projection is raised by to the figure the grant gate
    reserves, ``usd_reserved``, and what it stands on: the
    :data:`SPREAD_PERCENTILE` th percentile of billed over projected
    (``stats.nearest_rank``), measured on this package's recorded passes of
    the stage where at least :data:`SPREAD_PASSES` are recorded, else on
    every package's where at least as many are, else the builtin survey's
    (``token_prior_survey.spread_multipliers``); a judging stage the survey did not
    measure takes the largest multiplier of the judging stages it did. Never below one: the
    reserve is never below the projection. The simulated user's model is sent a session for
    each attempt, so its passes aren't recorded, and it always takes the survey's.
    ``token_priors`` is :func:`~evenwhen.estimates.token_priors.resolve_token_priors`' return."""
    spread = (token_priors or {}).get("spread") or {}
    named = _STAGE_NAMED.get(stage, stage)
    for which, whose in (("own", "this package's"), ("every", "every package's")):
        ratios = (spread.get(which) or {}).get(stage) or []
        if len(ratios) >= SPREAD_PASSES:
            multiplier = max(1.0, nearest_rank(sorted(ratios), SPREAD_PERCENTILE))
            return multiplier, (f"the projection times {multiplier:.2f}: the {SPREAD_PERCENTILE}th "
                                f"percentile of billed/projected over {whose} {len(ratios)} "
                                f"recorded passes of {named}, and never below 1")
    builtin = token_prior_survey.spread_multipliers()
    passes, runs = token_prior_survey.spread_support().get(stage, (0, 0))
    if stage in builtin:
        multiplier = max(1.0, builtin[stage])
        return multiplier, (f"the projection times {multiplier:.2f}: the {SPREAD_PERCENTILE}th "
                            f"percentile of billed/projected over the builtin survey's {passes} "
                            f"passes of {named} across {runs} runs"
                            + ("" if stage == contracts.COUNTERPART_STAGE else
                               f", used until {SPREAD_PASSES} passes are recorded"))
    judging = {one: value for one, value in builtin.items()
               if one != contracts.COUNTERPART_STAGE}
    largest = max(judging, key=judging.__getitem__)
    multiplier = max(1.0, builtin[largest])
    passes, runs = token_prior_survey.spread_support()[largest]
    return multiplier, (f"the projection times {multiplier:.2f}: nothing has measured {named} yet, "
                        f"so it uses the largest builtin multiplier of a judging stage, the "
                        f"{SPREAD_PERCENTILE}th "
                        f"percentile of billed/projected over the builtin survey's {passes} passes "
                        f"of {_STAGE_NAMED[largest]} across {runs} runs")


#: How a spread's basis names each stage.
_STAGE_NAMED = {contracts.JUDGE_STAGE: "the judge",
                contracts.BRIEF_CHECK_STAGE: "the brief check",
                contracts.HEARING_STAGE: "the audio judge",
                contracts.COUNTERPART_STAGE: "the simulated user's model"}
