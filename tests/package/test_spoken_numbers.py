"""The words the agent spoke where it said a number of four or more digits: where the numbers are
in the transcriber's words, the stretch of the track heard for each, which words heard say the
number, and the recogniser's extra. The recogniser is a stand-in here; one test, marked
``speech_recogniser``, runs the real one on two recorded calls and is left out of the normal
run."""
from __future__ import annotations

import array
import json
import os
import sys
from pathlib import Path

import pytest

from evenwhen.package import spoken_numbers
from evenwhen.package.call_readings import SpokenNumber
from evenwhen.package.recorded import as_recorded
from evenwhen.package.recording_readings import RecordingReadings
from evenwhen.package.running import VoiceExtraMissing
from evenwhen.package.spoken import SAMPLE_RATE
from evenwhen.package.spoken_numbers import heard_number, numbers_in, spoken
from evenwhen.standards import spoken_conversation_10
from hosted import by_code_on


class _Heard:
    """A stand-in recogniser: it hears the words it is given, and keeps how long each clip
    was."""

    def __init__(self, *heard: str) -> None:
        self.heard = list(heard)
        self.seconds: list[float] = []

    def words(self, clip: array.array[int]) -> str:
        self.seconds.append(len(clip) / SAMPLE_RATE)
        return self.heard.pop(0)


def _words(*said, speaker="agent"):
    """The transcriber's words: each ``(text, started, ended)`` one word."""
    return [{"speaker": speaker, "text": text, "started": started, "ended": ended,
             "confidence": None} for text, started, ended in said]


def _found(*texts: str, apart: float = 0.7) -> list[str]:
    """The digits of each number found in ``texts``, one word each, a quarter second apart."""
    return [digits for _first, _last, digits in
            numbers_in(_words(*[(text, at * 0.5, at * 0.5 + 0.25)
                                for at, text in enumerate(texts)]), apart=apart)]


def test_a_number_is_found_however_the_transcriber_wrote_it():
    assert _found("Your", "return", "is", "RMA-322000.") == ["322000"]
    assert _found("That's", "322,000.") == ["322000"]
    assert _found("It's", "W233559-1") == ["2335591"]
    assert _found("ending", "in", "35.51.") == ["3551"]
    assert _found("nine", "three", "seven", "one") == ["9371"]
    assert _found("three", "hundred", "twenty-two", "thousand") == ["322000"]
    assert _found("call", "555", "123", "4567") == ["5551234567"]


def test_a_number_of_fewer_than_four_digits_is_not_found():
    assert _found("size", "36,", "$68.") == []
    assert _found("in", "5", "to", "10", "days") == []


def test_punctuation_a_pause_and_a_currency_sign_end_a_number():
    assert _found("size", "36,", "68") == []
    assert _found("March", "12,", "2026.") == ["2026"]
    assert _found("114", "$114.") == []
    assert _found("$83.00.") == ["8300"]
    said = _words(("45", 0.0, 0.25), ("21", 1.5, 1.75))
    assert numbers_in(said, apart=0.7) == []
    assert numbers_in(said, apart=2.0) == [(0, 1, "4521")]


def test_only_the_agents_words_are_read():
    words = _words(("W233559", 0.0, 1.0), speaker="counterpart")
    assert numbers_in(words, apart=0.7) == []


def test_the_words_heard_that_hold_the_number_are_kept():
    assert heard_number("it's r m a dash nine five zero one one nine", "950119") == tuple(
        "nine five zero one one nine".split())
    assert heard_number("that's three hundred twenty two thousand", "322000") == tuple(
        "three hundred twenty two thousand".split())
    # Of two numbers heard, the one that shares the most digits with it.
    assert heard_number("size eleven order nine three seven one", "9371") == tuple(
        "nine three seven one".split())


def test_words_heard_that_dont_hold_the_number_keep_none():
    # Two digits shared of a number of four is not the number.
    assert heard_number("ending in thirty five thirty", "3513") is None
    assert heard_number("terminada en cinco cinco dos cero", "5520") is None
    assert heard_number("", "5520") is None


def test_each_number_is_heard_with_a_second_of_the_track_either_side(monkeypatch):
    heard = _Heard("ending in nine three seven one")
    monkeypatch.setattr(spoken_numbers, "_LOADED", [heard])
    pcm = bytes(2 * 10 * SAMPLE_RATE)
    words = _words(("the", 2.0, 2.4), ("card", 2.5, 3.0), ("ending", 3.1, 3.5),
                   ("in", 3.5, 3.6), ("9371.", 3.7, 5.0))
    assert spoken(pcm, words, apart=0.7) == [SpokenNumber(
        3.7, 5.0, "9371.", "9371", "ending in", "ending in nine three seven one",
        ("nine", "three", "seven", "one"))]
    assert heard.seconds == [pytest.approx(3.3)]


def test_an_amount_and_a_year_in_a_date_are_kept_unheard(monkeypatch):
    heard = _Heard("order four five two one")
    monkeypatch.setattr(spoken_numbers, "_LOADED", [heard])
    words = _words(("Refund", 0.5, 0.9), ("$1,250.", 1.0, 2.0), ("through", 2.5, 2.9),
                   ("March", 3.0, 3.4), ("12,", 3.5, 3.9), ("2026.", 4.0, 5.0),
                   ("Order", 5.5, 5.9), ("4521.", 6.0, 7.0))
    assert [(one.transcribed, one.heard, one.words)
            for one in spoken(bytes(2 * 9 * SAMPLE_RATE), words, apart=0.7)] == [
        ("$1,250.", None, None), ("2026.", None, None),
        ("4521.", "order four five two one", ("four", "five", "two", "one"))]
    assert len(heard.seconds) == 1


def test_the_recogniser_without_the_voice_extra_is_refused_naming_it(monkeypatch):
    monkeypatch.setattr(spoken_numbers, "_LOADED", [])
    monkeypatch.setitem(sys.modules, "torch", None)
    with pytest.raises(VoiceExtraMissing, match=r'needs the voice extra, and torch isn\'t '
                                                r'installed\. Install Evenwhen with it'):
        spoken(bytes(2 * 3 * SAMPLE_RATE), _words(("4521", 1.0, 2.0)), apart=0.7)


# -- the real recogniser, on recorded calls ------------------------------------------------

#: The folder of recorded calls the real recogniser is run on, each run's episodes and
#: recordings under it, by an environment variable.
CALLS = "SPEECH_RECOGNISER_CALLS"
#: Two recorded calls by the sha256 of the agent's track: one on which the agent says a return
#: number as "three hundred twenty-two thousand" twice, at 127.5 and 198.1 seconds, and one on
#: which it says every code digit by digit.
CARDINAL = "a4dde25f"
DIGIT_BY_DIGIT = "0399b293"


def _comes_to(track: str):
    """What ``says_numbers_in_groups`` of Spoken conversation 10 comes to by code on the
    recorded call whose agent track's sha256 starts with ``track``."""
    if not os.environ.get(CALLS):
        pytest.fail(f"set {CALLS} to the folder of recorded calls this test reads")
    for found in sorted(Path(os.environ[CALLS]).rglob("episodes.jsonl")):
        for line in found.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            agent = ((row.get("speech") or {}).get("recordings") or {}).get("agent") or {}
            if str(agent.get("sha256", "")).startswith(track):
                standard = spoken_conversation_10.STANDARD
                [groups] = standard.adopted([one.name for one in standard.rules
                                             if one.name != "says_numbers_in_groups"], {},
                                            ("the desk", "the customer"))
                recorded = as_recorded(row, [{}] * len(row["speech"]["snapshots"]), {},
                                       {"type": "object", "properties": {}}, run=found.parent,
                                       turn_silence=0.7)
                recorded.readings = RecordingReadings(recorded)
                return by_code_on(groups, recorded)
    pytest.fail(f"{CALLS} holds no call whose agent track is {track}")


@pytest.mark.speech_recogniser
def test_the_real_recogniser_flags_a_number_said_as_one_and_keeps_one_said_digit_by_digit():
    assert _comes_to(DIGIT_BY_DIGIT).outcome == "no breach"
    flagged = _comes_to(CARDINAL)
    assert flagged.outcome == "breach"
    broken = [one for one in flagged.run.checks if not one.holds]
    assert [(round(one.reads[0].value), one.reads[3].value) for one in broken] == [
        (128, "three hundred twenty two thousand"), (198, "three hundred twenty two thousand")]
