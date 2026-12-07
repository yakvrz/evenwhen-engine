"""The estimate of a run before it is paid for: playing, judging, the brief
check, the audio judge and the second pass, priced together."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from evenwhen.core.contracts import (
    BRIEF_CHECK_STAGE,
    COUNTERPART_STAGE,
    JUDGE_STAGE,
)
from evenwhen.core.pricing import Rates
from evenwhen.episodes import MAX_ATTEMPTS
from evenwhen.estimates import recorded_runs, token_priors
from evenwhen.estimates.call import (
    call_length,
    heard_pages,
    hearing_estimate,
    sessions_estimate,
    transcribing_estimate,
)
from evenwhen.estimates.ceiling import BRIEF_CHECK, CALL, HEARD, REPLY, RULE, SECOND_PASS
from evenwhen.estimates.chat import likely_replies
from evenwhen.estimates.held_units import units
from evenwhen.estimates.judging import brief_checking_estimate, judging_estimate
from evenwhen.estimates.pages import (
    asked_again_share,
    briefs_of_a_run,
    pages_of_a_run,
    prefixes,
    reading_pages,
    with_asked_again,
    with_the_measured_length,
    with_the_trial,
)
from evenwhen.estimates.playing import estimate_episodes_usd
from evenwhen.estimates.price import price_of_a_run, with_models
from evenwhen.estimates.second_pass import second_pass_estimate
from evenwhen.evaluation.estimate_interface import PricedJudges, PricedModel, SyntheticConversation
from evenwhen.evaluation.judge_reply import BRIEF_LAYOUT_VERSIONS, protocol_layouts
from evenwhen.package.loaded import Package


def run_estimate(package: Package, *, scenarios: Sequence[str], counterpart: PricedModel,
                 judges: PricedJudges, limits: tuple[int, float],
                 synthetic: Sequence[SyntheticConversation], runs_root: Path | None,
                 rates: Rates, transcriber: str | None = None) -> dict[str, Any]:
    """Price a run of one episode of each of ``scenarios`` before it is paid
    for: the counterpart's turns, as ``playing.estimate_episodes_usd``
    counts and prices them, the agent's counted and never priced, the judge's
    pages, where ``judges`` name a judge, and the brief check's, where they name one.
    A spoken run, which names its ``transcriber``, prices the counterpart's
    sessions in the turns' place (:func:`sessions_estimate`) and the
    transcriber (:func:`transcribing_estimate`), and the pages of the
    requirements given ``RECORDING``, which the audio judge
    is asked in the judge's place (:func:`heard_pages`),
    each sent with a recording as long as a call is taken to last
    (:func:`~evenwhen.estimates.call.call_seconds`, :func:`~evenwhen.estimates.call.audio_tokens`),
    the likely figure and the reserve never assuming every call lasts the time limit of
    ``limits``, ``(max_turns, max_call_seconds)``, which bounds a spoken episode and the
    ceiling prices. A spoken run's pages are counted on the dry run's ``synthetic`` episodes,
    the spoken ones, and a text run's on those of ``max_turns`` turns (:func:`pages_of_a_run`).
    A second pass is priced from what it assumes of the judge's pages
    (:func:`second_pass_estimate`), and counts in what the run reserves. Each model is priced
    at the route it is sent to. A turn of the counterpart's stops at its token cap, its reply
    budget and the reasoning allowance of its effort, as a judging model's call does. The
    customer's price is Evenwhen's fee at ``rates``
    (:func:`~evenwhen.estimates.price.price_of_a_run`) and the models' likely cost beside it,
    with ``units``, each unit the run issues, sized (:func:`~evenwhen.estimates.held_units.units`):
    a prompt at the longest page the judge would be put."""
    episodes = len(scenarios)
    judge = judges.judge
    max_turns, max_call_seconds = limits
    spoken = transcriber is not None and package.speaks is not None
    runs = recorded_runs.package_runs(runs_root, package.identity())
    priors = _token_priors(package, runs_root, None if spoken else counterpart.model, judges)
    transcribing = None
    length = call_length(runs, max_call_seconds) if spoken else None
    replies = None if length is not None else likely_replies(runs, max_turns)
    if length is not None:
        playing, transcribing = _spoken_playing(episodes, counterpart.model, transcriber, length,
                                                max_call_seconds)
    else:
        playing = estimate_episodes_usd(
            episodes, counterpart=counterpart, max_turns=max_turns, token_priors=priors,
            attempts=MAX_ATTEMPTS, replies=replies)
    transcribing_block = {"transcribing": transcribing} if transcribing is not None else {}
    pages = pages_of_a_run(package, scenarios=scenarios, synthetic=synthetic,
                           max_turns=None if spoken else max_turns, runs_root=runs_root,
                           judge=(judge.model or "", judge.reasoning_effort),
                           replies=None if replies is None else replies[0])
    price = price_of_a_run(package, pages, rates, conversations=episodes, spoken=spoken,
                           max_turns=max_turns, max_call_seconds=max_call_seconds,
                           replies=(0.0 if spoken else float(playing[COUNTERPART_STAGE]["calls"])),
                           seconds=None if length is None else length.likely)
    played = {CALL: spoken, REPLY: not spoken}
    call_seconds = int(price["upper_bound"].get("seconds_a_conversation", 0))
    if judge.model is None:
        priced = cost_usd(float(playing.pop("usd")), float(playing["usd_at_the_token_cap"]),
                          float(playing["usd_reserved"]), transcribing)
        price = {**with_models(price, priced["usd_projected"], priced["usd_reserved"]),
                 "units": units(played, prompt_tokens=pages.longest, call_seconds=call_seconds)}
        return {"estimate": {"price": price, "conversations": episodes, "playing": playing,
                             **transcribing_block, "cost_usd": priced}}
    judging, brief_checking, hearing_blocks, re_reading, judged = _judged(
        package, pages, episodes, runs=runs, priors=priors, length=length, runs_root=runs_root,
        judges=judges)
    priced = cost_usd(float(playing.pop("usd")), float(playing["usd_at_the_token_cap"]),
                      float(playing["usd_reserved"]),
                      judging, brief_checking, transcribing, *hearing_blocks.values(),
                      re_reading)
    price = {**with_models(price, priced["usd_projected"], priced["usd_reserved"]),
             "units": units({**played, **judged}, prompt_tokens=pages.longest,
                            call_seconds=call_seconds, heard_seconds=call_seconds)}
    return {"estimate": {"price": price, "conversations": episodes, "playing": playing,
                         **transcribing_block, "judging": judging,
                         **({"brief_checking": brief_checking}
                            if brief_checking is not None else {}),
                         **hearing_blocks,
                         **({"second_pass": re_reading} if re_reading is not None else {}),
                         "cost_usd": priced}}


def _token_priors(package: Package, runs_root: Path | None, counterpart_model: str | None,
                  judges: PricedJudges) -> dict[str, Any]:
    """What the package's recorded runs measured of the stages a run calls a model in
    (:func:`~evenwhen.estimates.token_priors.resolve_token_priors`): the counterpart's, None
    on a spoken run, the judge's and the brief check's, where the run names them."""
    judge_model, judge_reasoning_effort = judges.judge.model, judges.judge.reasoning_effort
    brief_check = judges.brief_check
    return token_priors.resolve_token_priors(runs_root, package=package.identity(), models={
        **({COUNTERPART_STAGE: counterpart_model} if counterpart_model is not None else {}),
        **({JUDGE_STAGE: judge_model} if judge_model is not None else {}),
        **({BRIEF_CHECK_STAGE: brief_check.model} if brief_check is not None else {})},
        layouts={JUDGE_STAGE: protocol_layouts(),
                 BRIEF_CHECK_STAGE: (BRIEF_LAYOUT_VERSIONS,)},
        rows=reading_pages([(judge_model, judge_reasoning_effort)] if judge_model is not None
                           else []),
        prefixes=prefixes(package))


def _spoken_playing(episodes: int, counterpart_model: str, transcriber: str,
                    length: Any, max_call_seconds: float) -> tuple[dict[str, Any], dict[str, Any]]:
    """What a spoken run's counterpart sessions and its transcriber cost, each call taken to last
    ``length``."""
    return (sessions_estimate(episodes, counterpart_model=counterpart_model,
                              length=length, max_call_seconds=max_call_seconds),
            transcribing_estimate(episodes, transcriber=transcriber,
                                  length=length, max_call_seconds=max_call_seconds))


def _judged(package: Package, pages: Any, episodes: int, *, runs: Sequence[Path],
            priors: Mapping[str, Any], length: Any, runs_root: Path | None, judges: PricedJudges
            ) -> tuple[dict[str, Any], dict[str, Any] | None, dict[str, Any],
                       dict[str, Any] | None, dict[str, bool]]:
    """What the judging of a run costs: the judge's pages, the brief check's, the audio judge's
    blocks and the second pass's, each None or empty where the run has none; and which of the
    units of judging it issues."""
    brief_check, hearing, second_pass = judges.brief_check, judges.hearing, judges.second_pass
    judge = (judges.judge.model, judges.judge.reasoning_effort)
    pages = with_the_measured_length(pages, priors)
    briefs = (briefs_of_a_run(episodes, pages, package.names) if brief_check is not None
              else None)
    asks = pages.calls > 0 or (briefs is not None and briefs.calls > 0)
    heard = [one.name for one in package.requirements if one.recording]
    hearing_blocks: dict[str, Any] = {}
    heard_of_a_run = None
    if length is not None and hearing is not None and heard:
        pages, heard_of_a_run = heard_pages(pages, heard, len(package.requirements))
        hearing_blocks = hearing_estimate(
            runs, heard_of_a_run, hearing, seconds=length.likely, asks=asks,
            token_priors=priors)
    judging = judging_estimate(
        with_the_trial(with_asked_again(pages, *asked_again_share(runs, judge, JUDGE_STAGE)),
                       asks),
        judges.judge, token_priors=priors)
    brief_checking = (brief_checking_estimate(with_the_trial(briefs, asks), brief_check,
                                              token_priors=priors)
                      if brief_check is not None and briefs is not None else None)
    re_reading = (second_pass_estimate(second_pass, pages.calls, pages.page, package=package,
                                       runs_root=runs_root, runs=runs, judge=judge)
                  if second_pass is not None else None)
    issued = {RULE: pages.calls > 0,
              HEARD: heard_of_a_run is not None and heard_of_a_run.calls > 0,
              BRIEF_CHECK: briefs is not None and briefs.calls > 0,
              SECOND_PASS: re_reading is not None and pages.calls > 0}
    return judging, brief_checking, hearing_blocks, re_reading, issued


def cost_usd(total: float, at_the_cap: float, reserved: float,
             *judging: Mapping[str, Any] | None) -> dict[str, Any]:
    """What the run is projected to cost, what the grant gate reserves for
    it, what it comes to where every call takes the dearest route and every
    reply runs to its token cap: ``total``, ``reserved`` and ``at_the_cap``
    and each stage of ``judging`` priced, the judge's, the brief check's and the second pass's.

    No USD figure is a ceiling. A call's cost is the tokens it carries, which a
    prior estimates; the token cap bounds how long a reply runs, and nothing
    bounds a prompt. The projection is the likely cost, priced at the route
    each call is sent to; the grant gate reserves ``usd_reserved``, each
    stage's projection raised by the spread of billed over projected that
    recorded passes measured; the figure at the token cap is the worst the
    routes and the replies can do, for an approver to see beside them."""
    for stage in judging:
        if stage is not None:
            total += stage["usd"]
            reserved += stage["usd_reserved"]
            at_the_cap += stage["usd_at_the_token_cap"]
    return {"usd_projected": round(total, 6), "usd_reserved": round(reserved, 6),
            "usd_at_the_token_cap": round(at_the_cap, 6)}
