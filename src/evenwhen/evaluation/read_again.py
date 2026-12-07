"""A spoken conversation recorded under an earlier episode schema, its timing read again from its
recording as the player reads it when a call ends, for a recorded run carried into a run of its
own (`evaluation/carried.py`): its utterances, the words its turns read, from the words the
transcriber gave when it was played, what the simulated user's session said and its recording;
and its turns, with the calls and instructions the agent reported and its spans as they were
recorded. Nothing is sent to the transcriber, so speech none of the recorded words cover is marked
as speech no word was heard for.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from evenwhen.authoring.reply import AGENT_SENDER, COUNTERPART_SENDER
from evenwhen.episodes.call_spans import turns_of
from evenwhen.episodes.call_transcript import answered, heard_words, transcribed
from evenwhen.package.spoken import made_in
from evenwhen.package.tracks import read_track, utterances

#: What an agent's turn records of the spans that arrived in it, as the player puts them on it.
_SPANNED = ("spans", "services", "model_calls", "fault_ran")


class _Recorded:
    """A transcriber that sends nothing: a track is heard as the words the transcriber gave for
    it when the call was played, ``words``, and a stretch of it heard again gives none."""

    def __init__(self, words: Sequence[Mapping[str, Any]]) -> None:
        self.words = words

    def transcribe(self, pcm: bytes, *, log: Any, unit: str) -> list[dict[str, Any]]:
        return [] if ":retry:" in unit else [dict(word) for word in self.words]


def read_again(row: Mapping[str, Any], source: Path, turn_silence: float) -> dict[str, Any]:
    """A spoken episode's row with its timing read again from its recording, as the module says:
    its utterances, the words the transcriber gave heard again in them (:func:`transcribed`, by
    :class:`_Recorded`), the stretches heard again (:func:`_heard_again`), and its turns made as
    the player makes them (:func:`~evenwhen.episodes.call_spans.turns_of`). Each turn of the
    agent's carries the instructions reported by its end, each reported as of the start of the
    turn it was recorded on, and what each recorded turn's spans gave is put on the turn its start
    falls in, as the player puts a span. The agent's failed turn stays last."""
    speech = row["speech"]
    tracks = {speaker: read_track(source / held["path"])
              for speaker, held in speech["recordings"].items()}
    spoken = utterances(tracks, turn_silence=turn_silence)
    recorded = speech["transcript"]
    heard = {}
    for speaker in tracks:
        if not any(one["speaker"] == speaker for one in spoken):
            continue
        words, again = transcribed(
            _Recorded([{key: value for key, value in word.items() if key != "speaker"}
                       for word in recorded["words"] if word["speaker"] == speaker]),
            tracks[speaker], log=None, unit=speaker, turn_silence=turn_silence)
        heard[speaker] = (words, _heard_again(
            [{key: value for key, value in one.items() if key != "speaker"}
             for one in recorded.get("retried") or () if one["speaker"] == speaker], again))
    responses = [turn for turn in row.get("turns") or ()
                 if turn.get("sender") == AGENT_SENDER and turn.get("status") == "accepted"]
    calls = [dict(call) for turn in responses for call in turn.get("calls") or ()]
    told = [{"text": turn["instructions"], "tools": turn.get("tools") or [],
             "at": _started(turn)} for turn in responses if "instructions" in turn]
    words, retried, read = heard_words(spoken, heard, speech["said"], tracks[COUNTERPART_SENDER])
    turns = turns_of(spoken, read, retried, calls, [one for one in told if one["at"] is not None],
                     (str(row.get("stop_reason")), row.get("stopped_by")))
    _spans_kept(turns, responses)
    return {**row, "turns": [*turns, *(turn for turn in row.get("turns") or ()
                                       if turn.get("status") != "accepted")],
            "speech": {**speech, "utterances": spoken, "words": read,
                       "transcript": {**recorded, "words": words, "retried": retried},
                       "cues": answered(speech.get("cues") or [], spoken)}}


def _heard_again(recorded: Sequence[Mapping[str, Any]],
                 found: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """The stretches of a track heard again, of a row whose timing is read again: ``recorded``,
    those the call's own hearing again took, and ``found``, the stretches of its speech none of
    the recorded words cover, as :func:`transcribed` finds them today. A stretch heard again when
    the call was played is not heard again, and what it gave stands: each that gave words, and
    each that gave none where a stretch found today lies over it. A stretch found today over none
    of them is kept as heard again with no words, since nothing is sent to the transcriber."""
    def over(one: Mapping[str, Any], other: Mapping[str, Any]) -> bool:
        return one["started"] < other["ended"] and other["started"] < one["ended"]

    held = [dict(one) for one in recorded
            if one["words"] or any(over(one, new) for new in found)]
    held += [dict(new) for new in found if not any(over(new, one) for one in recorded)]
    return sorted(held, key=lambda one: one["started"])


def _started(turn: Mapping[str, Any]) -> float | None:
    """When a recorded turn of the agent's began: its start, or, of a response with no timing,
    its first call; None where it has neither."""
    if turn.get("started") is not None:
        return float(turn["started"])
    return next((float(call["at"]) for call in turn.get("calls") or ()
                 if call.get("at") is not None), None)


def _spans_kept(turns: Sequence[dict[str, Any]], responses: Sequence[Mapping[str, Any]]) -> None:
    """Put on each of the agent's ``turns`` what the spans recorded on ``responses``, the agent's
    turns as they were recorded, gave: each recorded turn's on the turn its start falls in, or the
    first after it, as a span is placed (:func:`~evenwhen.package.spoken.made_in`), and on the
    agent's last turn where it falls after the last; the episode's ``traceparent`` on each."""
    agents = [turn for turn in turns if turn["sender"] == AGENT_SENDER]
    uttered = [turn for turn in agents if turn["started"] is not None]
    trace = next((turn["traceparent"] for turn in responses if "traceparent" in turn), None)
    fields = [name for name in _SPANNED if any(name in turn for turn in responses)]
    for turn in agents:
        if trace is not None:
            turn["traceparent"] = trace
        turn.update({name: 0 if name == "spans" else [] for name in fields
                     if name != "fault_ran"})
    for one in responses:
        at = _started(one)
        number = made_in(uttered, at) if at is not None else None
        into = uttered[number] if number is not None else agents[-1] if agents else None
        if into is None:
            continue
        if "spans" in one:
            into["spans"] += one["spans"]
        if "services" in one:
            into["services"] += [held for held in one["services"] if held not in into["services"]]
        if "model_calls" in one:
            into["model_calls"] += one["model_calls"]
        if one.get("fault_ran"):
            into["fault_ran"] = [*into.get("fault_ran", []), *one["fault_ran"]]
