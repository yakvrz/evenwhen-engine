"""What a rule's code reads from a call's recording, on the developer's side: fetched from the
record of the run's calls (`package/call_record.py`) the first time a rule's code reads any of it,
and held as the same values Evenwhen's side reads (`package/call_readings.py`).

Where the command reaches no record of calls, nothing is at hand, and a read stops as it does on
a conversation whose recording is gone. A package whose code runs in a child process
(`package/child.py`) asks the process that started it, which reaches the record: the call
``call_record.readings``, its body ``{"run", "speech", "turn_silence", "cut_off"}``, the run by
its folder, and its answer the readings' JSON.
"""
from __future__ import annotations

import json
import threading
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from evenwhen.authoring.reading import Stopped
from evenwhen.package.call_readings import (
    CallReadings,
    Identified,
    Scored,
    SpokenNumber,
    readings_as_json,
    readings_from_json,
)
from evenwhen.package.call_record import reached_record
from evenwhen.package.recorded import (
    NO_RECORDING,
    NO_RECORDING_FOR_LANGUAGE,
    NO_RECORDING_FOR_NUMBERS,
    NO_RECORDING_FOR_SOUND,
)

#: The readings of a call where no record of calls is reached.
NOT_AT_HAND = CallReadings(NO_RECORDING, NO_RECORDING_FOR_LANGUAGE, NO_RECORDING_FOR_SOUND,
                           NO_RECORDING_FOR_NUMBERS)

#: The call a child process asks of the process that started it for a call's readings.
ASKED = "call_record.readings"


class FetchedReadings:
    """A call's readings, given by ``fetch`` the first time any of them is read, and held."""

    def __init__(self, fetch: Callable[[], CallReadings]) -> None:
        self._fetch = fetch
        self._held: CallReadings | None = None
        self._lock = threading.Lock()

    def _readings(self) -> CallReadings:
        with self._lock:
            if self._held is None:
                self._held = self._fetch()
            return self._held

    def agent_voice(self) -> tuple[Scored, ...]:
        return _read(self._readings().voice)

    def agent_language(self) -> tuple[Identified, ...]:
        return _read(self._readings().language)

    def person_sound(self) -> tuple[tuple[float, float], ...]:
        return _read(self._readings().sound)

    def agent_numbers(self) -> tuple[SpokenNumber, ...]:
        return _read(self._readings().numbers)


def _read(held: Any) -> Any:
    if isinstance(held, str):
        raise Stopped(held)
    return held


def readings_in(run: Path, speech: Mapping[str, Any], turn_silence: float | None,
                cut_off: Mapping[str, Any] | None) -> CallReadings:
    """The readings of a call of the run in the folder ``run``, from the record of its calls
    (:meth:`~evenwhen.package.call_record.CallRecord.readings`); :data:`NOT_AT_HAND` where the
    command reaches no record."""
    reached = reached_record(run)
    if reached is None:
        return NOT_AT_HAND
    record, run_id = reached
    return record.readings(run_id, speech, turn_silence, cut_off)


def asked_as_json(run: Path, speech: Mapping[str, Any], turn_silence: float | None,
                  cut_off: Mapping[str, Any] | None) -> str:
    """The body a child process asks a call's readings with."""
    return json.dumps({"run": str(run), "speech": speech, "turn_silence": turn_silence,
                       "cut_off": cut_off}, ensure_ascii=False, allow_nan=False)


def answered(body: str) -> str:
    """The answer to a child process's ask for a call's readings, ``body``: the readings' JSON
    (:func:`readings_in`)."""
    held = json.loads(body)
    return readings_as_json(readings_in(Path(held["run"]), held["speech"], held["turn_silence"],
                                        held["cut_off"]))


#: What gives the readings of a call of the run in a folder: its folder, its ``speech`` as its row
#: holds it, the silence that ends an utterance and how the test cut it off.
ReadingsOf = Callable[[Path, Mapping[str, Any], float | None, Mapping[str, Any] | None],
                      CallReadings]


def asking(ask: Callable[[str, str], str]) -> ReadingsOf:
    """A call's readings asked of the process that started this one through ``ask``, which takes
    the call's name and its body to its answer."""
    return lambda run, speech, turn_silence, cut_off: readings_from_json(
        ask(ASKED, asked_as_json(run, speech, turn_silence, cut_off)))
