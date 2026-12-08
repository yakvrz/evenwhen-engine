"""What the engine reads from a spoken conversation's recording for a rule's code, worked out
once each: the agent's voice compared across the call (`package/speakers.py`), the language
of each window of its speech (`package/languages.py`), where the person's track holds sound, and
the words the agent spoke where it said a number of four or more digits
(`package/spoken_numbers.py`). A package's own code reads them through the record of calls, all
four at once (:func:`call_readings`, `package/fetched_readings.py`).
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from evenwhen.authoring.reading import Stopped
from evenwhen.authoring.reply import AGENT_SENDER, SIMULATED_USER_SENDER
from evenwhen.core.endings import SNAPSHOT_FAILED
from evenwhen.package.call_readings import CallReadings, Identified, Scored, SpokenNumber
from evenwhen.package.languages import identified
from evenwhen.package.recorded import (
    NO_RECORDING,
    NO_RECORDING_FOR_LANGUAGE,
    NO_RECORDING_FOR_NUMBERS,
    NO_RECORDING_FOR_SOUND,
    Recorded,
)
from evenwhen.package.speakers import scored
from evenwhen.package.spoken import SAMPLE_RATE, SAMPLE_WIDTH
from evenwhen.package.spoken_numbers import spoken
from evenwhen.package.tracks import read_track, sounding


@dataclass(frozen=True)
class RecordedCall:
    """What the readings of a call need of it where no conversation is built: its ``speech``,
    as its row holds it, its tracks by speaker, the silence that ended each utterance, None
    where it isn't known, and how the test cut it off, None where it didn't."""

    speech: Mapping[str, Any]
    tracks: Mapping[str, Path]
    turn_silence: float | None
    cut_off: Mapping[str, Any] | None


class RecordingReadings:
    """What is read from the recording of the conversation ``recorded`` holds, its tracks found
    at its ``tracks``."""

    def __init__(self, recorded: Recorded | RecordedCall) -> None:
        self.recorded = recorded
        self._voice: tuple[Scored, ...] | None = None
        self._language: tuple[Identified, ...] | None = None
        self._numbers: tuple[SpokenNumber, ...] | None = None
        self._sound: tuple[tuple[float, float], ...] | None = None

    def agent_voice(self) -> tuple[Scored, ...]:
        """Each utterance of the agent's, by the transcriber's words, with how
        closely its voice, and that of each window of a long one, matches the
        rest of its speech in the call (`package/speakers.py`), worked out
        once; none where the episode keeps no speech, as a text one does. Of a
        call a snapshot of the operator's systems truncated, the words and the
        track up to the last snapshot, where what is judged of it ends
        (:func:`judged_turns`). Where the recording, or the silence that ends
        an utterance, isn't at hand, the read stops the run
        (:data:`NO_RECORDING`)."""
        if self._voice is None:
            if self.recorded.speech is None:
                self._voice = ()
            else:
                pcm, words = self._agent_speech(NO_RECORDING)
                self._voice = tuple(scored(pcm, words, apart=self.recorded.turn_silence))
        return self._voice

    def agent_language(self) -> tuple[Identified, ...]:
        """Each window of the agent's utterances long enough to identify, by
        the transcriber's words, with the probability of each language in it
        (`package/languages.py`), worked out once; none where the episode keeps
        no speech, as a text one does. Of a call a snapshot truncated, the
        words and the track up to the last snapshot, as :meth:`agent_voice`
        reads them. Where the recording, or the silence that ends an utterance,
        isn't at hand, the read stops the run (:data:`NO_RECORDING_FOR_LANGUAGE`)."""
        if self._language is None:
            if self.recorded.speech is None:
                self._language = ()
            else:
                pcm, words = self._agent_speech(NO_RECORDING_FOR_LANGUAGE)
                self._language = tuple(identified(pcm, words, apart=self.recorded.turn_silence))
        return self._language

    def agent_numbers(self) -> tuple[SpokenNumber, ...]:
        """Each number of four or more digits the agent said, by the transcriber's words, with
        the words a speech recogniser heard on its track there (`package/spoken_numbers.py`),
        worked out once; none where the episode keeps no speech, as a text one does. Of a call a
        snapshot truncated, the words and the track up to the last snapshot, as
        :meth:`agent_voice` reads them. Where the recording, or the silence that ends an
        utterance, isn't at hand, the read stops the run (:data:`NO_RECORDING_FOR_NUMBERS`)."""
        if self._numbers is None:
            if self.recorded.speech is None:
                self._numbers = ()
            else:
                pcm, words = self._agent_speech(NO_RECORDING_FOR_NUMBERS)
                self._numbers = tuple(spoken(pcm, words, apart=self.recorded.turn_silence))
        return self._numbers

    def person_sound(self) -> tuple[tuple[float, float], ...]:
        """Each stretch of the counterpart's track that holds speech, its frames of speech and
        their hangover (:func:`~evenwhen.package.tracks.speech_frames`), with no pause bridged,
        ``(started, ended)`` in seconds from the episode's start, worked out once; none where the
        episode keeps no speech, as a text one does. Where the track isn't at hand, the read stops
        the run (:data:`NO_RECORDING_FOR_SOUND`)."""
        if self._sound is None:
            if self.recorded.speech is None:
                self._sound = ()
            else:
                if not _at_hand(self.recorded.tracks, SIMULATED_USER_SENDER):
                    raise Stopped(NO_RECORDING_FOR_SOUND)
                track = self.recorded.tracks[SIMULATED_USER_SENDER]
                self._sound = tuple(sounding(read_track(track)))
        return self._sound

    def _agent_speech(self, missing: str) -> tuple[bytes, list[Mapping[str, Any]]]:
        """The agent's track and the transcriber's words of a spoken episode,
        up to the last snapshot where one truncated it; a read stopped, saying
        ``missing``, where the track or the silence that ends an utterance
        isn't at hand."""
        if not _at_hand(self.recorded.tracks, AGENT_SENDER) or self.recorded.turn_silence is None:
            raise Stopped(missing)
        pcm = read_track(self.recorded.tracks[AGENT_SENDER])
        words = list(self.recorded.speech["transcript"]["words"])
        if self.recorded.cut_off is not None and self.recorded.cut_off["by"] == SNAPSHOT_FAILED:
            until = self.recorded.cut_off["at"]
            pcm = pcm[:int(until * SAMPLE_RATE) * SAMPLE_WIDTH]
            words = [word for word in words if float(word["ended"]) <= until]
        return pcm, words


def _at_hand(tracks: Mapping[str, Path], speaker: str) -> bool:
    """Whether the track of ``speaker`` is named and its file is there."""
    return speaker in tracks and Path(tracks[speaker]).is_file()


def call_readings(read: RecordingReadings) -> CallReadings:
    """All four readings of ``read``'s call, each why the read stopped where it did."""
    return CallReadings(_or_why(read.agent_voice), _or_why(read.agent_language),
                        _or_why(read.person_sound), _or_why(read.agent_numbers))


def _or_why(reading: Callable[[], Any]) -> Any:
    try:
        return reading()
    except Stopped as stopped:
        return stopped.reason
