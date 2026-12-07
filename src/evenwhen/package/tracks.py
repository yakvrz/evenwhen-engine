"""A call's recording as code reads it, with no model: its two tracks as WAV files, the energy of
each frame, which frames are speech, the utterances read from them, and where a transcript's
words leave speech uncovered. The format and the frame are those `package/spoken.py` names.
"""
from __future__ import annotations

import array
import io
import math
import sys
import wave
from collections.abc import Mapping, Sequence
from itertools import zip_longest
from pathlib import Path
from typing import Any

from evenwhen.core.report_format import counted
from evenwhen.package.spoken import (
    FRAME_BYTES,
    FRAME_SECONDS,
    HANGOVER_SECONDS,
    SAMPLE_RATE,
    SAMPLE_WIDTH,
    SPEAKERS,
    SPEECH_FLOOR,
    SPEECH_SHARE,
    UNTRANSCRIBED_SECONDS,
    WORD_REACH_SECONDS,
)


def wav(pcm: bytes, channels: int = 1) -> bytes:
    """``pcm``, ``channels`` channels in the recording's format, their
    samples interleaved, as the bytes of a WAV file."""
    held = io.BytesIO()
    with wave.open(held, "wb") as track:
        track.setnchannels(channels)
        track.setsampwidth(SAMPLE_WIDTH)
        track.setframerate(SAMPLE_RATE)
        track.writeframes(pcm)
    return held.getvalue()


def stereo(left: bytes, right: bytes) -> bytes:
    """Two tracks in the recording's format as the bytes of one WAV file of
    two channels, ``left`` the first and ``right`` the second, sample for
    sample, the shorter padded with silence: one file plays both, and the
    two cannot drift apart."""
    one, other = samples(left), samples(right)
    length = max(len(one), len(other))
    one.extend([0] * (length - len(one)))
    other.extend([0] * (length - len(other)))
    both = array.array("h", bytes(2 * length * SAMPLE_WIDTH))
    both[0::2], both[1::2] = one, other
    if sys.byteorder == "big":
        both.byteswap()
    return wav(both.tobytes(), channels=2)


def write_track(path: str | Path, pcm: bytes) -> None:
    """Write one track, ``pcm`` in the recording's format, as a WAV file."""
    Path(path).write_bytes(wav(pcm))


def read_track(path: str | Path) -> bytes:
    """One track, its PCM, read from its WAV file; a file in another
    format is refused, naming it."""
    with wave.open(str(path), "rb") as track:
        shape = (track.getnchannels(), track.getsampwidth(), track.getframerate())
        if shape != (1, SAMPLE_WIDTH, SAMPLE_RATE):
            raise ValueError(f"{path} has {counted(shape[0], 'channel')} of {8 * shape[1]}-bit "
                             f"samples at {shape[2]} a second, and a track must be one channel of "
                             f"{8 * SAMPLE_WIDTH}-bit samples at {SAMPLE_RATE}")
        return track.readframes(track.getnframes())


def seconds_of(pcm: bytes) -> float:
    """How long a track lasts, in seconds, to the millisecond."""
    return round(len(pcm) / (SAMPLE_RATE * SAMPLE_WIDTH), 3)


def samples(pcm: bytes) -> array.array[int]:
    """A track's samples, in order, each a signed integer."""
    held = array.array("h")
    held.frombytes(pcm[:len(pcm) - len(pcm) % SAMPLE_WIDTH])
    if sys.byteorder == "big":
        held.byteswap()
    return held


def energies(pcm: bytes) -> list[float]:
    """The energy of each whole frame of a track, in order: the root mean
    square of its samples."""
    held = samples(pcm)
    each = FRAME_BYTES // SAMPLE_WIDTH
    return [math.sqrt(sum(one * one for one in held[at:at + each]) / each)
            for at in range(0, len(held) - each + 1, each)]


def soundless(energy: Sequence[float]) -> list[bool]:
    """Whether each frame of a track, ``energy`` the energy of each
    (:func:`energies`), holds no sound at all: every sample is zero, as where
    the line filled the track, or the audio stopped."""
    return [one == 0.0 for one in energy]


def speaking(energy: Sequence[float]) -> list[bool]:
    """Whether each frame of a track, ``energy`` the energy of each
    (:func:`energies`), is speech: its energy is above :data:`SPEECH_SHARE`
    of the energy of the track's loudest frame, and above
    :data:`SPEECH_FLOOR`."""
    threshold = max(SPEECH_FLOOR, SPEECH_SHARE * max(energy, default=0.0))
    return [one > threshold for one in energy]


def silent_frames(seconds: float) -> int:
    """How many whole frames make a silence of at least ``seconds``: speech
    separated by fewer is one utterance, and the player takes a turn as over
    once the agent has been silent for this many."""
    return math.ceil(round(seconds / FRAME_SECONDS, 6))


def hangover_frames() -> int:
    """How many whole frames the hangover holds after a frame of speech
    (:data:`HANGOVER_SECONDS`)."""
    return round(HANGOVER_SECONDS / FRAME_SECONDS)


def hangover_end(at: int, others: Sequence[bool], quiet: Sequence[bool] = ()) -> int:
    """The frame after the hangover of a frame of speech at ``at``: the
    hangover's frames on (:func:`hangover_frames`), up to the first of them
    with no sound, ``quiet`` whether each frame of the speaker's own track
    holds none (:func:`soundless`), since speech cut off has no fading end;
    and where the other side is silent at ``at`` and starts to speak within
    them, ``others`` whether it speaks in each frame, the frame it starts at:
    the fading end of one side's word is not held over the other side's
    first words. Where the other side is already speaking at ``at``, the two
    overlap and the hangover runs on over the other side's speech."""
    until = at + 1 + hangover_frames()
    until = next((frame for frame in range(at + 1, min(until, len(quiet))) if quiet[frame]),
                 until)
    if at < len(others) and others[at]:
        return until
    return next((frame for frame in range(at + 1, min(until, len(others))) if others[frame]),
                until)


def utterances(tracks: Mapping[str, bytes], *, turn_silence: float) -> list[dict[str, Any]]:
    """The utterances of each speaker read from its track, ``tracks`` by
    speaker: the frames of speech (:func:`speaking`), each followed by its
    hangover (:func:`hangover_end`), which ends at a frame with no sound
    (:func:`soundless`), and those separated by fewer frames of
    silence than make ``turn_silence`` (:func:`silent_frames`) after it one
    utterance. An utterance starts at its first frame of speech and ends
    after its last frame's hangover, or where the track ends. Each is
    ``{"speaker", "started", "ended"}``, in seconds from the episode's start,
    rounded to the millisecond, in order of their start, the agent's first
    of two that start together."""
    found = []
    silent = silent_frames(turn_silence)
    energy = {speaker: energies(pcm) for speaker, pcm in tracks.items()}
    spoken = {speaker: speaking(held) for speaker, held in energy.items()}
    for speaker, frames in spoken.items():
        quiet = soundless(energy[speaker])
        others = [any(held) for held in zip_longest(
            *(theirs for who, theirs in spoken.items() if who != speaker), fillvalue=False)]
        held: list[int] | None = None
        for at, speaks in enumerate(frames):
            if not speaks:
                continue
            until = min(len(frames), hangover_end(at, others, quiet))
            if held is not None and at - held[1] < silent:
                held[1] = until
                continue
            if held is not None:
                found.append((speaker, *held))
            held = [at, until]
        if held is not None:
            found.append((speaker, *held))
    order = {speaker: at for at, speaker in enumerate(SPEAKERS)}
    found.sort(key=lambda one: (one[1], order.get(one[0], len(order))))
    return [{"speaker": speaker, "started": round(first * FRAME_SECONDS, 3),
             "ended": round(last * FRAME_SECONDS, 3)} for speaker, first, last in found]


def speech_frames(pcm: bytes) -> list[bool]:
    """Whether each whole frame of a track is speech (:func:`speaking`) or
    its hangover (:func:`hangover_frames`), which ends at a frame with no
    sound (:func:`soundless`)."""
    hangover, last = hangover_frames(), None
    energy = energies(pcm)
    held = []
    for at, (spoken, quiet) in enumerate(zip(speaking(energy), soundless(energy), strict=True)):
        last = at if spoken else None if quiet else last
        held.append(last is not None and at - last <= hangover)
    return held


def sounding(pcm: bytes) -> list[tuple[float, float]]:
    """Each stretch of a track that holds speech, its frames of speech and their hangover
    (:func:`speech_frames`), with no pause bridged, ``(started, ended)`` in seconds, in order."""
    held: list[tuple[float, float]] = []
    first: int | None = None
    frames = speech_frames(pcm)
    for at, speech in enumerate([*frames, False]):
        if speech and first is None:
            first = at
        elif not speech and first is not None:
            held.append((round(first * FRAME_SECONDS, 3), round(at * FRAME_SECONDS, 3)))
            first = None
    return held


def untranscribed(pcm: bytes, words: Sequence[Mapping[str, Any]], *,
                  turn_silence: float) -> list[tuple[float, float]]:
    """The stretches of a track's speech that none of its transcript's
    ``words`` cover, each ``(started, ended)`` in seconds, in order: its
    frames of speech and their hangover, as :func:`utterances` reads them,
    outside every word widened by :data:`WORD_REACH_SECONDS` each side;
    those separated by fewer frames than make ``turn_silence`` one stretch;
    and of these, each holding at least :data:`UNTRANSCRIBED_SECONDS` of
    such frames."""
    left = speech_frames(pcm)
    for word in words:
        first = max(0, math.floor((word["started"] - WORD_REACH_SECONDS) / FRAME_SECONDS))
        after = min(len(left), math.ceil((word["ended"] + WORD_REACH_SECONDS) / FRAME_SECONDS))
        left[first:after] = [False] * max(0, after - first)
    silent = silent_frames(turn_silence)
    least = math.ceil(round(UNTRANSCRIBED_SECONDS / FRAME_SECONDS, 6))
    found: list[list[int]] = []
    for at, held in enumerate(left):
        if not held:
            continue
        if found and at - found[-1][1] < silent:
            found[-1][1] = at + 1
            found[-1][2] += 1
        else:
            found.append([at, at + 1, 1])
    return [(round(first * FRAME_SECONDS, 3), round(after * FRAME_SECONDS, 3))
            for first, after, count in found if count >= least]


def ended_within(words: Sequence[Mapping[str, Any]], spoken: Sequence[Mapping[str, Any]], *,
                 turn_silence: float) -> list[dict[str, Any]]:
    """A track's transcript, ``words``, with each word that runs on past the utterance it is in
    by ``turn_silence`` or more ending where that utterance ends, ``spoken`` the track's
    utterances: the one whose span holds the word's start, or else the first that starts after it
    and before the word ends. Its speaker was silent that long after the utterance, long enough to
    end it, so the transcriber put the word's end over silence, and often over the next
    utterance, where no word of it was said. A word that ends sooner than that after its
    utterance, as the transcriber's last word of one often does, and a word in no utterance, are
    as given."""
    held = []
    for word in words:
        into = next((one for one in spoken if one["started"] <= word["started"] < one["ended"]
                     or word["started"] < one["started"] < word["ended"]), None)
        held.append({**word, "ended": into["ended"]}
                    if into is not None and word["ended"] - into["ended"] >= turn_silence
                    else dict(word))
    return held
