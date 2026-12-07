"""How a spoken episode's call went, measured by code from what the run keeps
of it, with no model: the built-in quality metrics of a call
(`package/metrics.py`). No metric is held to a threshold, and none decides
anything: each says how the call went as speech, and a report gives each as a
distribution over its spoken episodes.

**What they read.** :func:`measured` reads one spoken episode's evidence and
nothing else: its two tracks, the utterances read from them
(:func:`~evenwhen.package.tracks.utterances`), how long its recording lasts,
the stretches of the agent's track the line filled with silence, the
transcriber's words, and the counterpart session's own transcripts of what
it said and what it heard. No row holds the metrics: each reader that
gives them computes them from what the run keeps (:func:`measured_in`), and
refuses a run whose spoken episodes were recorded under another episode
schema, before it reads any (:func:`~evenwhen.package.speech_figures.refuse_stale`).

**Turn-taking** reads the utterances as the language reads a spoken
episode's timing: the counterpart's are messages, the agent's responses,
each by when it started and when it ended. It reads timing alone, never
words, so a message the agent speaks on through is counted apart from one
it stops for, whatever either says, and a pause the counterpart fills by
speaking again is the counterpart's, within its turn.

**Evidence fidelity** sets the transcriber's words on a track against the
session's transcript of the same speech, both under one normalisation
(:func:`words`), by the minimum-edit alignment of the two
(:func:`_aligned`). What the session heard of the agent is itself a
hearing, not the truth, and one word written two ways, such as a number in
digits on one side and in words on the other, is an edit.

**Audio levels** read each track's samples within its speaker's utterances.

**Dropouts** are read from what the line filled, never from the samples,
which cannot tell the line's silence from zeros the agent sent: where the
line's clock passed the end of what the agent had sent, the line filled its
track with silence until its audio arrived, and the speech record keeps
each such stretch, ``agent_filled``. A dropout is one that cuts through the
agent's speech: the frame just before it and the frame just after it are
both speech, by the rule the timing reads utterances with
(:func:`~evenwhen.package.tracks.speaking`), and the counterpart speaks in
no frame of it, so the agent was not stopping for them. Whether it lies
within one utterance does not matter: a stall long enough to split the
agent's speech in two is a dropout, and silence around the counterpart's
words is a turn exchange. Zeros the agent sent itself, such as a pause
between its sentences, are never counted. The counterpart has none: its
session leaves its silences out of its audio, so a stretch the line fills
on its track may be a pause of its own.

A measure that does not apply on an episode is None, never 0: a side's
turn-taking where it never spoke, a track's levels where it holds no
utterance, a transcript's fidelity where the session kept none. Seconds are
rounded to the millisecond, a share of samples clipped to six places, and
every other figure to three. A report pools them with a package's own metrics
(`package/metrics.py`).
"""
from __future__ import annotations

import math
import statistics
import unicodedata
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from evenwhen.authoring.reply import AGENT_SENDER, COUNTERPART_SENDER
from evenwhen.package.speech_figures import deciles
from evenwhen.package.spoken import FRAME_BYTES, FRAME_SECONDS, SAMPLE_WIDTH, SPEAKERS
from evenwhen.package.tracks import energies, read_track, samples, speaking

#: The magnitude a sample's level is measured against, in decibels of full
#: scale, and past which no sample of a track can go: a clipped sample holds
#: one of :data:`CLIPPED`.
FULL_SCALE = 32768
CLIPPED = (-FULL_SCALE, FULL_SCALE - 1)

#: Each speaker as a metric names it.
_SIDE = {AGENT_SENDER: "agent", COUNTERPART_SENDER: "simulated_user"}

def words(text: str) -> list[str]:
    """A text's words as two transcripts are compared: in Unicode's composed
    form, case folded, each punctuation mark a space, split on whitespace.
    Mechanical, and the same in every language. A mark becomes a space, not
    nothing, since the session's fragments join as they come, so one
    utterance's last word and the next one's first can meet at a mark."""
    folded = unicodedata.normalize("NFC", text.casefold())
    return "".join(" " if unicodedata.category(char).startswith("P") else char
                   for char in folded).split()


def measured(speech: Mapping[str, Any], tracks: Mapping[str, bytes]) -> dict[str, Any]:
    """The measures of one spoken episode, ``speech`` the speech record its
    row holds and ``tracks`` its recording's two tracks by speaker, as the
    module says."""
    spoken = list(speech["utterances"])
    messages = [one for one in spoken if one["speaker"] == COUNTERPART_SENDER]
    responses = [one for one in spoken if one["speaker"] == AGENT_SENDER]
    seconds = {side: sum(one["ended"] - one["started"] for one in spoken
                         if one["speaker"] == side) for side in SPEAKERS}
    transcribed = {side: [str(word["text"]) for word in speech["transcript"]["words"]
                          if word["speaker"] == side] for side in SPEAKERS}
    gaps = _silences(spoken)
    span = (max(one["ended"] for one in spoken) - spoken[0]["started"]) if spoken else 0.0
    talked = sum(seconds.values())
    agent_error, missing = _fidelity(speech.get("heard"), transcribed[AGENT_SENDER])
    counterpart_error, _ = _fidelity(speech.get("said"), transcribed[COUNTERPART_SENDER])
    uttered = {side: [one for one in spoken if one["speaker"] == side] for side in SPEAKERS}
    energy = {side: energies(tracks[side]) for side in SPEAKERS}
    levels = {side: _levels(tracks[side], energy[side], uttered[side]) for side in SPEAKERS}
    return {
        "response_latency": _latency(messages, responses),
        "talk_over": _talk_over(messages, responses),
        "barge_in": _barge_in(messages, responses),
        "longest_silence": round(max(gaps, default=0.0), 3) if spoken else None,
        "silence_share": round(sum(gaps) / span, 3) if span else None,
        "talk_share": round(seconds[AGENT_SENDER] / talked, 3) if talked else None,
        "speech_rate": {_SIDE[side]: (round(sum(1 for word in transcribed[side] if words(word))
                                     / seconds[side] * 60, 3)
                               if seconds[side] else None) for side in SPEAKERS},
        "first_response": responses[0]["started"] if responses else None,
        "duration": max(float(held["seconds"]) for held in speech["recordings"].values()),
        "simulated_user_transcript_error": counterpart_error,
        "agent_transcript_error": agent_error,
        "agent_words_missing": missing,
        **{name: {_SIDE[side]: levels[side][at] for side in SPEAKERS}
           for at, name in enumerate(("loudness", "clipping"))},
        "dropouts": {AGENT_SENDER: (_dropouts(speech["agent_filled"], energy)
                                    if uttered[AGENT_SENDER] else None)},
    }


def measured_in(run: str | Path, speech: Mapping[str, Any]) -> dict[str, Any]:
    """The measures of one spoken episode of the run at ``run``, ``speech``
    the speech record its row holds: its tracks read from where the run
    keeps its recording (:func:`measured`)."""
    return measured(speech, {speaker: read_track(Path(run) / held["path"])
                             for speaker, held in speech["recordings"].items()})


def _latency(messages: Sequence[Mapping[str, Any]],
             responses: Sequence[Mapping[str, Any]]) -> list[float] | None:
    """For each turn of the counterpart's the agent answers, in order, the
    seconds from the turn's end to the answer: the first response that starts
    as its last message ends or after, and before the counterpart speaks
    again. A message after which the counterpart speaks again before any
    response starts is within its turn, so its pause is the counterpart's
    and has no latency; so has the last message where no response follows
    it. A back-channel of the agent's said under a message and over before
    it ends is no answer. A message that ends while the agent is speaking
    has none either: the agent spoke over its end, which :func:`_barge_in`
    or :func:`_talk_over` counts. None where there is no message."""
    if not messages:
        return None
    latency: list[float] = []
    for at, message in enumerate(messages):
        if any(one["started"] < message["ended"] <= one["ended"] for one in responses):
            continue
        until = messages[at + 1]["started"] if at + 1 < len(messages) else math.inf
        answer = next((one for one in responses
                       if message["ended"] <= one["started"] < until), None)
        if answer is not None:
            latency.append(round(answer["started"] - message["ended"], 3))
    return latency


def _talk_over(messages: Sequence[Mapping[str, Any]],
               responses: Sequence[Mapping[str, Any]]) -> dict[str, Any] | None:
    """The responses that start while the counterpart is speaking, each
    overlapping a message from its own start: how many, and the seconds of
    those overlaps; None where there is no response. A message that starts
    while a response goes on is a barge-in, not talk-over."""
    if not responses:
        return None
    over = [min(response["ended"], message["ended"]) - response["started"]
            for response in responses for message in messages
            if message["started"] <= response["started"] < message["ended"]]
    return {"responses": len(over), "seconds": round(sum(over, 0.0), 3)}


def _barge_in(messages: Sequence[Mapping[str, Any]],
              responses: Sequence[Mapping[str, Any]]) -> dict[str, Any] | None:
    """The messages that start while the agent is speaking: for each the
    agent stops during, its response ending before the message does, in
    order, the seconds from the message's start to the end of the response
    it overlaps, how long the agent went on; and how many the agent speaks on
    through, its response ending as the message does or after. None where
    there is no message."""
    if not messages:
        return None
    stopped: list[float] = []
    through = 0
    for message in messages:
        for response in responses:
            if not response["started"] <= message["started"] < response["ended"]:
                continue
            if response["ended"] < message["ended"]:
                stopped.append(round(response["ended"] - message["started"], 3))
            else:
                through += 1
    return {"seconds": stopped, "spoken_through": through}


def _silences(spoken: Sequence[Mapping[str, Any]]) -> list[float]:
    """Each stretch in which neither side speaks, from the first utterance's
    start to the last utterance's end, ``spoken`` in order of their start."""
    gaps: list[float] = []
    reached: float | None = None
    for one in spoken:
        if reached is not None and one["started"] > reached:
            gaps.append(one["started"] - reached)
        reached = one["ended"] if reached is None else max(reached, one["ended"])
    return gaps


def _fidelity(fragments: Sequence[Mapping[str, Any]] | None,
              transcribed: Sequence[str]) -> tuple[float | None, int | None]:
    """The word error rate of ``transcribed``, the transcriber's words on one
    track, against ``fragments``, the session's transcript of the same
    speech, joined as they come; and the longest run of consecutive words of
    the session's missing from the transcriber's. Both None where the session
    kept no such transcript, or it holds no word."""
    reference = words("".join(str(one["text"]) for one in fragments or ()))
    if not reference:
        return None, None
    errors, missing = _aligned(reference, words(" ".join(transcribed)))
    return round(errors / len(reference), 3), missing


#: The steps an alignment's trace takes from a cell: a match or a
#: substitution, a deletion of a word of the reference, an insertion.
_MATCHED, _DELETED, _INSERTED = 0, 1, 2


def _aligned(reference: Sequence[str], heard: Sequence[str]) -> tuple[int, int]:
    """The minimum-edit alignment of ``heard`` to ``reference``, word by
    word: how many edits it makes, substitutions, deletions and insertions,
    and the longest run of consecutive words of ``reference`` it deletes. Of
    the alignments with the fewest edits it takes the one traced from the
    end taking a match or a substitution before a deletion, and a deletion
    before an insertion, so a substitution stands at an edge of a stretch
    lost around it and never splits the stretch. Another alignment with as
    few edits may delete a longer run where words repeat.

    It keeps two rows of costs and, for each cell, the step the trace takes
    from it, a byte each."""
    width = len(heard) + 1
    steps = bytearray(width * (len(reference) + 1))
    steps[1:width] = bytes([_INSERTED]) * (width - 1)
    above = list(range(width))
    for at, word in enumerate(reference, start=1):
        row = [at]
        steps[at * width] = _DELETED
        for there, other in enumerate(heard, start=1):
            matched = above[there - 1] + (word != other)
            deleted = above[there] + 1
            inserted = row[-1] + 1
            best = min(matched, deleted, inserted)
            row.append(best)
            steps[at * width + there] = (_MATCHED if best == matched else
                                         _DELETED if best == deleted else _INSERTED)
        above = row
    at, there, run, longest = len(reference), len(heard), 0, 0
    while at or there:
        step = steps[at * width + there]
        if step == _MATCHED:
            at, there, run = at - 1, there - 1, 0
        elif step == _DELETED:
            at, run = at - 1, run + 1
            longest = max(longest, run)
        else:
            there -= 1
    return above[-1], longest


def _frames(spans: Sequence[Mapping[str, Any]]) -> list[tuple[int, int]]:
    """Each utterance of ``spans``, by the frame it starts at and the frame
    after its last: an utterance is whole frames."""
    return [(round(one["started"] / FRAME_SECONDS), round(one["ended"] / FRAME_SECONDS))
            for one in spans]


def _levels(pcm: bytes, energy: Sequence[float],
            spans: Sequence[Mapping[str, Any]]) -> tuple[Any, Any]:
    """One track's levels within its speaker's utterances, ``spans``, its
    frames' energy ``energy``: the median and the spread, the 90th
    percentile less the 10th, of each utterance's root mean square in
    decibels of full scale; and the share of their samples at full scale.
    Each reads the frames of an utterance the track holds, and the loudness
    only those of an utterance that holds sound. None for each where there
    are none."""
    held = samples(pcm)
    each = FRAME_BYTES // SAMPLE_WIDTH
    loudness: list[float] = []
    clipped = counted = 0
    for first, last in _frames(spans):
        heard = energy[first:last]
        if not heard:
            continue
        mean_square = sum(frame * frame for frame in heard) / len(heard)
        if mean_square:
            loudness.append(20 * math.log10(math.sqrt(mean_square) / FULL_SCALE))
        within = held[first * each:last * each]
        clipped += sum(within.count(value) for value in CLIPPED)
        counted += len(within)
    spread = deciles(loudness) if loudness else None
    return ({"median": round(statistics.median(loudness), 3),
             "spread": round(spread[-1] - spread[0], 3)} if spread else None,
            round(clipped / counted, 6) if counted else None)


def _dropouts(filled: Sequence[Sequence[float]], energy: Mapping[str, Sequence[float]]) -> int:
    """How many of the stretches the line filled with silence on the
    agent's track, ``filled``, each ``[started, ended]``, cut through its
    speech, as the module says, ``energy`` each track's frames' energy by
    speaker."""
    agent, counterpart = (speaking(energy[side]) for side in (AGENT_SENDER, COUNTERPART_SENDER))
    cuts = 0
    for started, ended in filled:
        first, after = round(started / FRAME_SECONDS), round(ended / FRAME_SECONDS)
        if (0 < first and after < len(agent) and agent[first - 1] and agent[after]
                and not any(counterpart[first:after])):
            cuts += 1
    return cuts
