"""The record of a run's calls, as the developer's side reads it back: the recording, fetched to be
played, the built-in measures read from it, its timing read again, what a rule's code reads from
it (`package/call_readings.py`), and the row of a call recorded under an earlier episode schema
read again. The record stays with whoever conducted the calls
(`episodes/call_interface.py`), which keeps it by run; every value here is plain data, with a JSON
form (`episodes/call_json.py`, `package/call_readings.py`). The record in the engine's process is
:class:`~evenwhen.evaluation.call_record_in_process.InProcessCallRecord`. While a command runs,
the engine reaches the record its caller supplies (:func:`used`, :func:`call_record`).
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from evenwhen.core.contracts import LINEAGE_FILE
from evenwhen.core.data import read_json_object_or_none
from evenwhen.core.supplied import Supplied
from evenwhen.package.call_readings import CallReadings


@dataclass(frozen=True)
class Timing:
    """A call's timing read again from its recording: its utterances, and the words its turns
    read."""

    utterances: list[dict[str, Any]]
    words: list[dict[str, Any]]


class CallRecord(Protocol):
    """A run's calls as the record of them is read back, each named by the run's identifier and
    by the ``recordings`` its row's speech names."""

    def recording(self, run: str, recordings: Mapping[str, Any]) -> bytes:
        """The call's recording as one WAV file of two channels, the agent's track on the left
        and the simulated user's on the right."""
        ...

    def measured(self, run: str, speech: Mapping[str, Any]) -> dict[str, Any]:
        """The call's built-in measures (`package/speech_figures.py`), ``speech`` as its row
        holds it."""
        ...

    def timing(self, run: str, speech: Mapping[str, Any], turn_silence: float) -> Timing:
        """The call's timing read again from its recording with ``turn_silence``."""
        ...

    def read_again(self, run: str, row: Mapping[str, Any], turn_silence: float
                   ) -> dict[str, Any]:
        """The row of a call recorded under an earlier episode schema, its timing read again
        from its recording with ``turn_silence``."""
        ...

    def readings(self, run: str, speech: Mapping[str, Any], turn_silence: float | None,
                 cut_off: Mapping[str, Any] | None) -> CallReadings:
        """What a rule's code reads from the call's recording, ``speech`` as its row holds it,
        its utterances ended by ``turn_silence``, and read up to the last snapshot where a
        snapshot that failed cut it off (``cut_off``,
        :func:`~evenwhen.core.endings.cut_off`)."""
        ...


#: What gives the record of the calls of the run in a folder.
CallRecordOf = Callable[[Path], CallRecord]

_RECORD: Supplied[CallRecordOf] = Supplied(
    "this install reaches no record of calls, which Evenwhen's service holds, so it can't read "
    "a call's recording")

#: Reach the record of calls a function gives while a block runs; the one reached before where
#: it is None.
used = _RECORD.used


def call_record(run: Path) -> tuple[CallRecord, str]:
    """The record of the calls of the run in the folder ``run``, and the identifier of the run
    its calls were recorded under, which names them there (:func:`calls_run`); refused where the
    command reaches no record."""
    return _RECORD.reached()(Path(run)), calls_run(Path(run))


def reached_record(run: Path) -> tuple[CallRecord, str] | None:
    """:func:`call_record`, None where the command reaches no record."""
    record_of = _RECORD.in_use()
    return None if record_of is None else (record_of(Path(run)), calls_run(Path(run)))


def calls_run(run: Path) -> str:
    """The identifier of the run whose calls the run in the folder ``run`` holds, as its lineage
    gives it: the run's own; or, for a run carried from another, which plays no call, the one
    its source's calls were recorded under, followed through the source's folder while it is
    there; ``""`` where the lineage gives none."""
    lineage = read_json_object_or_none(run / LINEAGE_FILE) or {}
    carried = lineage.get("carried") or {}
    if not carried:
        return str(lineage.get("run_id") or "")
    source = Path(str(carried.get("from") or ""))
    held = read_json_object_or_none(source / LINEAGE_FILE) if carried.get("from") else None
    if held is not None and source != run and held.get("run_id") == carried.get("run_id"):
        return calls_run(source)
    return str(carried.get("run_id") or "")


def measured_in(run: Path, speech: Mapping[str, Any]) -> dict[str, Any]:
    """The built-in measures of a call of the run in the folder ``run``, ``speech`` as its row
    holds it, from the record of the run's calls (:meth:`CallRecord.measured`)."""
    record, run_id = call_record(run)
    return record.measured(run_id, speech)
