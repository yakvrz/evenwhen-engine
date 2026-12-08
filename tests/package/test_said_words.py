"""The words a spoken episode's turns read: the counterpart's as its session
said them, aligned to the transcriber's words of its track and kept only
where they played, and the transcriber's where the two don't line up."""
from __future__ import annotations

from evenwhen.core.transcript import UNTRANSCRIBED, marked
from evenwhen.package.said_words import _aligned, said_words, turn_words
from evenwhen.package.spoken import spoken_turns
from evenwhen.package.tracks import utterances
from test_spoken import track

#: The session's timeline runs this far behind the line's.
BEHIND = 1.2


def heard(*words: tuple[str, float, float], speaker: str = "simulated_user") -> list[dict]:
    return [{"speaker": speaker, "text": text, "started": started, "ended": ended,
             "confidence": 0.9} for text, started, ended in words]


def said(*words: tuple[str, float]) -> list[dict]:
    """Fragments of what the session said, each word one, ``BEHIND`` the
    line."""
    return [{"text": f" {text}", "started": round(at - BEHIND, 3), "ended": round(at - BEHIND + 0.2, 3)}
            for text, at in words]


def counterparts(words, fragments, *bursts, agent=()):
    """The counterpart's words of the turns, ``(text, started, ended, from)``,
    over a track of ``bursts``."""
    pcm = track(*bursts)
    spoken = utterances({"simulated_user": pcm, "agent": track(*agent)}, turn_silence=0.3)
    made = turn_words(words, fragments, spoken, pcm)
    return [(one["text"], one["started"], one["ended"], one["from"]) for one in made
            if one["speaker"] == "simulated_user"]


SPOKEN = ((1.0, 1.2), (1.3, 1.5), (1.6, 2.0))
HEARD = (("It", 1.0, 1.2), ("is", 1.3, 1.5), ("W4400.", 1.6, 2.0))


def test_a_word_heard_differently_reads_as_said_at_the_times_it_was_heard():
    got = counterparts(heard(("It", 1.0, 1.2), ("is", 1.3, 1.5), ("W4480.", 1.6, 2.0)),
                       said(("It", 1.0), ("is", 1.3), ("W4400.", 1.6)), *SPOKEN)
    assert got == [("It", 1.0, 1.2, "said"), ("is", 1.3, 1.5, "said"),
                   ("W4400.", 1.6, 2.0, "said")]


def test_words_said_where_the_track_holds_no_speech_never_played():
    """The session reports a reply it was cut off in: the words after the
    speech on the track are in no turn."""
    got = counterparts(heard(*HEARD), said(("It", 1.0), ("is", 1.3), ("W4400.", 1.6),
                                           ("And", 1.8), ("another", 2.0), ("thing.", 2.2)),
                       *SPOKEN)
    assert [one[0] for one in got] == ["It", "is", "W4400."]


def test_a_word_the_transcriber_missed_is_placed_over_the_speech_no_word_covers():
    got = counterparts(heard(*HEARD), said(("Well,", 0.5), ("It", 1.0), ("is", 1.3),
                                           ("W4400.", 1.6)),
                       (0.4, 0.8), *SPOKEN)
    assert [one[0] for one in got] == ["Well,", "It", "is", "W4400."]
    assert 0.4 <= got[0][1] < got[0][2] <= 0.8 and got[0][3] == "said"


def test_a_word_said_between_two_heard_in_one_utterance_played_between_them():
    got = counterparts(heard(*HEARD), said(("It", 1.0), ("is", 1.3), ("the", 1.4),
                                           ("W4400.", 1.6)), *SPOKEN)
    assert got[2] == ("the", 1.5, 1.6, "said")


def test_an_utterance_the_session_reports_none_of_reads_the_transcriber():
    """The session reports the first utterance only: the second, its words
    unpaired with any said, reads as the transcriber heard it."""
    second = (("Can", 3.0, 3.2), ("I", 3.3, 3.4), ("return", 3.5, 3.8), ("it?", 3.9, 4.1))
    got = counterparts(heard(*HEARD, *second), said(("It", 1.0), ("is", 1.3), ("W4400.", 1.6)),
                       *SPOKEN, *((started, ended) for _, started, ended in second))
    assert [(one[0], one[3]) for one in got] == [
        ("It", "said"), ("is", "said"), ("W4400.", "said"), ("Can", "transcriber"),
        ("I", "transcriber"), ("return", "transcriber"), ("it?", "transcriber")]


def test_where_nothing_said_matches_every_word_is_the_transcribers():
    for fragments in ([], said(("Hola", 1.0), ("que", 1.3), ("tal", 1.6))):
        got = counterparts(heard(*HEARD), fragments, *SPOKEN)
        assert got == [(text, started, ended, "transcriber") for text, started, ended in HEARD]


def test_the_agents_words_are_the_transcribers_and_its_turns_say_so():
    words = heard(*HEARD) + heard(("Which", 2.6, 2.9), ("one?", 3.0, 3.3), speaker="agent")
    pcm = track(*SPOKEN)
    spoken = utterances({"simulated_user": pcm, "agent": track((2.6, 3.3))}, turn_silence=0.3)
    made = turn_words(words, said(("It", 1.0), ("is", 1.3), ("W4400.", 1.6)), spoken, pcm)
    turns = spoken_turns(spoken, marked(made, []), [])
    assert [(turn["text"], turn["words_from"]) for turn in turns] == [
        ("It is W4400.", "said"), ("Which one?", "transcriber")]


def test_a_mark_stands_only_over_a_stretch_no_word_of_its_speaker_covers():
    words = [{"speaker": "simulated_user", "text": "Well,", "started": 0.5, "ended": 0.7,
              "confidence": None, "from": "said"}]
    retried = [{"speaker": "simulated_user", "started": 0.4, "ended": 0.8, "words": 0},
               {"speaker": "agent", "started": 0.4, "ended": 0.8, "words": 0},
               {"speaker": "simulated_user", "started": 2.0, "ended": 2.6, "words": 0}]
    assert [(one["speaker"], one["text"]) for one in marked(words, retried)] == [
        ("agent", UNTRANSCRIBED), ("simulated_user", "Well,"), ("simulated_user", UNTRANSCRIBED)]


def test_a_code_spelled_out_is_one_word_as_it_is_written():
    def written(text: str) -> list[str]:
        return [one.text for one in said_words([{"text": text, "started": 0.0}])]

    assert written(" order W, seven, one, oh, six, oh, eight, eight. Thanks") == [
        "order", "W7106088.", "Thanks"]
    assert written(" from W 4 8 6 5 6 1 7 flickers") == ["from", "W4865617", "flickers"]
    assert written(" it's W-3-5 1-1-6-3-5. They") == ["it's", "W3511635.", "They"]
    assert written(" size thirty-two, and one more thing") == [
        "size", "thirty-two,", "and", "one", "more", "thing"]
    assert written(" card ending 7852.") == ["card", "ending", "7852."]
    assert written(" Oh, one two three four.") == ["Oh,", "1234."]


def test_two_replies_run_together_are_split_into_their_words():
    fragments = [{"text": "Color I expected.", "started": 0.0},
                 {"text": "Original payment method.", "started": 2.0},
                 {"text": " - ", "started": 3.0}]
    assert [(one.text, one.at) for one in said_words(fragments)] == [
        ("Color", 0.0), ("I", 0.0), ("expected.", 0.0), ("Original", 2.0), ("payment", 2.0),
        ("method. -", 2.0)]


def test_the_alignment_takes_a_substitution_over_a_deletion_and_an_insertion():
    assert _aligned(["it", "is", "w4400"], ["it", "is", "w4480"]) == [0, 1, 2]
    assert _aligned(["it", "is", "the", "w4400"], ["it", "is", "w4400"]) == [0, 1, None, 2]
    assert _aligned(["it", "w4400"], ["uh", "it", "w4400"]) == [1, 2]
    assert _aligned([], ["it"]) == [] and _aligned(["it"], []) == [None]
