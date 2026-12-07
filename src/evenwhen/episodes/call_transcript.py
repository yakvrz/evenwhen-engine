"""What a spoken episode's recording gives once the call has ended: the words
the transcriber heard on each track, the words its turns read, each cue with
when the counterpart next spoke, and the session's transcripts on the call's
clock. The turns are made from them on the developer's side
(`episodes/call_spans.py`).
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from evenwhen.authoring.reply import AGENT_SENDER, COUNTERPART_SENDER
from evenwhen.core.call_log import CallLog
from evenwhen.core.model_clients import Transcription
from evenwhen.episodes.seats import SeatFailed, Taken
from evenwhen.package.said_words import turn_words
from evenwhen.package.spoken import (
    SAMPLE_RATE,
    SAMPLE_WIDTH,
    WORD_REACH_SECONDS,
)
from evenwhen.package.tracks import ended_within, seconds_of, untranscribed, utterances


def heard_words(spoken: Sequence[Mapping[str, Any]],
                transcripts: Mapping[str, tuple[Sequence[Mapping[str, Any]],
                                                Sequence[Mapping[str, Any]]]],
                said: Sequence[Mapping[str, Any]], counterpart: bytes
                ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """What was heard in a spoken episode's ``spoken`` utterances, once the call has ended: the
    transcriber's words of both tracks and the stretches it heard again, each with its speaker,
    from ``transcripts``, each speaker's words and stretches as :func:`transcribed` gives them;
    and the words the turns read (:func:`~evenwhen.package.said_words.turn_words`), from those
    and ``said``, what the counterpart's session said, on the episode's clock, and
    ``counterpart``, its track."""
    words, retried = [], []
    for speaker, (heard, again) in transcripts.items():
        words += [{"speaker": speaker, **word} for word in heard]
        retried += [{"speaker": speaker, **one} for one in again]
    words.sort(key=lambda word: (word["started"], word["speaker"]))
    return words, retried, turn_words(words, said, spoken, counterpart)


def answered(cues: Sequence[Mapping[str, Any]],
              spoken: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Each cue, ``{"at", "response"}``, with when the counterpart next
    began to speak, ``caller_started``, by the recording's ``spoken``
    utterances, None where it never did, and ``cut_in``, whether that was
    before the agent's utterance the cue was sent in had ended."""
    held = []
    for cue in cues:
        into = next((one for one in spoken if one["speaker"] == AGENT_SENDER
                     and one["started"] <= cue["at"] < one["ended"]), None)
        started = next((one["started"] for one in spoken if one["speaker"] == COUNTERPART_SENDER
                        and one["started"] >= cue["at"]), None)
        held.append({**cue, "caller_started": started,
                     "cut_in": into is not None and started is not None
                     and started < into["ended"]})
    return held


def transcribed(transcriber: Transcription, pcm: bytes, *, log: CallLog, unit: str,
                turn_silence: float) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The words heard in a track, ``pcm``, and each stretch of it
    transcribed again. The transcriber hears the whole track under
    ``unit``, and each word it gives that runs on past the utterance of the
    track it is in by ``turn_silence`` or more ends where that utterance ends
    (:func:`~evenwhen.package.tracks.ended_within`, the track's utterances read
    from it alone); then each stretch of its speech that no word covers
    (:func:`~evenwhen.package.tracks.untranscribed`) is transcribed again
    on its own, once, with :data:`~evenwhen.package.spoken.WORD_REACH_SECONDS`
    of the track either side, under ``unit`` and the stretch's number, and
    the words it gives are placed on the track, each ending within its
    utterance the same way. Each stretch transcribed
    again is ``{"started", "ended", "words"}``, ``words`` how many it gave,
    0 where its call failed. Where it gave none, its turn's text holds
    :data:`~evenwhen.core.transcript.UNTRANSCRIBED` there
    (:func:`~evenwhen.core.transcript.marked`)."""
    own = utterances({"track": pcm}, turn_silence=turn_silence)
    words = ended_within(transcriber.transcribe(pcm, log=log, unit=unit), own,
                         turn_silence=turn_silence)
    track_seconds = seconds_of(pcm)
    retried = []
    for number, (started, ended) in enumerate(
            untranscribed(pcm, words, turn_silence=turn_silence), start=1):
        first = max(0.0, started - WORD_REACH_SECONDS)
        last = min(track_seconds, ended + WORD_REACH_SECONDS)
        clip = pcm[round(first * SAMPLE_RATE) * SAMPLE_WIDTH:
                   round(last * SAMPLE_RATE) * SAMPLE_WIDTH]
        try:
            heard = transcriber.transcribe(clip, log=log, unit=f"{unit}:retry:{number}")
        except SeatFailed:
            heard = []
        words += ended_within([{**word, "started": round(first + word["started"], 3),
                                "ended": round(first + word["ended"], 3)} for word in heard],
                              own, turn_silence=turn_silence)
        retried.append({"started": started, "ended": ended, "words": len(heard)})
    words.sort(key=lambda word: word["started"])
    return words, retried


def on_the_clock(fragments: Sequence[Taken], origin: float,
                  recorded: float) -> list[dict[str, Any]]:
    """The fragments of one of the session's transcripts, each ``{"text",
    "started", "ended"}`` on the episode's clock, its timeline started at
    ``origin``, and none before the episode's start: those that start within
    the recording, ``recorded`` seconds long, in the order the session gave
    them."""
    held = []
    for one in fragments:
        started = max(0.0, round(origin + one.start_ms / 1000, 3))
        if started < recorded:
            held.append({"text": one.text, "started": started,
                         "ended": max(started, round(origin + one.end_ms / 1000, 3))})
    return held
