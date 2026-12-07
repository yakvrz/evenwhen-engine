"""What Evenwhen's side reads from a call's recording for a rule's code, as plain data, and its
JSON form: the agent's voice by utterance (`package/speakers.py`), the language of each window of
its speech (`package/languages.py`), the stretches where the person's track holds sound, and the
words the agent spoke where it said a number of four or more digits (`package/spoken_numbers.py`).
Each of the four is the values read, or why it can't be read, which stops a read of it.

Their JSON is one object::

    {"voice": [{"started", "ended", "similarity", "windows": [{"started", "ended",
                                                               "similarity"}]}] | {"stopped"},
     "language": [{"utterance", "started", "ended", "languages"}] | {"stopped"},
     "sound": [[<started>, <ended>]] | {"stopped"},
     "numbers": [{"started", "ended", "transcribed", "digits", "before", "heard",
                  "words": [<word>] | null}] | {"stopped"}}
"""
from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass
from typing import Any

from evenwhen.authoring.reading import Stopped
from evenwhen.core.json_contracts import parse_json_object, require_exact_fields


@dataclass(frozen=True)
class Window:
    """One window of an utterance: when it started and ended, in seconds from the
    conversation's start, and how closely its voice matches the rest of the
    agent's speech in the call, as a cosine similarity."""

    started: float
    ended: float
    similarity: float


@dataclass(frozen=True)
class Scored:
    """One utterance of the agent's: when it started and ended, by the
    transcriber's words, in seconds from the conversation's start, how closely
    its voice matches the rest of the agent's speech in the call, as a cosine
    similarity, None where it isn't compared, and its windows, in order, none
    where it is shorter than :data:`~evenwhen.package.speakers.WINDOWED_SECONDS` or isn't
    compared."""

    started: float
    ended: float
    similarity: float | None
    windows: tuple[Window, ...] = ()


@dataclass(frozen=True)
class Identified:
    """One window of an utterance of the agent's: which utterance it is part of,
    numbered from 1 among all of the agent's utterances in the call, when the
    window started and ended, in seconds from the conversation's start, and the
    probability of each language the model knows, by name."""

    utterance: int
    started: float
    ended: float
    languages: Mapping[str, float]


@dataclass(frozen=True)
class SpokenNumber:
    """One number of four or more digits the agent said, by the transcriber's words: when its
    first word started and its last ended, in seconds from the conversation's start, its words
    as the transcriber wrote them, its digits, the agent's words just before it as the
    transcriber wrote them, every word the speech recogniser heard on the stretch of the agent's
    track around it, None for an amount of money or a year in a date, which aren't heard, and of
    those the ones that say the number, None where they don't hold it."""

    started: float
    ended: float
    transcribed: str
    digits: str
    before: str
    heard: str | None
    words: tuple[str, ...] | None

    def said(self) -> tuple[str, ...]:
        """The words heard that say the number. Where they don't hold it, how it was said can't
        be told: reading it stops the rule's function and leaves the rest of the rule on can't
        tell."""
        if self.heard is None:
            raise Stopped(f"the number from {self.started:.2f} to {self.ended:.2f} seconds into "
                          "the call is an amount of money or a year in a date, which isn't heard")
        if self.words is None:
            raise Stopped(f"the words heard from {self.started:.2f} to {self.ended:.2f} seconds "
                          f"into the call, \"{self.heard}\", don't hold the number the transcript "
                          f"gives there, {self.transcribed.rstrip('.,;:?!')}, so how it was said "
                          "can't be "
                          "told")
        return self.words


@dataclass(frozen=True)
class CallReadings:
    """What is read from one call's recording: the agent's utterances with how closely each
    matches its voice, the windows of its speech with the language of each, each stretch of the
    person's track that holds sound, ``(started, ended)`` in seconds from the call's start, and
    each number of four or more digits the agent said with the words heard there; each of them
    why it can't be read, where it can't."""

    voice: tuple[Scored, ...] | str
    language: tuple[Identified, ...] | str
    sound: tuple[tuple[float, float], ...] | str
    numbers: tuple[SpokenNumber, ...] | str


def _part(value: Any, held: Callable[[Any], Any]) -> Any:
    return {"stopped": value} if isinstance(value, str) else [held(one) for one in value]


def readings_as_json(readings: CallReadings) -> str:
    """``readings`` as JSON text."""
    return json.dumps({"voice": _part(readings.voice, asdict),
                       "language": _part(readings.language, asdict),
                       "sound": _part(readings.sound, list),
                      "numbers": _part(readings.numbers, asdict)},
                      ensure_ascii=False, allow_nan=False)


def _read(held: Any, one: Callable[[Any], Any], what: str) -> Any:
    if isinstance(held, dict):
        require_exact_fields(held, {"stopped"}, what)
        return str(held["stopped"])
    return tuple(one(item) for item in held)


def _scored(held: Mapping[str, Any]) -> Scored:
    require_exact_fields(held, {"started", "ended", "similarity", "windows"}, "an utterance")
    return Scored(held["started"], held["ended"], held["similarity"],
                  tuple(Window(**window) for window in held["windows"]))


def _identified(held: Mapping[str, Any]) -> Identified:
    require_exact_fields(held, {"utterance", "started", "ended", "languages"},
                         "a window of the agent's speech")
    return Identified(**held)


def _spoken(held: Mapping[str, Any]) -> SpokenNumber:
    require_exact_fields(held, {"started", "ended", "transcribed", "digits", "before", "heard",
                                "words"}, "a number the agent said")
    words = held["words"]
    return SpokenNumber(**{**held, "words": None if words is None else tuple(words)})


def readings_from_json(text: str) -> CallReadings:
    """What is read from a call's recording, from its JSON text."""
    held = parse_json_object(text, "the call's readings")
    require_exact_fields(held, {"voice", "language", "sound", "numbers"}, "the call's readings")
    return CallReadings(
        _read(held["voice"], _scored, "the agent's voice"),
        _read(held["language"], _identified, "the agent's language"),
        _read(held["sound"], lambda one: (float(one[0]), float(one[1])), "the person's sound"),
        _read(held["numbers"], _spoken, "the numbers the agent said"))
