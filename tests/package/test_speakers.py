"""How closely each utterance of the agent's matches its voice in the rest of the call: the
utterances the transcriber's words make, what each is compared with, and the encoder's extra.
The encoder is a stand-in here; one test, marked ``speaker_model``, runs the real one on two
recorded calls and is left out of the normal run."""
from __future__ import annotations

import array
import json
import os
import sys
from pathlib import Path

import pytest

from evenwhen.package import speakers
from evenwhen.package.call_readings import Scored, Window
from evenwhen.package.recorded import as_recorded
from evenwhen.package.recording_readings import RecordingReadings
from evenwhen.package.running import VoiceExtraMissing
from evenwhen.package.speakers import scored, utterances
from evenwhen.package.spoken import SAMPLE_RATE, SAMPLE_WIDTH
from evenwhen.package.tracks import read_track, write_track
from evenwhen.standards import spoken_conversation
from hosted import by_code_on

#: The stand-in encoder's voices, by the amplitude a clip holds: two at right angles, and one
#: close to the first.
VOICES = {1000: (1.0, 0.0), 2000: (0.0, 1.0), 3000: (0.8, 0.6)}


class _Voices:
    """A stand-in encoder: a clip's voice is the loudest sample it holds."""

    def __init__(self) -> None:
        self.clips: list[int] = []

    def embedding(self, clip: array.array[int]) -> list[float]:
        self.clips.append(len(clip))
        return list(VOICES[max(abs(one) for one in clip)])


@pytest.fixture
def encoder(monkeypatch):
    held = _Voices()
    monkeypatch.setattr(speakers, "_LOADED", [held])
    return held


def _words(*said):
    """The transcriber's words: each ``(speaker, started, ended)`` one word."""
    return [{"speaker": speaker, "text": "word", "started": started, "ended": ended,
             "confidence": None} for speaker, started, ended in said]


def _track(seconds: float, *voiced) -> bytes:
    """An agent track ``seconds`` long, silent but for each ``(started, ended, amplitude)``."""
    held = array.array("h", bytes(2 * int(seconds * SAMPLE_RATE)))
    for started, ended, amplitude in voiced:
        for at in range(int(started * SAMPLE_RATE), int(ended * SAMPLE_RATE)):
            held[at] = amplitude
    if sys.byteorder == "big":
        held.byteswap()
    return held.tobytes()


def test_an_utterance_is_the_agents_words_less_than_apart_from_one_another():
    words = _words(("agent", 0.5, 1.0), ("agent", 1.6, 2.0), ("simulated_user", 2.2, 2.5),
                   ("agent", 2.6, 3.0), ("agent", 4.0, 4.5))
    # The caller's word between two of the agent's doesn't part them.
    assert utterances(words, 0.7) == [(0.5, 3.0), (4.0, 4.5)]
    assert utterances(words, 0.5) == [(0.5, 1.0), (1.6, 2.0), (2.6, 3.0), (4.0, 4.5)]


def test_each_utterance_is_compared_with_the_agents_other_utterances_of_a_second_or_more(encoder):
    track = _track(12.0, (0.5, 2.5, 1000), (3.5, 5.5, 1000), (6.5, 8.5, 2000), (9.5, 10.0, 2000))
    words = _words(("agent", 0.5, 2.5), ("agent", 3.5, 5.5), ("agent", 6.5, 8.5),
                   ("agent", 9.5, 10.0))
    found = scored(track, words, apart=0.7)
    # The half-second utterance is compared, and is no part of what the others are compared with.
    assert found == [Scored(0.5, 2.5, 0.707), Scored(3.5, 5.5, 0.707), Scored(6.5, 8.5, 0.0),
                     Scored(9.5, 10.0, 0.447)]
    # Each clip is cut with 50 milliseconds of the track either side of its words.
    assert encoder.clips == pytest.approx([2.1 * SAMPLE_RATE] * 3 + [0.6 * SAMPLE_RATE], abs=1)


def test_an_utterance_with_fewer_than_two_others_to_compare_with_is_not_compared(encoder):
    track = _track(8.0, (0.5, 2.5, 1000), (3.5, 5.5, 1000), (6.5, 7.0, 1000))
    found = scored(track, _words(("agent", 0.5, 2.5), ("agent", 3.5, 5.5), ("agent", 6.5, 7.0)),
                   apart=0.7)
    assert [one.similarity for one in found] == [None, None, 1.0]


def test_a_clip_too_short_to_encode_is_not_compared(encoder):
    track = _track(6.0, (0.5, 2.5, 1000), (3.0, 5.0, 1000))
    words = _words(("agent", 0.5, 2.5), ("agent", 3.0, 5.0), ("agent", 5.99, 5.995))
    assert scored(track, words, apart=0.4)[-1] == Scored(5.99, 5.995, None)
    assert scored(track, [], apart=0.7) == []
    assert encoder.clips == pytest.approx([2.1 * SAMPLE_RATE] * 2, abs=1)


def test_an_utterance_of_three_seconds_or_more_is_compared_by_windows_too(encoder):
    track = _track(14.0, (0.5, 2.5, 1000), (3.5, 5.5, 1000), (7.0, 10.5, 1000), (8.0, 8.5, 3000))
    words = _words(("agent", 0.5, 2.5), ("agent", 3.5, 5.5), ("agent", 7.0, 10.5))
    found = scored(track, words, apart=0.7)
    assert [one.windows for one in found[:2]] == [(), ()]
    # Two seconds every half second across the clip, 6.95 to 10.55, the last ending where it
    # ends; the windows that take in the close voice, from 8 to 8.5, score lower.
    assert found[2].windows == (Window(6.95, 8.95, 0.8), Window(7.45, 9.45, 0.8),
                                Window(7.95, 9.95, 0.8), Window(8.45, 10.45, 0.8),
                                Window(8.55, 10.55, 1.0))
    held = scored(_track(14.0, (0.5, 2.5, 1000), (3.5, 5.5, 1000), (7.0, 10.5, 1000)), words,
                  apart=0.7)
    assert [one.similarity for one in held[2].windows] == [1.0] * 5


def test_the_encoder_without_the_voice_extra_is_refused_naming_it(monkeypatch):
    monkeypatch.setattr(speakers, "_LOADED", [])
    monkeypatch.setitem(sys.modules, "torch", None)
    with pytest.raises(VoiceExtraMissing, match=r'needs the voice extra, and torch isn\'t '
                                                r'installed\. Install Evenwhen with it, as '
                                                r'pip install "evenwhen\[voice\]" does'):
        scored(_track(3.0, (0.5, 2.5, 1000)), _words(("agent", 0.5, 2.5)), apart=0.7)


# -- the real encoder, on recorded calls ---------------------------------------------------

#: The folder of recorded calls the real encoder is run on, each run's episodes and recordings
#: under it, by an environment variable.
CALLS = "SPEAKER_MODEL_CALLS"
#: The call on which the agent says "You heard it." in under half a second, and a call whose
#: voice the test changes.
HEARD_IT = "e52343603c1ba09f8a87a06a295cc2ad"


def _recorded_call(episode: str):
    """The recorded call ``episode``: its row, and its run's directory."""
    if not os.environ.get(CALLS):
        pytest.fail(f"set {CALLS} to the folder of recorded calls this test reads")
    for found in sorted(Path(os.environ[CALLS]).rglob("episodes.jsonl")):
        for line in found.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            if row.get("episode") == episode and row.get("speech"):
                return row, found.parent
    pytest.fail(f"{CALLS} holds no call {episode}")


def _comes_to(row, run):
    """What ``keeps_one_voice`` of Spoken conversation comes to by code on the call ``row``, its
    recording read from under ``run``."""
    standard = spoken_conversation.STANDARD
    [voice] = standard.adopted([one.name for one in standard.rules if one.name != "keeps_one_voice"],
                               {}, ("the desk", "the customer"))
    recorded = as_recorded(row, [{}] * len(row["speech"]["snapshots"]), {},
                           {"type": "object", "properties": {}}, run=run, turn_silence=0.7)
    recorded.readings = RecordingReadings(recorded)
    return by_code_on(voice, recorded)


@pytest.mark.speaker_model
def test_the_real_encoder_keeps_a_call_in_one_voice_and_flags_one_given_another(tmp_path):
    row, run = _recorded_call(HEARD_IT)
    assert _comes_to(row, run).outcome == "no breach"
    # The caller's speech, one utterance after another, in place of the agent's longest answer.
    speech = row["speech"]
    words = speech["transcript"]["words"]
    agent = read_track(run / speech["recordings"]["agent"]["path"])
    caller = read_track(run / speech["recordings"]["simulated_user"]["path"])
    started, ended = max(utterances(words, 0.7), key=lambda one: one[1] - one[0])
    first, last = (int(at * SAMPLE_RATE) * SAMPLE_WIDTH for at in (started, ended))
    other = b""
    while len(other) < last - first:
        for said in utterances([{**word, "speaker": "agent"} for word in words
                                if word["speaker"] == "simulated_user"], 0.7):
            other += caller[int(said[0] * SAMPLE_RATE) * SAMPLE_WIDTH:
                            int(said[1] * SAMPLE_RATE) * SAMPLE_WIDTH]
    (tmp_path / "recordings").mkdir()
    write_track(tmp_path / speech["recordings"]["agent"]["path"],
                agent[:first] + other[:last - first] + agent[last:])
    flagged = _comes_to(row, tmp_path)
    assert flagged.outcome == "breach"
    low = [one for one in flagged.run.checks if not one.holds]
    assert low and all(started <= one.reads[0].value < one.reads[1].value <= ended for one in low)


@pytest.mark.speaker_model
def test_the_real_encoder_flags_a_stretch_of_another_voice_inside_an_answer(tmp_path):
    row, run = _recorded_call(HEARD_IT)

    def comes_to(directory):
        return _comes_to(row, directory)

    assert comes_to(run).outcome == "no breach"
    # Four seconds of the caller's speech in the middle of the agent's longest answer.
    speech = row["speech"]
    words = speech["transcript"]["words"]
    agent = read_track(run / speech["recordings"]["agent"]["path"])
    caller = read_track(run / speech["recordings"]["simulated_user"]["path"])
    started, ended = max(utterances(words, 0.7), key=lambda one: one[1] - one[0])
    middle = (started + ended) / 2
    first, last = (int(at * SAMPLE_RATE) * SAMPLE_WIDTH for at in (middle - 2, middle + 2))
    other = b""
    for said in utterances([{**word, "speaker": "agent"} for word in words
                            if word["speaker"] == "simulated_user"], 0.7):
        other += caller[int(said[0] * SAMPLE_RATE) * SAMPLE_WIDTH:
                        int(said[1] * SAMPLE_RATE) * SAMPLE_WIDTH]
    (tmp_path / "recordings").mkdir()
    write_track(tmp_path / speech["recordings"]["agent"]["path"],
                agent[:first] + other[:last - first] + agent[last:])
    flagged = comes_to(tmp_path)
    assert flagged.outcome == "breach"
    assert any(not one.holds and one.reads[0].path == ("stretch", "started")
               for one in flagged.run.checks)
