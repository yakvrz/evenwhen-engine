"""The estimate of a judging pass over a run already played, and the estimate a completed pass
records."""
from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from evenwhen.core.call_log import now_iso
from evenwhen.core.contracts import (
    BRIEF_CHECK_STAGE,
    HEARING_STAGE,
    JUDGE_STAGE,
    PASS_ESTIMATE_SCHEMA,
)
from evenwhen.estimates import recorded_runs, token_priors
from evenwhen.estimates.call import hearing_estimate
from evenwhen.estimates.ceiling import BRIEF_CHECK, HEARD, RULE, SECOND_PASS
from evenwhen.estimates.held_units import units
from evenwhen.estimates.judging import brief_checking_estimate, judging_estimate
from evenwhen.estimates.pages import (
    asked_again_share,
    briefs_of_a_pass,
    pages_of_a_pass,
    pages_put,
    prefixes,
    reading_pages,
    with_asked_again,
    with_the_trial,
    written_tokens,
)
from evenwhen.estimates.run_total import cost_usd
from evenwhen.estimates.second_pass import flags_kept, second_pass_estimate
from evenwhen.evaluation.estimate_interface import PRICED_IN_ONE_SESSION, PricedJudges, PricedModel
from evenwhen.evaluation.judge_interface import ConversationToJudge
from evenwhen.evaluation.judge_names import judge_name
from evenwhen.evaluation.judge_reply import BRIEF_LAYOUT_VERSIONS, protocol_layouts
from evenwhen.package.loaded import Package
from evenwhen.package.recorded import Recorded
from evenwhen.runs import artifacts as run_artifacts


def record_the_pass_estimate(record: Path, estimate: Mapping[str, Any],
                             sessions: Mapping[str, str]) -> None:
    """Append the pass's projections to ``pass_estimates.jsonl`` in the run's ``record`` once
    the pass has completed, its judging finished and its report written: each stage the
    estimate prices whose calls were sent under the routing session ``sessions`` names for it,
    its projection, ``usd_projected``, and the session, so a later
    estimate measures what the stage billed beside what it was projected at
    (``spread.spread_multiplier``). A pass stopped by its deadline,
    killed or failed records none: what it billed is not what a pass that
    asks its every page bills, and would pull the spread down. The
    projection of a run resumed holds the judging of the episodes it already
    played. The counterpart's calls are sent under a session of each attempt
    at an episode, drawn as it is played, so its projection is not
    recorded."""
    priced = estimate["estimate"]
    played = priced.get("played") or {}
    stages: dict[str, dict[str, Any]] = {}
    for block, stage in PRICED_IN_ONE_SESSION:
        session = sessions.get(stage)
        if session is None or not any(block in part for part in (priced, played)):
            continue
        usd = sum(float(part[block]["usd"]) for part in (priced, played) if block in part)
        stages[stage] = {"usd_projected": round(usd, 6), "routing_session": session}
    if not stages:
        return
    line = {"schema": PASS_ESTIMATE_SCHEMA, "recorded_at": now_iso(), "stages": stages}
    with (record / run_artifacts.PASS_ESTIMATES).open("a", encoding="utf-8") as held:
        held.write(json.dumps(line, sort_keys=True) + "\n")


def pass_estimate(package: Package, run_path: Path,
                  rows: Sequence[tuple[ConversationToJudge, Recorded]], judges: PricedJudges, *,
                  at_once: int, runs_root: Path | None, played: int, source: Path | None,
                  tried: bool = False) -> dict[str, Any]:
    """What judging a played run of ``played`` conversations costs, its record at
    ``run_path``: the pages the judge has not answered in it, those the rules of each
    conversation of ``rows``
    (:func:`~evenwhen.estimates.pages.recorded_rows`) put to it; where a brief check reads the
    briefs, its page for each judged episode whose page it has not answered there
    (:func:`briefs_of_a_pass`); where the audio judge is named, the
    pages of the requirements given ``RECORDING`` on the spoken episodes,
    asked of it in place of the judge, each sent with its recording
    (:func:`hearing_estimate`); and the trial's calls of each model where
    the pass asks anything (:func:`with_the_trial`), unless ``tried``, where
    another part of the same pass's estimate prices them.
    The second pass ``judges`` names is priced from what it assumes of every page the judge is
    put, answered or not, and counts in what the pass reserves (:func:`second_pass_estimate`).
    The calls of the package's runs recorded beneath ``runs_root``, None for none, measure the
    figures; a run carried from a recording's source is measured by the record of that source,
    ``source``, alone.
    ``judges`` names the judge and the brief check, and ``at_once`` how many calls the pass
    makes at a time. ``units`` is each unit the pass issues, sized
    (:func:`~evenwhen.estimates.held_units.units`)."""
    judge_model, effort = judges.judge.model, judges.judge.reasoning_effort
    brief_check, hearing, second_pass = judges.brief_check, judges.hearing, judges.second_pass
    judge = judge_name(judge_model, effort)
    runs = [source] if source is not None else recorded_runs.package_runs(runs_root,
                                                                        package.identity())
    priors = _token_priors(package, runs_root, source, judges)
    judged, every_page = pages_put(package, rows)
    heard_put = [one for one in every_page
                 if hearing is not None and one[1].recording and one[0].speech]
    put = (judged, [one for one in every_page
                    if not (hearing is not None and one[1].recording and one[0].speech)])
    pages = with_asked_again(
        pages_of_a_pass(run_path, put, judge=judge),
        *asked_again_share(runs, (judge_model, effort), JUDGE_STAGE))
    briefs = (briefs_of_a_pass(package, run_path, rows, brief_check=judge_name(
        brief_check.model, brief_check.reasoning_effort))
        if brief_check is not None else None)
    heard_pages_of_a_pass = None
    if heard_put and hearing is not None:
        hears = judge_name(hearing.model, hearing.reasoning_effort)
        heard_pages_of_a_pass = pages_of_a_pass(run_path, (judged, heard_put), judge=hears,
                                                stage=HEARING_STAGE)
    asks = not tried and (pages.calls > 0
                          or any(one is not None and one.calls > 0
                                 for one in (briefs, heard_pages_of_a_pass)))
    hearing_blocks = (_hearing_blocks(runs, heard_pages_of_a_pass, hearing, heard_put, asks,
                                      priors)
                      if heard_pages_of_a_pass is not None and hearing is not None else {})
    judging = judging_estimate(with_the_trial(pages, asks), judges.judge, token_priors=priors)
    brief_checking = (brief_checking_estimate(with_the_trial(briefs, asks), brief_check,
                                              token_priors=priors)
                      if briefs is not None else None)
    re_reading = (_second_pass_block(package, run_path, runs_root, runs, put[1],
                                     judges.judge, second_pass)
                  if second_pass is not None else None)
    issued = {RULE: pages.calls > 0,
              HEARD: heard_pages_of_a_pass is not None and heard_pages_of_a_pass.calls > 0,
              BRIEF_CHECK: briefs is not None and briefs.calls > 0,
              SECOND_PASS: re_reading is not None and (pages.calls > 0 or re_reading["calls"] > 0)}
    longest = max(one.longest for one in (pages, briefs, heard_pages_of_a_pass) if one is not None)
    recorded = [page.heard.seconds for _, _, page in heard_put if page.heard is not None]
    return {"estimate": {"conversations": played, "judging": judging,
                         **({"brief_checking": brief_checking}
                            if brief_checking is not None else {}),
                         **hearing_blocks,
                         **({"second_pass": re_reading} if re_reading is not None else {}),
                         **_wall_clock(at_once, judging, brief_checking,
                                       *hearing_blocks.values()),
                         "cost_usd": cost_usd(0.0, 0.0, 0.0, judging, brief_checking,
                                              *hearing_blocks.values(), re_reading),
                         "units": units(issued, prompt_tokens=longest,
                                        heard_seconds=max(recorded, default=0.0))}}


def _token_priors(package: Package, runs_root: Path | None, source: Path | None,
                  judges: PricedJudges) -> dict[str, Any]:
    """The tokens the judge's and the brief check's calls are priced at
    (:func:`~evenwhen.estimates.token_priors.resolve_token_priors`)."""
    judge_model = judges.judge.model
    brief_check_model = judges.brief_check.model if judges.brief_check is not None else None
    return token_priors.resolve_token_priors(
        runs_root, package=package.identity(), recorded=source,
        models={JUDGE_STAGE: judge_model,
                **({BRIEF_CHECK_STAGE: brief_check_model}
                   if brief_check_model is not None else {})},
        layouts={JUDGE_STAGE: protocol_layouts(),
                 BRIEF_CHECK_STAGE: (BRIEF_LAYOUT_VERSIONS,)},
        rows=reading_pages([(judge_model, judges.judge.reasoning_effort)]),
        prefixes=prefixes(package))


def _hearing_blocks(runs: list, heard_pages: Any, hearing: PricedModel, heard_put: list,
                    asks: bool, priors: Mapping[str, Any]) -> dict[str, Any]:
    """The audio judge's blocks of the estimate, its calls each priced at the recordings'
    average length (:func:`hearing_estimate`)."""
    seconds = [page.heard.seconds for _, _, page in heard_put if page.heard is not None]
    return hearing_estimate(
        runs, heard_pages, hearing,
        seconds=sum(seconds) / len(seconds) if seconds else 0.0, asks=asks,
        token_priors=priors)


def _second_pass_block(package: Package, run_path: Path, runs_root: Path | None, runs: list,
                       pages: list, judge_model: PricedModel,
                       second_pass: PricedModel) -> dict[str, Any]:
    """The second pass's block of the estimate, from the flags it would re-read among the
    judge's ``pages`` (:func:`second_pass_estimate`)."""
    judge = judge_name(judge_model.model, judge_model.reasoning_effort)
    flagged, unanswered = flags_kept(
        run_path, [page for _, _, page in pages], judge=judge,
        second_pass=judge_name(second_pass.model,
                               second_pass.reasoning_effort))
    return second_pass_estimate(
        second_pass, unanswered,
        sum(written_tokens(page) for _, _, page in pages) / len(pages) if pages else 0.0,
        package=package, runs_root=runs_root, runs=runs,
        judge=(judge_model.model, judge_model.reasoning_effort), flagged=flagged)


def _wall_clock(at_once: int, *stages: Mapping[str, Any] | None) -> dict[str, Any]:
    """How long a judging pass is likely to take, ``{"wall_clock": {"at_once",
    "seconds"}}``: each stage's calls at the seconds a call its recorded calls
    took, shared among the ``at_once`` the pool asks at a time. Nothing where
    a stage's calls have measured no seconds, since a figure resting on no
    recorded call would be a guess."""
    priced = [stage for stage in stages if stage is not None and stage["calls"]]
    if not priced or any(stage.get("seconds_a_call") is None for stage in priced):
        return {}
    busy = sum(stage["calls"] * stage["seconds_a_call"] for stage in priced)
    return {"wall_clock": {"at_once": at_once, "seconds": round(busy / at_once)}}
