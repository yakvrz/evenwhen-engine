"""The record of a run's calls read back in the engine's process (`package/call_record.py`), kept as
the simulated caller in the engine's process keeps it
(:class:`~evenwhen.episodes.call_in_process.InProcessCaller`): in the lab, in the run's own
folder.
"""
from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from evenwhen.authoring.reply import AGENT_SENDER, COUNTERPART_SENDER
from evenwhen.evaluation.read_again import read_again
from evenwhen.evaluation.run_records import RunRecords
from evenwhen.package.call_readings import CallReadings
from evenwhen.package.call_record import Timing
from evenwhen.package.recording_readings import RecordedCall, RecordingReadings, call_readings
from evenwhen.package.said_words import turn_words
from evenwhen.package.speech_measures import measured_in
from evenwhen.package.tracks import read_track, stereo, utterances


class InProcessCallRecord:
    """The record of a run's calls kept as ``records`` say: in the lab, in the run's own folder
    and in that of the run it was carried from."""

    def __init__(self, records: RunRecords) -> None:
        self.records = records

    def _tracks(self, run: str, recordings: Mapping[str, Any]) -> dict[str, bytes]:
        folder = self.records.of(run)
        return {speaker: read_track(folder / held["path"])
                for speaker, held in recordings.items()}

    def recording(self, run: str, recordings: Mapping[str, Any]) -> bytes:
        tracks = self._tracks(run, recordings)
        return stereo(tracks[AGENT_SENDER], tracks[COUNTERPART_SENDER])

    def measured(self, run: str, speech: Mapping[str, Any]) -> dict[str, Any]:
        return measured_in(self.records.of(run), speech)

    def timing(self, run: str, speech: Mapping[str, Any], turn_silence: float) -> Timing:
        tracks = self._tracks(run, speech["recordings"])
        again = utterances(tracks, turn_silence=turn_silence)
        return Timing(again, turn_words(speech["transcript"]["words"], speech["said"], again,
                                        tracks[COUNTERPART_SENDER]))

    def read_again(self, run: str, row: Mapping[str, Any], turn_silence: float
                   ) -> dict[str, Any]:
        return read_again(row, self.records.of(run), turn_silence)

    def readings(self, run: str, speech: Mapping[str, Any], turn_silence: float | None,
                 cut_off: Mapping[str, Any] | None) -> CallReadings:
        folder = self.records.of(run)
        tracks = {speaker: folder / held["path"] for speaker, held in speech["recordings"].items()}
        return call_readings(RecordingReadings(RecordedCall(speech, tracks, turn_silence, cut_off)))


def call_record(run: Path) -> InProcessCallRecord:
    """The record of the calls of the run in the folder ``run``, kept beside it."""
    return InProcessCallRecord(RunRecords.beside(run))
