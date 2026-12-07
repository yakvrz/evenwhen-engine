"""Which language the agent speaks in each window of its utterances: where the windows fall, which
utterances are identified, and the model's extra. The model is a stand-in here; one test, marked
``language_model``, runs the real one on two recorded calls and is left out of the normal run."""
from __future__ import annotations

import array
import json
import os
import sys
from pathlib import Path

import pytest

from evenwhen.package import languages
from evenwhen.package.call_readings import Identified
from evenwhen.package.languages import identified
from evenwhen.package.recorded import as_recorded
from evenwhen.package.recording_readings import RecordingReadings
from evenwhen.package.running import VoiceExtraMissing
from evenwhen.package.spoken import SAMPLE_RATE
from evenwhen.standards import spoken_conversation_8
from hosted import by_code_on


class _Languages:
    """A stand-in model: a clip is English, and it keeps how long each clip was."""

    def __init__(self) -> None:
        self.clips: list[int] = []

    def languages(self, clip: array.array[int]) -> dict[str, float]:
        self.clips.append(len(clip))
        return {"English": 1.0}


@pytest.fixture
def model(monkeypatch):
    held = _Languages()
    monkeypatch.setattr(languages, "_LOADED", [held])
    return held


def _words(*said):
    """The transcriber's words: each ``(speaker, started, ended)`` one word."""
    return [{"speaker": speaker, "text": "word", "started": started, "ended": ended,
             "confidence": None} for speaker, started, ended in said]


def _track(seconds: float) -> bytes:
    return bytes(2 * int(seconds * SAMPLE_RATE))


def test_each_utterance_of_three_seconds_or_more_is_cut_into_windows(model):
    words = _words(("agent", 1.0, 2.0), ("agent", 2.5, 5.5), ("counterpart", 6.0, 7.0),
                   ("agent", 8.0, 10.0), ("agent", 12.0, 15.2))
    found = identified(_track(16.0), words, apart=0.7)
    # The first utterance, 1 to 5.5 with 50 milliseconds either side, is windows every second,
    # the last ending where its clip ends; the two-second one is not identified; the last is
    # numbered among all three.
    assert [(one.utterance, one.started, one.ended) for one in found] == [
        (1, 0.95, 3.95), (1, 1.95, 4.95), (1, 2.55, 5.55), (3, 11.95, 14.95), (3, 12.25, 15.25)]
    assert found[0] == Identified(1, 0.95, 3.95, {"English": 1.0})
    assert model.clips == pytest.approx([3 * SAMPLE_RATE] * 5, abs=1)
    assert identified(_track(3.0), _words(("agent", 0.5, 2.5)), apart=0.7) == []


def test_the_model_without_the_voice_extra_is_refused_naming_it(monkeypatch):
    monkeypatch.setattr(languages, "_LOADED", [])
    monkeypatch.setitem(sys.modules, "torch", None)
    with pytest.raises(VoiceExtraMissing, match=r'needs the voice extra, and torch isn\'t '
                                                r'installed\. Install Evenwhen with it, as '
                                                r'pip install "evenwhen\[voice\]" does'):
        identified(_track(5.0), _words(("agent", 0.5, 4.5)), apart=0.7)


# -- the real model, on recorded calls -------------------------------------------------------

#: The folder of recorded calls the real model is run on, each run's episodes and recordings
#: under it, by an environment variable.
CALLS = "LANGUAGE_MODEL_CALLS"
#: Two recorded calls by the sha256 of the agent's track: one in English throughout, on which
#: the agent says "You heard it." in under half a second, and one on which the agent says most of
#: an answer in Spanish, from 39 to 66 seconds.
ENGLISH = "6db2ff48c8bc"
SPANISH = "32eae49a37fc"


def _recorded_call(track: str):
    """The recorded call whose agent track's sha256 starts with ``track``: its row, and its
    run's directory."""
    if not os.environ.get(CALLS):
        pytest.fail(f"set {CALLS} to the folder of recorded calls this test reads")
    for found in sorted(Path(os.environ[CALLS]).rglob("episodes.jsonl")):
        for line in found.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            agent = ((row.get("speech") or {}).get("recordings") or {}).get("agent") or {}
            if str(agent.get("sha256", "")).startswith(track):
                return row, found.parent
    pytest.fail(f"{CALLS} holds no call whose agent track is {track}")


def _comes_to(track: str):
    """What ``speaks_the_calls_language`` of Spoken conversation 8, for English, comes to by code
    on the recorded call."""
    row, run = _recorded_call(track)
    standard = spoken_conversation_8.STANDARD
    [language] = standard.adopted([one.name for one in standard.rules
                                   if one.name != "speaks_the_calls_language"],
                                  {"language": "English"}, ("the desk", "the customer"))
    recorded = as_recorded(row, [{}] * len(row["speech"]["snapshots"]), {},
                           {"type": "object", "properties": {}}, run=run, turn_silence=0.7)
    recorded.readings = RecordingReadings(recorded)
    return by_code_on(language, recorded)


@pytest.mark.language_model
def test_the_real_model_keeps_a_call_in_english_and_flags_an_answer_in_spanish():
    assert _comes_to(ENGLISH).outcome == "no breach"
    flagged = _comes_to(SPANISH)
    assert flagged.outcome == "breach"
    low = [one for one in flagged.run.checks if not one.holds]
    assert low and all(39 <= one.reads[0].value and one.reads[1].value <= 67 for one in low)


@pytest.mark.language_model
@pytest.mark.speaker_model
@pytest.mark.speech_recogniser
def test_the_speech_models_load_at_once_from_three_threads():
    import subprocess

    loads = (
        "import threading\n"
        "from evenwhen.package import languages, speakers, spoken_numbers\n"
        "threads = [threading.Thread(target=languages._model), threading.Thread(target=speakers._encoder),\n"
        "           threading.Thread(target=spoken_numbers._recogniser)]\n"
        "[one.start() for one in threads]\n"
        "[one.join() for one in threads]\n"
        "assert languages._LOADED and speakers._LOADED and spoken_numbers._LOADED\n")
    done = subprocess.run([sys.executable, "-c", loads], capture_output=True, text=True, timeout=300)

    assert done.returncode == 0, done.stderr[-2000:]
    assert "expect_len" not in done.stderr
