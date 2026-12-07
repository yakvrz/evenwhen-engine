"""What a run of calls costs to play and to judge: how long a call lasts,
the counterpart's live sessions, the transcriber, and the pages the audio
judge hears."""
from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from pathlib import Path
from typing import Any, NamedTuple

from evenwhen.core import endings, logged_calls, model_rates
from evenwhen.core.contracts import COUNTERPART_STAGE, HEARING_STAGE
from evenwhen.core.data import read_jsonl
from evenwhen.core.report_format import counted
from evenwhen.core.stats import nearest_rank
from evenwhen.episodes import ATTEMPT_MARK, MAX_ATTEMPTS
from evenwhen.episodes.voice_channel import CHANNEL_WAIT_SECONDS
from evenwhen.estimates import spread
from evenwhen.estimates.judging import judging_estimate
from evenwhen.estimates.pages import (
    CHARACTERS_PER_TOKEN,
    Judging,
    asked_again_share,
    logs,
    with_asked_again,
    with_the_trial,
)
from evenwhen.estimates.token_priors import PRIOR_WEIGHT_CALLS, blended
from evenwhen.evaluation.estimate_interface import PricedModel
from evenwhen.runs import artifacts as run_artifacts

#: The prompt tokens a second of a recording comes to on a page sent with
#: it, before calls of the audio judge it measure them: a prior.
AUDIO_TOKENS_A_SECOND_PRIOR = 32.0


def audio_tokens(runs: Sequence[Path], model: str, stage: str,
                 seconds: float) -> tuple[float, str]:
    """The prompt tokens ``seconds`` of a recording come to, sent to
    ``model`` in ``stage``, and what the figure stands on:
    :data:`AUDIO_TOKENS_A_SECOND_PRIOR` a second, weighed as
    ``token_priors.blended`` weighs a measurement against what this package's
    recorded runs, ``runs``, measured of the model's calls in the stage that
    were sent a recording, each call's prompt tokens less its page as
    written, at ``CHARACTERS_PER_TOKEN`` characters a token, over the
    seconds it was sent. None of it is priced as served from a cache."""
    measured = [(int(row["input_tokens"]) - len(str(row.get("prompt") or ""))
                 / CHARACTERS_PER_TOKEN) / float(row["audio_seconds"])
                for log in logs(runs, stage) for row in read_jsonl(log)
                if row.get("model") == model and row.get("audio_seconds")
                and row.get("input_tokens")]
    a_second = AUDIO_TOKENS_A_SECOND_PRIOR
    basis = f"{a_second:g} tokens per second, an assumption"
    if measured:
        mean = max(0.0, sum(measured) / len(measured))
        a_second = blended(mean, len(measured), AUDIO_TOKENS_A_SECOND_PRIOR)
        basis = (f"{a_second:.1f} tokens per second: {mean:.1f}, measured over {len(measured)} "
                 "calls of this package's runs at this model, weighted against an assumed "
                 f"{AUDIO_TOKENS_A_SECOND_PRIOR:g} as {PRIOR_WEIGHT_CALLS} calls")
    return seconds * a_second, (f"each prompt's recording, {seconds:.1f} seconds, at {basis}; none "
                                "of it priced as served from a cache")


def heard_pages(pages: Judging, heard: Collection[str], every: int) -> tuple[Judging, Judging]:
    """A run's pages, ``pages``, split between the judge and the audio judge: the
    pages of the requirements ``heard`` names, those given
    ``RECORDING``, are the second's, at the share of the dry run's pages
    that ask them, of ``every`` requirements in all, and the rest the
    judge's. The pages sent with a recording are priced on no prefix a cache
    holds."""
    counted = sum(pages.requirements.values())
    share = (sum(pages.requirements.get(one, 0.0) for one in heard) / counted if counted
             else len(heard) / every)

    def part(kept: float, asked: float, requirements: Mapping[str, float],
             prefixes: Mapping[str, float], said: str) -> Judging:
        return pages._replace(
            calls=pages.calls * kept,
            upper_bound=None if pages.upper_bound is None else pages.upper_bound * kept,
            calls_at_most=(None if pages.calls_at_most is None
                           else pages.calls_at_most * asked),
            requirements=requirements, prefixes=prefixes, basis=f"{pages.basis}; {said}",
            placed={prefix: tuple(one * kept for one in held)
                    for prefix, held in pages.placed.items()} if prefixes else {})

    return (part(1 - share, (every - len(heard)) / every,
                 {name: count for name, count in pages.requirements.items()
                  if name not in heard},
                 {prefix: count * (1 - share) for prefix, count in pages.prefixes.items()},
                 f"{1 - share:.0%} of them, for the rules not given RECORDING, sent to the judge"),
            part(share, len(heard) / every,
                 {name: count for name, count in pages.requirements.items() if name in heard},
                 {}, f"{share:.0%} of them, for the rules given RECORDING, sent to the audio judge "
                     "with the recording"))


def hearing_estimate(runs: Sequence[Path], pages: Judging, hearing: PricedModel, *,
                     seconds: float, asks: bool,
                     token_priors: Mapping[str, Any] | None) -> dict[str, Any]:
    """What the audio judge costs: ``pages``, the audio judge's
    pages, each call sent ``seconds`` of recording (:func:`audio_tokens`), in
    its own stage, with the trial where the pass ``asks`` anything."""
    heard = (hearing.model, hearing.reasoning_effort)
    return {"hearing": judging_estimate(
        with_the_trial(with_asked_again(pages, *asked_again_share(runs, heard, HEARING_STAGE)),
                       asks),
        hearing, token_priors=token_priors, stage=HEARING_STAGE,
        audio=audio_tokens(runs, hearing.model, HEARING_STAGE, seconds))}


def _audio_rate(model: str, who: str) -> tuple[str, float]:
    """Where ``model``'s rate is read from, and its figure for a second of
    audio, by which ``who`` is priced; a rate that gives none is
    refused."""
    priced_from, rate = model_rates.rate_for_model(model)
    if len(rate) < 5:
        raise model_rates.UnpricedModelError(
            f"{who}'s model {model!r} is priced by its audio, and its rate has no figure for that: "
            f"give the rate a fifth value, USD per second of audio (\"{model}\" = [0, 0, 0, 0, "
            "<usd per second>] in your profile's [rates] table)")
    return priced_from, rate[4]


#: How long a spoken call is taken to last before this package has recorded
#: calls: starting figures, which the package's own recorded calls replace as
#: they come in (:func:`call_length`). The likely figure starts at the mean
#: length of the recorded calls of Evenwhen's example voice agent, and the
#: reserve at the length 9 in 10 of them were at or under. Another agent's
#: calls may run longer or shorter than the example agent's.
SECONDS_A_CALL_PRIOR = 103.0
SECONDS_A_CALL_RESERVED_PRIOR = 151.0

#: The share of a spoken run's conversations the reserve allows to be played again, before this
#: package's recorded calls measure it: a prior. A conversation is played again only after an
#: attempt fails on Evenwhen's side, or on your systems before the agent replied.
PLAYED_AGAIN_PRIOR = 0.25


def call_seconds(max_call_seconds: float) -> float:
    """How long a spoken call is taken to last in the likely figure before any is recorded:
    :data:`SECONDS_A_CALL_PRIOR`, never longer than a call may last, ``max_call_seconds``."""
    return min(SECONDS_A_CALL_PRIOR, max_call_seconds)


def reserved_call_seconds(max_call_seconds: float) -> float:
    """How long the reserve takes a spoken call to last before any is recorded:
    :data:`SECONDS_A_CALL_RESERVED_PRIOR`, never longer than a call may last,
    ``max_call_seconds``."""
    return min(SECONDS_A_CALL_RESERVED_PRIOR, max_call_seconds)


class CallLength(NamedTuple):
    """How a spoken run's calls are priced: ``likely``, the seconds a call is taken to last in
    the likely figure; ``reserved``, the seconds the reserve takes each call to last;
    ``again``, the share of the conversations the reserve allows to be played again; how many
    recorded calls the lengths stand on, ``calls``; and what each figure stands on."""

    likely: float
    reserved: float
    again: float
    calls: int
    likely_basis: str
    reserved_basis: str
    again_basis: str


def call_length(runs: Sequence[Path], max_call_seconds: float) -> CallLength:
    """How long a spoken run's calls are taken to last, from this package's recorded runs,
    ``runs``. The likely figure takes the mean length of their calls (``endings.call_seconds``),
    each conversation once, weighed against :func:`call_seconds` as ``token_priors.blended``
    weighs a measurement; the reserve, the length 9 in 10 of them were at or under, weighed the
    same way against :func:`reserved_call_seconds`, and never less than the likely length, so a
    run bills above its reserve about one time in ten; and both never longer than
    ``max_call_seconds``. With none recorded, each takes its starting figure. The share played
    again is the attempts after the first over the conversations the simulated user's sessions
    were opened for, weighed against :data:`PLAYED_AGAIN_PRIOR` the same way, each conversation a
    call."""
    prior = call_seconds(max_call_seconds)
    reserve_prior = reserved_call_seconds(max_call_seconds)
    seconds: dict[str, int] = {}
    for run in runs:
        try:
            rows = list(read_jsonl(run / run_artifacts.EPISODES))
        except (OSError, ValueError):
            continue
        for row in rows:
            if row.get("speech") is not None and endings.held(row):
                conversation = str(row.get("session_id") or row.get("episode"))
                seconds[conversation] = endings.call_seconds(row)
    attempts: dict[str, set[str]] = {}
    for log in logs(runs, COUNTERPART_STAGE):
        for row in logged_calls.logged_rows(log):
            unit = row.get("unit_id")
            if isinstance(unit, str) and unit.endswith(":session") and ATTEMPT_MARK in unit:
                episode, _, attempt = unit.split(":")[0].rpartition(ATTEMPT_MARK)
                attempts.setdefault(episode, set()).add(attempt)
    started = len(attempts)
    again_count = sum(len(one) - 1 for one in attempts.values())
    weight = PRIOR_WEIGHT_CALLS
    if started:
        again = blended(again_count / started, started, PLAYED_AGAIN_PRIOR)
        again_basis = (f"{again:.0%} of the conversations played again: {again_count} of the "
                       f"{counted(started, 'conversation')} this package's recorded runs opened "
                       "a simulated user session for were played again, weighted against an "
                       f"assumed {PLAYED_AGAIN_PRIOR:.0%} as {weight} conversations")
    else:
        again = PLAYED_AGAIN_PRIOR
        again_basis = (f"{again:.0%} of the conversations played again, an assumption: this "
                       "package has no spoken run recorded")
    if not seconds:
        return CallLength(prior, reserve_prior, again, 0, _a_call(prior, max_call_seconds),
                          _a_reserved_call(reserve_prior, max_call_seconds), again_basis)
    lengths = sorted(seconds.values())
    mean = sum(lengths) / len(lengths)
    likely = min(max_call_seconds, blended(mean, len(lengths), prior))
    most = nearest_rank(lengths, spread.SPREAD_PERCENTILE)
    reserved = min(max_call_seconds,
                   max(likely, blended(most, len(lengths), reserve_prior)))
    likely_basis = (f"a call assumed to last {likely:.0f} seconds: {mean:.0f}, the mean of this "
                    f"package's {counted(len(lengths), 'recorded call')}, weighted against a "
                    f"starting figure of {prior:g} seconds as {weight} calls")
    if reserved == max_call_seconds:
        reserved_basis = f"{reserved:g} seconds, the longest a call may last"
    elif reserved == likely:
        reserved_basis = (f"{reserved:.0f} seconds, the likely length, more than 9 in 10 of those "
                          "calls lasted")
    else:
        reserved_basis = (f"{reserved:.0f} seconds: {most:g}, the length 9 in 10 of those calls "
                          f"lasted or less, weighted against a starting figure of "
                          f"{reserve_prior:g} seconds as {weight} calls")
    return CallLength(likely, reserved, again, len(lengths), likely_basis, reserved_basis,
                      again_basis)


def _a_call(seconds: float, max_call_seconds: float) -> str:
    """The call length the likely figure assumed before any call is recorded, as a basis says
    it."""
    return (f"a call assumed to last {seconds:g} seconds, "
            + ("the longest a call may last" if seconds == max_call_seconds else
               "a starting figure, the mean call of Evenwhen's example voice agent, until this "
               "package has recorded calls"))


def _a_reserved_call(seconds: float, max_call_seconds: float) -> str:
    """The call length the reserve assumed before any call is recorded, as a basis says it."""
    return (f"{seconds:g} seconds, "
            + ("the longest a call may last" if seconds == max_call_seconds else
               "a starting figure, the length 9 in 10 calls of Evenwhen's example voice agent "
               "lasted or less, until this package has recorded calls"))


def sessions_estimate(episodes: int, *, counterpart_model: str, length: CallLength,
                      max_call_seconds: float) -> dict[str, Any]:
    """What the counterpart's live sessions cost on a spoken run of
    ``episodes`` episodes, at its model's rate a second, each session open
    for its episode: projected, a session for each episode whose call lasts ``length.likely``
    (:func:`call_length`), since a second attempt follows only a failure, leaving out the few
    seconds the agent's channel takes to open; reserved, a session whose call lasts
    ``length.reserved`` for each episode and for the share ``length.again`` of them played
    again, each open before its call as long as it may wait for the agent's channel,
    :data:`CHANNEL_WAIT_SECONDS`; and at the cap, a session for every attempt whose call lasts
    as long as a call may, ``max_call_seconds``, which bounds a spoken episode, with that wait
    before it."""
    priced_from, a_second = _audio_rate(counterpart_model, "the simulated user")
    attempted = episodes * MAX_ATTEMPTS
    session = length.likely
    usd = round(episodes * session * a_second, 6)
    reserved = episodes * (1 + length.again) * (length.reserved + CHANNEL_WAIT_SECONDS)
    return {"conversations": episodes, "attempts_per_episode": MAX_ATTEMPTS,
            "attempted_episodes_upper_bound": attempted,
            "seconds_a_call": round(length.likely, 1),
            "seconds_a_call_reserved": round(length.reserved, 1),
            "played_again_share": round(length.again, 4), "calls_measured": length.calls,
            "max_call_seconds": max_call_seconds,
            "basis": (f"{counted(episodes, 'conversation')}, each a simulated user session for "
                      f"{length.likely_basis}. A conversation that fails on Evenwhen's "
                      "side, or on your systems before the agent replied, is played again from "
                      "the start, so the estimate prices each conversation once; the reserve "
                      f"prices each call at {length.reserved_basis}, and {length.again_basis}; "
                      "and usd_at_the_token_cap prices every attempt's call at the longest a "
                      f"call may last, {max_call_seconds:g} seconds; the reserve and "
                      f"usd_at_the_token_cap add the {CHANNEL_WAIT_SECONDS:g} seconds a session "
                      "may wait for the agent's channel"),
            COUNTERPART_STAGE: {"model": counterpart_model, "sessions": episodes,
                                "audio_seconds": round(episodes * session, 3), "usd": usd,
                                "priced_from": priced_from},
            "usd": usd,
            "usd_at_the_token_cap": round(
                attempted * (max_call_seconds + CHANNEL_WAIT_SECONDS) * a_second, 6),
            "usd_reserved": round(reserved * a_second, 6)}


def transcribing_estimate(episodes: int, *, transcriber: str, length: CallLength,
                          max_call_seconds: float) -> dict[str, Any]:
    """What the transcriber costs on a spoken run of ``episodes`` episodes,
    at its model's rate a second: the two whole tracks of each episode,
    each as long as its call, ``length.likely`` (:func:`call_length`), projected;
    each as long as ``length.reserved``, for each episode and for the share ``length.again``
    of them played again, reserved; and those of every
    attempt as long as a call may last, ``max_call_seconds``, at the cap,
    each heard twice, since the stretches of a track transcribed again
    never add up to more than the track."""
    priced_from, a_second = _audio_rate(transcriber, "the transcriber")
    attempted = episodes * MAX_ATTEMPTS
    heard = 2 * length.likely * episodes
    reserved = 2 * length.reserved * episodes * (1 + length.again)
    return {"model": transcriber, "audio_seconds": round(heard, 3),
            "usd": round(heard * a_second, 6), "priced_from": priced_from,
            "usd_reserved": round(reserved * a_second, 6),
            "usd_at_the_token_cap": round(2 * 2 * max_call_seconds * attempted * a_second, 6),
            "basis": (f"the two tracks of each conversation, for {length.likely_basis}, "
                      f"transcribed once it ends; the reserve takes each call at "
                      f"{length.reserved_basis}, and {length.again_basis}; and "
                      "usd_at_the_token_cap every attempt at the longest a call may last, "
                      f"{max_call_seconds:g} seconds, with each track's speech that no word "
                      "covers transcribed again")}
