"""A spoken episode: its recording, the timing read from it, and the turns
the timing makes.

**The recording** is two tracks, the agent's as it spoke and the
counterpart's as a listener on the line heard it: PCM, signed 16-bit
little-endian, mono, at :data:`SAMPLE_RATE` samples a second, read in frames
of :data:`FRAME_SECONDS`, and kept as a WAV file. Everything else a spoken
episode holds is read from the two tracks (`package/tracks.py`).

**The timing** is read from the tracks by code, with no model
(:func:`~evenwhen.package.tracks.utterances`): the speech of each, as
utterances, each ``{"speaker", "started", "ended"}`` in seconds from the
episode's start, rounded to the millisecond. The overlaps and the silences
follow from the utterances of both (:func:`timed`).

**The turns** are the utterances of both in order of their start
(:func:`spoken_turns`): the counterpart's are messages, the agent's
responses. Their words are laid into them by their times, and a message's
or a response's text is its words joined with single spaces: the agent's
as the transcriber heard them, and the counterpart's as its own session
says it said them, wherever that played on the line, and as the
transcriber heard them where the two do not line up
(:mod:`~evenwhen.package.said_words`). A
call is placed in the agent's utterance whose span holds the moment it was
made, by the player's clock, else in the first that starts after it
(:func:`made_in`); calls made after the agent's last utterance make a
response with no text, and no timing, at the end. So a spoken episode is a
conversation as a text episode is, and the same requirement code reads it.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from evenwhen.authoring.reply import AGENT_SENDER, SIMULATED_USER_SENDER
from evenwhen.core.transcript import UNTRANSCRIBED, placed, text_of

#: The recording's format: samples a second, bytes a sample, one channel.
SAMPLE_RATE = 24_000
SAMPLE_WIDTH = 2
#: The length of a frame, the unit a track is read and sent in, and its
#: bytes.
FRAME_SECONDS = 0.02
FRAME_BYTES = int(SAMPLE_RATE * FRAME_SECONDS) * SAMPLE_WIDTH

#: Where the words of a turn came from: what the counterpart's session says
#: it said, or the transcriber.
SAID, TRANSCRIBER = "said", "transcriber"

#: Who speaks on a track, by the senders their turns are named for.
SPEAKERS = (AGENT_SENDER, SIMULATED_USER_SENDER)

#: A frame is speech where its energy is above this share of the energy of
#: the track's loudest frame, and above :data:`SPEECH_FLOOR`.
SPEECH_SHARE = 0.1
#: The least energy a frame of speech holds, as the root mean square of its
#: samples: a track no louder than this holds no speech.
SPEECH_FLOOR = 300.0
#: How long speech goes on after its last frame above the threshold, in
#: seconds: the hangover, which keeps the fading end of the last syllable,
#: quieter than the threshold, in the utterance. Chosen so that utterances
#: end where a neural voice activity detector and the transcriber's word
#: times put the end of speech. It ends sooner at a frame with no sound in
#: it (:func:`~evenwhen.package.tracks.soundless`): speech cut off there, as when the line drops
#: audio the agent cleared, has no fading end.
HANGOVER_SECONDS = 0.12

#: The least speech, in seconds, a stretch no word covers holds to be
#: transcribed again: shorter ones are mostly acknowledgements.
UNTRANSCRIBED_SECONDS = 0.5
#: How far the speech of a word reaches beyond the times the transcriber
#: gives it, in seconds, each side.
WORD_REACH_SECONDS = 0.2


def holds_a_mark(words: Sequence[Mapping[str, Any]]) -> bool:
    """Whether ``words``, as :func:`~evenwhen.core.transcript.marked` gives them, hold
    :data:`UNTRANSCRIBED`."""
    return any(word["text"] == UNTRANSCRIBED for word in words)


def unmarked(text: str) -> str:
    """A turn's text as a rule's code reads it: without
    :data:`UNTRANSCRIBED`, which is no word anyone said."""
    return " ".join(text.replace(UNTRANSCRIBED, " ").split()) if UNTRANSCRIBED in text else text


def timed(spoken: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Each utterance, in order, with the silence before it and its
    overlaps: ``silence_before``, from the end of the other speaker's latest
    utterance begun by its start to its start, ``0.0`` where it starts while
    the other is speaking or as the other starts, None where the other has
    said nothing before it; and
    ``overlaps``, each stretch ``[started, ended]`` where the other was
    speaking too."""
    held = []
    for one in spoken:
        others = [other for other in spoken if other["speaker"] != one["speaker"]]
        before = [other for other in others if other["started"] <= one["started"]]
        latest = max(before, key=lambda other: other["started"], default=None)
        silence = (None if latest is None
                   else round(max(0.0, one["started"] - latest["ended"]), 3))
        overlaps = [[max(one["started"], other["started"]), min(one["ended"], other["ended"])]
                    for other in others
                    if min(one["ended"], other["ended"]) > max(one["started"], other["started"])]
        held.append({**one, "silence_before": silence, "overlaps": overlaps})
    return held


def made_in(spans: Sequence[Mapping[str, Any]], at: float) -> int | None:
    """Which of ``spans``, the agent's utterances in order, each with its
    ``started`` and ``ended``, something the agent did at ``at`` belongs to:
    the one whose span holds that moment, else the first that starts after
    it; None where it is after the last."""
    return next((number for number, one in enumerate(spans)
                 if one["started"] <= at <= one["ended"] or one["started"] > at), None)


def spoken_turns(spoken: Sequence[Mapping[str, Any]], words: Sequence[Mapping[str, Any]],
                 calls: Sequence[Mapping[str, Any]],
                 instructions: Sequence[Mapping[str, Any]] = ()) -> list[dict[str, Any]]:
    """The turns a spoken episode's timing makes, as an episode's row holds
    them: each utterance, in order, a turn of its speaker's, its text its
    ``words`` (:func:`~evenwhen.package.said_words.turn_words`, with the
    marks :func:`~evenwhen.core.transcript.marked` adds) joined with single spaces, with its
    ``started``, ``ended``, ``silence_before`` and ``overlaps``
    (:func:`timed`), and ``words_from``, :data:`SAID` where its words are
    what the counterpart's session said and :data:`TRANSCRIBER` where they
    are the transcriber's. ``calls`` are the
    agent's calls, each with ``at``, when it was made, in seconds from the
    episode's start, in the order made: each is placed in the agent's
    utterance it was made in (:func:`made_in`), and those made after the
    agent's last utterance make a response with no text and no timing,
    placed by its first call's time. ``instructions`` are what the agent
    reported the operator told it, each ``{"text", "tools", "at"}``: a
    response carries the latest reported by its end, or by its first call
    where it has no timing."""
    timing = timed(spoken)
    held_words = placed(words, spoken)
    texts = [text_of(mine) for mine in held_words]
    agents = [at for at, one in enumerate(timing) if one["speaker"] == AGENT_SENDER]
    given: dict[int, list[Mapping[str, Any]]] = {at: [] for at in agents}
    after: list[Mapping[str, Any]] = []
    for call in sorted(calls, key=lambda one: one["at"]):
        into = made_in([timing[at] for at in agents], call["at"])
        (after if into is None else given[agents[into]]).append(call)
    held: list[tuple[float, dict[str, Any]]] = []
    for at, one in enumerate(timing):
        turn: dict[str, Any] = {"sender": one["speaker"], "status": "accepted", "text": texts[at]}
        if one["speaker"] == AGENT_SENDER:
            turn.update(_responded(given[at], instructions, one["ended"]))
        turn.update({name: one[name] for name in
                     ("started", "ended", "silence_before", "overlaps")})
        turn["words_from"] = (SAID if any(word.get("from") == SAID for word in held_words[at])
                              else TRANSCRIBER)
        held.append((one["started"], turn))
    if after:
        last = {"sender": AGENT_SENDER, "status": "accepted", "text": "",
                **_responded(after, instructions, after[0]["at"]),
                "started": None, "ended": None, "silence_before": None, "overlaps": None}
        held.append((after[0]["at"], last))
    held.sort(key=lambda one: one[0])
    return [turn for _, turn in held]


def _responded(calls: Sequence[Mapping[str, Any]], instructions: Sequence[Mapping[str, Any]],
               by: float) -> dict[str, Any]:
    """What a response of the agent's carries beside its text and timing:
    its calls, the instructions reported latest by ``by`` and the tools they
    give, and that it ended nothing."""
    told = [one for one in instructions if one["at"] <= by]
    latest = max(told, key=lambda one: one["at"]) if told else {}
    return {"calls": [dict(one) for one in calls], "instructions": latest.get("text", ""),
            "tools": list(latest.get("tools") or ()), "done": False}


def snapshot_points(turns: Sequence[Mapping[str, Any]],
                    taken: Sequence[float]) -> list[int]:
    """Where each snapshot of a spoken episode stands on its line, ``taken``
    the seconds from the episode's start each was taken at: before the
    point of that number. A snapshot stands after every call made before it
    was taken and before every call made after, and between two calls,
    after each message and response text that had ended when it was taken;
    the first stands at the start of the line and the last at its end."""
    times: list[float | None] = []
    calls: list[int] = []
    for turn in turns:
        for call in turn.get("calls") or () if turn.get("sender") == AGENT_SENDER else ():
            calls.append(len(times))
            times.append(call["at"])
        times.append(turn.get("ended"))
    points = []
    for at, when in enumerate(taken):
        if at == 0 or at == len(taken) - 1:
            points.append(0 if at == 0 else len(times))
            continue
        later = [point for point in calls if times[point] >= when]
        earlier = [point for point in calls if times[point] < when]
        point = earlier[-1] + 1 if earlier else 0
        end = later[0] if later else len(times)
        while point < end and times[point] is not None and times[point] <= when:
            point += 1
        points.append(point)
    return points


def clock(seconds: float) -> str:
    """A moment of an episode as a page and ``show`` write it: minutes, then
    seconds to the hundredth, ``0:03.20``."""
    hundredths = round(seconds * 100)
    return f"{hundredths // 6000}:{hundredths % 6000 // 100:02d}.{hundredths % 100:02d}"
