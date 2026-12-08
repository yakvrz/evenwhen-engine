"""``recheck`` reads a spoken episode's timing again from its recording:
an episode whose row holds the utterances, words and turns its recording
makes stands, and one whose utterances, words or turns are not those is a
mismatch, saying which."""
from __future__ import annotations

import array
from types import SimpleNamespace

from evenwhen.authoring import voice_endpoint
from evenwhen.core.transcript import marked
from evenwhen.jobs.recheck import _timing
from evenwhen.package.said_words import turn_words
from evenwhen.package.spoken import SAMPLE_RATE, spoken_turns
from evenwhen.package.tracks import utterances, write_track
from tones import lay


def _track(*bursts: tuple[float, float], seconds: float = 4.0) -> bytes:
    samples = array.array("h", [0]) * int(seconds * SAMPLE_RATE)
    lay(samples, [(int(started * SAMPLE_RATE), int(ended * SAMPLE_RATE), 8000)
                  for started, ended in bursts])
    return samples.tobytes()


PACKAGE = SimpleNamespace(name="desk", speaks=voice_endpoint(
    url_env_var="DESK_VOICE_URL", session_id_header="X-Session-Id", turn_silence=0.5))


def _row(tmp_path, said=()):
    """A spoken episode's row, its recording written under ``tmp_path``, the
    simulated user's session saying ``said``."""
    tracks = {"simulated_user": _track((0.5, 1.5)), "agent": _track((2.0, 3.0))}
    recordings = {}
    for speaker, pcm in tracks.items():
        path = f"recordings/one.{speaker}.wav"
        (tmp_path / "recordings").mkdir(exist_ok=True)
        write_track(tmp_path / path, pcm)
        recordings[speaker] = {"path": path, "seconds": 4.0}
    spoken = utterances(tracks, turn_silence=0.5)
    heard = [{"speaker": one["speaker"], "text": "word", "started": one["started"],
              "ended": one["ended"], "confidence": None} for one in spoken]
    said = list(said)
    words = turn_words(heard, said, spoken, tracks["simulated_user"])
    return {"episode": "one", "turns": spoken_turns(spoken, marked(words, []), []),
            "speech": {"recordings": recordings, "utterances": spoken, "said": said,
                       "transcript": {"words": heard, "retried": []}, "words": words}}


def test_an_episode_whose_row_holds_what_its_recording_makes_stands(tmp_path):
    assert _timing(tmp_path, PACKAGE, [_row(tmp_path)]) == {"checked": 1, "mismatched": []}


def test_an_episode_whose_turns_read_what_the_simulated_user_said_stands(tmp_path):
    row = _row(tmp_path, said=[{"text": " Word.", "started": 0.0, "ended": 0.2}])
    assert [(turn["text"], turn["words_from"]) for turn in row["turns"]] == [
        ("Word.", "said"), ("word", "transcriber")]
    assert _timing(tmp_path, PACKAGE, [row]) == {"checked": 1, "mismatched": []}


def test_words_its_row_holds_that_its_evidence_does_not_make_are_a_mismatch(tmp_path):
    row = _row(tmp_path, said=[{"text": " Word.", "started": 0.0, "ended": 0.2}])
    row["speech"]["words"][0]["text"] = "Ward."
    [mismatch] = _timing(tmp_path, PACKAGE, [row])["mismatched"]
    assert "the words its turns read" in mismatch["differs"]


def test_utterances_its_recording_does_not_make_are_a_mismatch(tmp_path):
    row = _row(tmp_path)
    row["speech"]["utterances"][0]["ended"] = 1.9
    [mismatch] = _timing(tmp_path, PACKAGE, [row])["mismatched"]
    assert mismatch["conversation_id"] == "one" and "turn_silence of 0.5s" in mismatch["differs"]


def test_turns_its_utterances_do_not_make_are_a_mismatch(tmp_path):
    row = _row(tmp_path)
    row["turns"][1]["started"] = 2.5
    [mismatch] = _timing(tmp_path, PACKAGE, [row])["mismatched"]
    assert "the turns in its row" in mismatch["differs"]
