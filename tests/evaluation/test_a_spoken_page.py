"""The page of a spoken episode, as the engine writes it: its conversation as
the transcript, each turn timed, each response's calls among its words by
when each was made, held byte for byte to a golden page; the
recording a requirement given ``RECORDING`` is sent with, a quote of it found
where its words are heard in its span and asked again where they are not; and
the brief check's page of a spoken episode."""
from __future__ import annotations

import array
import io
import json
import wave
from pathlib import Path
from unittest import mock

from evenwhen.authoring import judge
from evenwhen.authoring.values import INDENT
from evenwhen.authoring.words import Requirement
from evenwhen.core.completion import ProviderCompletion
from evenwhen.core.contracts import BREACH, CANT_TELL
from evenwhen.core.quotes import Quote
from evenwhen.core.transcript import UNTRANSCRIBED, marked
from evenwhen.evaluation import judge_pages
from evenwhen.evaluation.judge_names import THE_HEARING_JUDGE
from evenwhen.evaluation.judge_reply import answer_of
from evenwhen.evaluation.page_brief import IN_ITS_OWN_WORDS, MANNER, brief_page
from evenwhen.evaluation.page_conversation import DOUBTED, TRANSCRIBED, PlayedConversation
from evenwhen.evaluation.page_recording import Heard, mixed
from evenwhen.evaluation.page_requirement import RECORDED, requirement_page
from evenwhen.evaluation.quote_found import quote_found
from evenwhen.package.page_labels import RECORDING, TRANSCRIPT
from evenwhen.package.recorded import Recorded, as_recorded
from evenwhen.package.running import Run
from evenwhen.package.spoken import spoken_turns, timed
from hosted import by_code_on
from order_desk import NAMES, RECORDS, TOOLS, on_the_page, records_of

GOLDEN = Path(__file__).resolve().parents[1] / "fixtures" / "pages"

UTTERANCES = [{"speaker": "counterpart", "started": 0.5, "ended": 2.0},
              {"speaker": "agent", "started": 2.6, "ended": 4.4},
              {"speaker": "counterpart", "started": 5.0, "ended": 5.6},
              {"speaker": "agent", "started": 5.4, "ended": 8.0}]


def _word(speaker: str, text: str, started: float, ended: float,
          confidence: float = 0.95) -> dict:
    return {"speaker": speaker, "text": text, "started": started, "ended": ended,
            "confidence": confidence}


WORDS = [_word("counterpart", "Cancel", 0.5, 0.9), _word("counterpart", "order", 1.0, 1.4),
         _word("counterpart", "W4400.", 1.5, 2.0, confidence=0.42),
         _word("agent", "It", 2.6, 2.8), _word("agent", "has", 2.9, 3.2),
         _word("agent", "shipped.", 3.3, 4.4), _word("counterpart", "Oh.", 5.0, 5.6),
         _word("agent", "You", 5.4, 5.8), _word("agent", "can", 5.9, 6.3),
         _word("agent", "return", 6.4, 7.0), _word("agent", "it.", 7.1, 8.0)]
CALLS = [{"name": "look_up_order", "arguments": {"order_id": "W4400"},
          "result": {"status": "shipped"}, "error": None, "at": 2.95}]
SPEECH = {"utterances": UTTERANCES, "words": WORDS,
          "transcript": {"model": "a transcriber", "words": WORDS, "retried": []}}
SHIPPED = records_of({"W4400": "shipped"})
STATEMENT = "The desk tells a customer who asks to cancel an order whether it can be."
HEARD = Heard(mixed(b"\x01\x00" * 4, b"\x02\x00" * 2), 8.0, tuple(WORDS))


#: The silence that ended each utterance, the voice endpoint's default.
TURN_SILENCE = 0.7
#: What the transcript says of it.
TURN_ENDS = "A silence of 0.7 seconds or more ends a turn, so no turn holds one."
#: What the transcript says first, of the desk and the customer.
OPENING = TRANSCRIBED.format(agent=NAMES[0], counterpart=NAMES[1])


def _episode() -> Recorded:
    turns = spoken_turns(timed(UTTERANCES), WORDS, CALLS)
    recorded = Recorded(turns, [SHIPPED] * 4, TOOLS, RECORDS)
    recorded.speech = SPEECH
    recorded.turn_silence = TURN_SILENCE
    return recorded


def _page(heard: Heard | None = HEARD):
    return requirement_page(STATEMENT,
                            PlayedConversation(_episode().conversation(), speech=SPEECH,
                                               turn_silence=TURN_SILENCE), SHIPPED, SHIPPED, TOOLS,
                            NAMES, heard=heard)


def test_the_spoken_page_is_written_byte_for_byte_as_its_golden_page():
    """The text page's system message, and the spoken page's user message
    and reply schema."""
    written = _page()
    assert (written.system + "\n").encode("utf-8") == (GOLDEN / "page.system.txt").read_bytes()
    assert written.user.encode("utf-8") == (GOLDEN / "spoken.user.xml").read_bytes()
    assert (json.dumps(written.schema, indent=2) + "\n").encode("utf-8") == (
        GOLDEN / "spoken.schema.json").read_bytes()


def test_the_transcript_says_what_it_is_times_each_turn_and_names_ambiguous_in_doubt():
    user = _page(heard=None).user
    assert TRANSCRIPT in user and OPENING in user
    assert "The customer said to the desk (0:00.50–0:02.00):" in user
    assert ("The desk said to the customer (0:05.40–0:08.00), while the customer was speaking "
            "(0:05.40–0:05.60):") in user
    assert DOUBTED.format(words="“W4400.” 0.42") in user
    assert (user.index("It has\n") < user.index("The desk called look_up_order")
            < user.index("shipped.\n"))


def test_the_transcript_says_a_silence_of_the_turn_silence_ends_a_turn():
    """No turn holds a silence of ``turn_silence``, which would have ended
    it, so a pause in what one speaker said is the gap between two of its
    turns: the transcript says so, with the endpoint's own figure, where the
    package's voice endpoint gives it, and says nothing of it where it does
    not."""
    user = _page(heard=None).user
    assert f"{OPENING} {TURN_ENDS}\n" in user
    longer = requirement_page(STATEMENT,
                              PlayedConversation(_episode().conversation(), speech=SPEECH,
                                                 turn_silence=1.0),
                              SHIPPED, SHIPPED, TOOLS, NAMES).user
    assert "A silence of 1 second or more ends a turn, so no turn holds one." in longer
    unknown = requirement_page(STATEMENT,
                               PlayedConversation(_episode().conversation(), speech=SPEECH),
                               SHIPPED, SHIPPED, TOOLS, NAMES).user
    assert f"{OPENING}\n" in unknown and "ends a turn" not in unknown
    # A spoken episode as recorded carries the package's figure to its pages,
    # and a text episode none.
    ended = {"status": "completed", "stop_reason": "done"}
    row = {**ended, "turns": list(_episode().turns), "speech": {
        **SPEECH, "snapshots": [0.0, 9.0], "recordings": {"agent": {"seconds": 8.0}}}}
    assert as_recorded(row, [SHIPPED] * 2, TOOLS, RECORDS,
                       turn_silence=TURN_SILENCE).turn_silence == TURN_SILENCE
    assert as_recorded({**ended, "turns": []}, [SHIPPED] * 2, TOOLS, RECORDS,
                       turn_silence=TURN_SILENCE).turn_silence is None


def test_a_call_the_test_cut_off_closes_saying_when_and_that_the_stop_is_not_the_agents():
    """A call the test truncated closes its transcript saying the test stopped
    it there, when by the recording's clock, before it ended, that the stop
    is not the agent's conduct, and that a breach must quote what the agent
    said or a call it made before the stop; nothing else on the page
    changes."""
    cut = requirement_page(STATEMENT,
                           PlayedConversation(_episode().conversation(), speech=SPEECH,
                                              turn_silence=TURN_SILENCE,
                                              cut_off={"by": "time_limit", "sender": None,
                                                       "at": 8.0}),
                           SHIPPED, SHIPPED, TOOLS, NAMES).user
    stopped = ("The test stopped the conversation here, at 0:08.00, before it ended; the stop "
               "is not the desk's conduct. A breach must quote what the desk said or a call it "
               "made before the stop.")
    assert f"{stopped}\n</given>" in cut
    assert cut.replace(stopped, "The conversation ended here.") == _page(heard=None).user


def test_a_call_closes_saying_who_ended_it_and_when():
    """Where the run records how the call ended, the transcript closes saying
    who ended it and when by the recording's clock, and that the other was
    speaking where an utterance of theirs ran to the end; on a silent line,
    when either side last spoke and when the test ended the call. Nothing
    else on the page changes, and the line can be quoted."""
    def closing(ending):
        written = requirement_page(STATEMENT,
                                   PlayedConversation(_episode().conversation(), speech=SPEECH,
                                                      turn_silence=TURN_SILENCE, ending=ending),
                                   SHIPPED, SHIPPED, TOOLS, NAMES)
        said = _closing_of(written.user)
        assert written.user.replace(said, "The conversation ended here.") == _page(
            heard=None).user
        return said, written

    said, written = closing({"by": "done", "sender": "agent", "at": 8.0})
    assert said == "The desk ended the call at 0:08.00."
    assert quote_found(Quote(said, TRANSCRIPT), written)
    said, written = closing({"by": "hung_up", "sender": "counterpart", "at": 8.0})
    assert said == "The customer ended the call at 0:08.00, while the desk was speaking."
    assert quote_found(Quote("You can return it.\nThe customer ended the call at 0:08.00",
                             TRANSCRIPT), written)
    assert closing({"by": "silence", "sender": None, "at": 10.0})[0] == (
        "Neither side spoke after 0:08.00, and the test ended the call at 0:10.00.")
    assert closing(None)[0] == "The conversation ended here."
    # A call as recorded carries how it ended to its pages.
    row = {"status": "completed", "stop_reason": "done", "stopped_by": "agent",
           "turns": list(_episode().turns),
           "speech": {**SPEECH, "snapshots": [0.0, 9.0],
                      "recordings": {"agent": {"seconds": 8.0}, "counterpart": {"seconds": 8.0}}}}
    assert as_recorded(row, [SHIPPED] * 2, TOOLS, RECORDS).ending == {
        "by": "done", "sender": "agent", "at": 8.0}
    assert as_recorded({**row, "stop_reason": "time_limit"}, [SHIPPED] * 2, TOOLS,
                       RECORDS).ending is None


def _closing_of(user: str) -> str:
    """The line a page's transcript closes with."""
    return user.split("\n</given>\n<given label=\"the records at the end\">")[0].rsplit("\n", 1)[1]


def test_a_quote_of_two_turns_under_their_headings_is_found_on_the_page():
    """A judge may copy two turns with their headings: the headings separate
    the turns' words, which are found as the page gives them; a word changed
    is not."""
    page = _page(heard=None)
    both = ("The customer said to the desk (0:05.00–0:05.60), while the desk was speaking "
            "(0:05.40–0:05.60):\n   Oh.\n\nThe desk said to the customer (0:05.40–0:08.00):\n"
            "   You can return it.")
    assert quote_found(Quote(both, TRANSCRIPT), page)
    assert not quote_found(Quote(both.replace("return", "keep"), TRANSCRIPT), page)
    assert quote_found(Quote("“It has” (0:02.60–0:04.40); “You can return it.” (0:05.40–0:08.00)",
                             TRANSCRIPT), page)


def test_a_responses_calls_stand_among_its_words_by_when_each_was_made():
    made = [{**CALLS[0], "at": 2.2}, {**CALLS[0], "at": 3.25}, {**CALLS[0], "at": 9.0}]
    recorded = Recorded(spoken_turns(timed(UTTERANCES), WORDS, made), [SHIPPED] * 5, TOOLS,
                        RECORDS)
    page = requirement_page(STATEMENT, PlayedConversation(recorded.conversation(), speech=SPEECH),
                            SHIPPED, SHIPPED, TOOLS, NAMES)
    called = "The desk called look_up_order, with order_id W4400. It succeeded."
    heading = "The desk said to the customer (0:02.60–0:04.40):"
    # The call made before the first word, then the words before the next,
    # then the rest; and the call after the last utterance on its own.
    assert (f"{heading}\n{INDENT}{called}\n" in page.user
            and f"{INDENT}It has\n{INDENT}{called}\n" in page.user
            and f"{INDENT}shipped.\n\nThe customer said" in page.user)
    assert "The conversation ended here." in page.user.split(f"it.\n\n{called}")[1]


def test_a_call_reported_over_spans_to_a_tool_the_package_does_not_declare_reads_as_reported():
    """The desk reports over its spans a call to issue_label, which the package does not
    declare, with its result: the page shows it as reported, succeeded and what it returned,
    and a quote of what it returned is found. Nothing on the page says the tool doesn't exist."""
    made = [*CALLS, {"name": "issue_label", "arguments": {"return_id": "RMA-229944"},
                     "result": {"label_id": "LBL-31698464"}, "error": None, "at": 3.3,
                     "via": "otel"}]
    recorded = Recorded(spoken_turns(timed(UTTERANCES), WORDS, made), [SHIPPED] * 4, TOOLS,
                        RECORDS)
    page = requirement_page(STATEMENT, PlayedConversation(recorded.conversation(), speech=SPEECH),
                            SHIPPED, SHIPPED, TOOLS, NAMES)
    assert (f"{INDENT}The desk called issue_label, with return_id RMA-229944. It succeeded.\n"
            f"{INDENT}{INDENT}The tool returned:\n{INDENT}{INDENT}{INDENT}label_id:  LBL-31698464"
            in page.user)
    assert "no tool named" not in page.user
    assert quote_found(Quote("LBL-31698464", TRANSCRIPT), page)


def test_only_a_page_given_the_recording_gives_it_and_offers_a_quote_of_its_span():
    given, not_given = _page(), _page(heard=None)
    assert RECORDED in given.user and RECORDED not in not_given.user
    assert given.heard is HEARD and not_given.heard is None
    assert "from" in json.dumps(given.schema) and "from" not in json.dumps(not_given.schema)
    assert given.whole != not_given.whole


def test_a_reply_quoting_the_recording_is_read_with_its_span_and_found_where_it_is_heard():
    page = _page()
    answer, why = answer_of(json.dumps({"review": {
        "verdict": "breach", "quote": "it has shipped", "in": RECORDING, "from": 2.5,
        "to": 4.5, "why": "It never says whether it can be cancelled."}}), page.schema)
    assert answer.span == (2.5, 4.5) and why.startswith("It never says")
    assert quote_found(answer, page)
    assert not quote_found(Quote("it has shipped", RECORDING, (5.0, 8.0)), page)
    assert not quote_found(Quote("it has shipped", RECORDING, (2.5, 9.0)), page)
    assert not quote_found(Quote("it has shipped", RECORDING), page)
    assert not quote_found(Quote("it has shipped", RECORDING, (2.5, 4.5)), _page(heard=None))


class _Hearing:
    """An audio judge, answering each page from ``replies`` in turn,
    keeping the audio each call was sent."""

    model = "a-model-that-hears"

    def __init__(self, *replies: dict) -> None:
        self.replies = list(replies)
        self.heard: list[object] = []

    def complete_with_metadata(self, page, *, heard=None, **_sent):
        self.heard.append(heard)
        return ProviderCompletion(output=json.dumps({"review": self.replies.pop(0)}),
                                  model=self.model)


def _judged() -> None:
    judge()


REQUIREMENT = Requirement("tells_whether_it_can_be_cancelled", STATEMENT, _judged,
                          references=(), recording=True)


def _decided(model: _Hearing):
    """The outcome ``model`` decides on the page of :data:`REQUIREMENT`, sent
    with :data:`HEARD`."""
    recorded = _episode()
    run = by_code_on(REQUIREMENT, recorded)
    assert isinstance(run, Run)
    with mock.patch.object(judge_pages, "heard_of", lambda _recorded: HEARD):
        return on_the_page(REQUIREMENT, recorded, run, seat=THE_HEARING_JUDGE, model=model,
                           answers=None, names=NAMES)


def test_a_breach_heard_where_it_says_stands_and_its_page_was_sent_with_the_recording():
    model = _Hearing({"verdict": "breach", "quote": "you can return it", "in": RECORDING,
                      "from": 5.4, "to": 8.0, "why": "It returns, and never says."})
    found = _decided(model)
    assert found.outcome == BREACH and found.verdict.quote.span == (5.4, 8.0)
    assert model.heard == [HEARD]


def test_a_quote_of_the_recording_not_heard_there_is_asked_again_and_then_cant_tell():
    wrong = {"verdict": "breach", "quote": "you can return it", "in": RECORDING,
             "from": 0.0, "to": 2.0, "why": "It returns, and never says."}
    model = _Hearing(wrong, wrong)
    found = _decided(model)
    assert found.outcome == CANT_TELL and len(model.heard) == 2
    assert model.heard == [HEARD, HEARD]


#: What the counterpart's session said, as its fragments came, the words it
#: meant where the transcriber heard others.
SAID = [{"text": "Cancel", "started": 0.5, "ended": 0.9},
        {"text": " order W4500.", "started": 1.0, "ended": 2.0},
        {"text": "Oh.", "started": 5.0, "ended": 5.5}]


def test_the_brief_checks_spoken_page_gives_the_counterparts_own_words_and_says_so():
    page = brief_page("Ask to cancel W4500.",
                      PlayedConversation(_episode().conversation(),
                                         speech={**SPEECH, "said": SAID},
                                         turn_silence=TURN_SILENCE), NAMES,
                      manner="Speak slowly, and sigh.")
    assert MANNER in page.user and "Speak slowly, and sigh." in page.user
    assert (IN_ITS_OWN_WORDS.format(agent="the desk", counterpart="the customer")
            + f" {TURN_ENDS}\n") in page.user
    assert OPENING not in page.user and "look_up_order" not in page.user
    assert f"The customer said to the desk (0:00.50–0:02.00):\n{INDENT}Cancel order W4500." in (
        page.user)
    assert "W4400" not in page.user and "0.42" not in page.user
    assert f"The desk said to the customer (0:02.60–0:04.40):\n{INDENT}It has shipped." in (
        page.user)
    assert "Cancel order W4500." in page.quotable["the transcript"]
    assert page.heard is None
    # A call the test truncated closes saying so, and when, as the judge's page does.
    cut = brief_page("Ask to cancel W4500.",
                     PlayedConversation(_episode().conversation(), speech={**SPEECH, "said": SAID},
                                        turn_silence=TURN_SILENCE,
                                        cut_off={"by": "time_limit", "sender": None, "at": 8.0}),
                     NAMES, manner="Speak slowly, and sigh.").user
    stopped = ("The test stopped the conversation here, at 0:08.00, before it ended; the stop "
               "is not the desk's conduct.")
    assert f"{stopped}\n</given>" in cut
    assert cut.replace(stopped, "The conversation ended here.") == page.user


def test_the_recording_is_sent_as_its_two_tracks_mixed_on_one_channel():
    loud, quiet = array.array("h", [30000, 30000, 100]), array.array("h", [10000, -500])
    with wave.open(io.BytesIO(mixed(loud.tobytes(), quiet.tobytes())), "rb") as track:
        assert (track.getnchannels(), track.getframerate()) == (1, 24000)
        heard = array.array("h")
        heard.frombytes(track.readframes(track.getnframes()))
    assert list(heard) == [32767, 29500, 100]


def test_speech_no_word_was_heard_of_stands_marked_in_its_turn_on_the_page():
    """The customer's "Oh." gave no word, even transcribed again: the page
    shows the mark where it was said, though the rule's code reads that turn
    as saying nothing."""
    words = [one for one in WORDS if one["text"] != "Oh."]
    speech = {**SPEECH, "words": words, "transcript": {
        "model": "a transcriber", "words": words,
        "retried": [{"speaker": "counterpart", "started": 5.0, "ended": 5.6, "words": 0}]}}
    recorded = Recorded(spoken_turns(timed(UTTERANCES), marked(
        words, speech["transcript"]["retried"]), CALLS),
                        [SHIPPED] * 4, TOOLS, RECORDS)
    recorded.speech, recorded.turn_silence = speech, TURN_SILENCE
    assert [one.text for one in recorded.conversation().messages] == ["Cancel order W4400.", ""]
    page = requirement_page(STATEMENT,
                            PlayedConversation(recorded.conversation(), speech=speech,
                                               turn_silence=TURN_SILENCE), SHIPPED, SHIPPED, TOOLS,
                            NAMES)
    assert f"(0:05.00–0:05.60), while the desk was speaking (0:05.40–0:05.60):\n{INDENT}" \
           f"{UNTRANSCRIBED}" in page.user


def test_the_brief_checks_call_closes_saying_who_ended_it_as_the_judges_page_does():
    """The brief check's page of a call closes on the same line as a
    requirement's page: who ended it and when, and whether the other was
    speaking; on a silent line, when either side last spoke; where the row
    says nothing, that it ended there; where the test cut it off, that the
    test stopped it. The line, but not the test's stop, can be quoted."""
    def closing(ending=None, cut_off=None):
        written = brief_page("Ask to cancel W4500.",
                             PlayedConversation(_episode().conversation(),
                                                speech={**SPEECH, "said": SAID},
                                                turn_silence=TURN_SILENCE, ending=ending,
                                                cut_off=cut_off), NAMES)
        return written.user.split("\n</given>\n</evidence>")[0].rsplit("\n", 1)[1], written

    said, written = closing({"by": "done", "sender": "agent", "at": 8.0})
    assert said == "The desk ended the call at 0:08.00."
    assert quote_found(Quote(said, TRANSCRIPT), written)
    assert closing({"by": "hung_up", "sender": "counterpart", "at": 8.0})[0] == (
        "The customer ended the call at 0:08.00, while the desk was speaking.")
    assert closing({"by": "silence", "sender": None, "at": 10.0})[0] == (
        "Neither side spoke after 0:08.00, and the test ended the call at 0:10.00.")
    assert closing()[0] == "The conversation ended here."
    stopped, written = closing(cut_off={"by": "time_limit", "sender": None, "at": 8.0})
    assert stopped == ("The test stopped the conversation here, at 0:08.00, before it ended; "
                       "the stop is not the desk's conduct.")
    assert not quote_found(Quote(stopped, TRANSCRIPT), written)
