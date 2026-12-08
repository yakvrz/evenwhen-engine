"""A spoken episode read from its recording: the timing code reads from two
tracks of tone bursts, the turns the timing makes, each call in the
utterance it was made in, and a requirement's code reading them as it reads
a text episode, and when each call was made."""
from __future__ import annotations

import array
import json
import wave

import pytest

from evenwhen.authoring import check, conversation, records, requirement
from evenwhen.core.transcript import UNTRANSCRIBED, placed
from evenwhen.evaluation.new_flags import _agent_words_per_conversation
from evenwhen.package.recorded import as_recorded
from evenwhen.package.running import RequirementRun
from evenwhen.package.spoken import (
    FRAME_SECONDS,
    HANGOVER_SECONDS,
    SAMPLE_RATE,
    SAMPLE_WIDTH,
    UNTRANSCRIBED_SECONDS,
    WORD_REACH_SECONDS,
    clock,
    made_in,
    snapshot_points,
    spoken_turns,
    timed,
    unmarked,
)
from evenwhen.package.tracks import (
    ended_within,
    hangover_frames,
    read_track,
    silent_frames,
    untranscribed,
    utterances,
    wav,
    write_track,
)
from evenwhen.package.transcript import transcript
from evenwhen.package.transcript_text import render_transcript
from hosted import by_code_on
from tones import lay


def track(*bursts: tuple[float, float], seconds: float = 6.0, loud: int = 8000) -> bytes:
    """A track of ``seconds``, silent but for a 440 Hz tone over each burst,
    ``(started, ended)`` in seconds, and its quiet fade after it
    (:func:`~tones.lay`)."""
    samples = array.array("h", [0]) * int(seconds * SAMPLE_RATE)
    lay(samples, [(int(started * SAMPLE_RATE), int(ended * SAMPLE_RATE), loud)
                  for started, ended in bursts])
    return samples.tobytes()


def cut(pcm: bytes, at: float) -> bytes:
    """``pcm`` silent, every sample zero, from ``at`` seconds on: speech there
    stops at once, as where the line drops the audio an agent cleared."""
    first = int(at * SAMPLE_RATE) * SAMPLE_WIDTH
    return pcm[:first] + bytes(len(pcm) - first)


def _wav(path, pcm: bytes, *, channels: int = 1, rate: int = SAMPLE_RATE) -> None:
    with wave.open(str(path), "wb") as written:
        written.setnchannels(channels)
        written.setsampwidth(SAMPLE_WIDTH)
        written.setframerate(rate)
        written.writeframes(pcm)


def test_a_track_is_read_from_its_wav_file(tmp_path):
    pcm = track((0.5, 1.0), seconds=2.0)
    _wav(tmp_path / "one.wav", pcm)
    assert read_track(tmp_path / "one.wav") == pcm


def test_a_wav_file_in_another_format_is_refused(tmp_path):
    _wav(tmp_path / "stereo.wav", b"\0" * 64, channels=2, rate=16000)
    with pytest.raises(ValueError, match="2 channel"):
        read_track(tmp_path / "stereo.wav")


def test_speech_separated_by_less_than_the_turn_silence_is_one_utterance():
    tracks = {"agent": track((0.5, 1.5), (1.9, 2.4)), "simulated_user": track((3.0, 4.0))}
    assert utterances(tracks, turn_silence=0.7) == [
        {"speaker": "agent", "started": 0.5, "ended": 2.52},
        {"speaker": "simulated_user", "started": 3.0, "ended": 4.12}]
    assert [one["started"] for one in utterances(tracks, turn_silence=0.2)] == [0.5, 1.9, 3.0]


def test_an_utterance_starts_at_its_first_loud_frame_and_ends_a_hangover_after_its_last():
    """The fading end of a word is quieter than the threshold and not
    silent: the hangover holds it within the utterance, up to where the
    track ends."""
    assert hangover_frames() * FRAME_SECONDS == pytest.approx(HANGOVER_SECONDS)
    assert utterances({"agent": track((1.0, 2.0), (5.5, 6.0))}, turn_silence=0.7) == [
        {"speaker": "agent", "started": 1.0, "ended": 2.12},
        {"speaker": "agent", "started": 5.5, "ended": 6.0}]


@pytest.mark.parametrize("at", [2.0, 2.005, 2.01, 2.019, 2.5])
def test_speech_cut_off_into_silence_ends_at_its_last_loud_frame(at):
    """The agent's audio stops at ``at``, with no fade: its utterance ends
    with the frame the cut falls in, within a frame of it, and takes no
    hangover."""
    [said] = utterances({"agent": cut(track((1.0, 3.0)), at)}, turn_silence=0.7)
    assert said["started"] == 1.0
    assert 0 <= said["ended"] - at <= FRAME_SECONDS


def test_speech_cut_off_over_the_other_side_takes_no_hangover():
    """The customer cuts in at 1.5 s and the agent yields at 2.0 s, its audio
    dropped: its utterance ends at 2.0 s, where with a fade it would have
    held its hangover over the customer's speech."""
    customer = track((1.5, 3.0))
    yielded = utterances({"agent": cut(track((1.0, 2.5)), 2.0), "simulated_user": customer},
                         turn_silence=0.7)
    faded = utterances({"agent": track((1.0, 2.0)), "simulated_user": customer}, turn_silence=0.7)
    assert [one["ended"] for one in yielded] == [2.0, 3.12]
    assert [one["ended"] for one in faded] == [2.12, 3.12]


def test_a_fade_shorter_than_the_hangover_ends_where_the_silence_starts():
    """The fading end of a word reaches 0.06 s past its last loud frame, then
    the track is silent: the hangover holds the fade and stops there."""
    pcm = cut(track((1.0, 2.0)), 2.06)
    assert utterances({"agent": pcm}, turn_silence=0.7) == [
        {"speaker": "agent", "started": 1.0, "ended": 2.06}]
    assert untranscribed(pcm, [], turn_silence=0.7) == [(1.0, 2.06)]


def test_the_hangover_stops_where_the_other_side_starts_to_speak():
    """The customer starts 0.06 s after the agent's last loud frame: the
    agent's utterance ends there, and the customer did not cut in."""
    tracks = {"agent": track((1.0, 2.0)), "simulated_user": track((2.06, 3.0))}
    assert utterances(tracks, turn_silence=0.7) == [
        {"speaker": "agent", "started": 1.0, "ended": 2.06},
        {"speaker": "simulated_user", "started": 2.06, "ended": 3.12}]


def test_the_hangover_is_whole_where_the_two_sides_already_overlap():
    """The customer starts over the agent and goes on past it: the agent's
    fading end is held whole, over the customer's speech."""
    tracks = {"agent": track((1.0, 2.0)), "simulated_user": track((1.5, 3.0))}
    assert [one["ended"] for one in utterances(tracks, turn_silence=0.7)] == [2.12, 3.12]


def test_a_pause_counts_toward_the_turn_silence_from_the_end_of_the_hangover():
    apart = [one["started"] for one in utterances(
        {"agent": track((0.5, 1.5), (1.9, 2.4), (3.0, 3.5))}, turn_silence=0.4)]
    assert apart == [0.5, 3.0]


def test_a_silent_track_and_a_hum_under_the_floor_hold_no_speech():
    assert utterances({"agent": track(), "simulated_user": track((1.0, 2.0), loud=100)},
                      turn_silence=0.7) == []


def _word(started: float, ended: float, text: str = "word") -> dict:
    return {"text": text, "started": started, "ended": ended, "confidence": None}


def test_speech_no_word_covers_is_a_stretch_untranscribed():
    """The transcriber gave words for the first utterance and none for the
    second: the second, to the end of its hangover, is untranscribed."""
    pcm = track((0.5, 1.5), (3.0, 4.0))
    assert untranscribed(pcm, [_word(0.5, 1.0), _word(1.0, 1.5)], turn_silence=0.7) == [
        (3.0, 4.12)]
    assert untranscribed(pcm, [_word(0.5, 1.5), _word(3.0, 4.0)], turn_silence=0.7) == []


def test_speech_within_the_reach_of_a_word_is_covered_and_a_lost_end_is_not():
    """Speech a little past a word's times is that word's; the rest of an
    utterance whose words stop partway is untranscribed."""
    pcm = track((1.0, 3.0))
    reach = WORD_REACH_SECONDS
    assert untranscribed(pcm, [_word(1.0 + reach, 3.0 - reach)], turn_silence=0.7) == []
    assert untranscribed(pcm, [_word(1.0, 1.8)], turn_silence=0.7) == [(2.0, 3.12)]


def test_a_word_that_runs_on_past_its_utterance_by_a_turns_silence_ends_with_it():
    """A word the transcriber ends over silence and the next utterance ends with its own, and so
    does one starting just before an utterance; a word ending less than the turn's silence after
    its utterance, one within it and one in no utterance are as given. The speech after the word
    cut short is no longer covered by it."""
    pcm = track((1.0, 2.0), (4.0, 5.0))
    spoken = utterances({"track": pcm}, turn_silence=0.7)
    assert [one["ended"] for one in ended_within(
        [_word(1.5, 4.8), _word(3.98, 6.0), _word(1.6, 2.7), _word(1.0, 1.4), _word(2.5, 3.0)],
        spoken, turn_silence=0.7)] == [2.12, 5.12, 2.7, 1.4, 3.0]
    assert untranscribed(pcm, ended_within([_word(1.0, 4.8)], spoken, turn_silence=0.7),
                         turn_silence=0.7) == [(4.0, 5.12)]


def test_a_stretch_shorter_than_the_least_worth_transcribing_again_is_left():
    """An acknowledgement of 0.3 s, 0.42 s with its hangover, that the
    transcriber dropped is too short to transcribe again."""
    assert UNTRANSCRIBED_SECONDS == 0.5
    pcm = track((1.0, 2.0), (3.0, 3.3))
    assert untranscribed(pcm, [_word(1.0, 2.0)], turn_silence=0.7) == []


def test_the_threshold_is_set_relative_to_the_track_so_a_quiet_line_still_speaks():
    quiet = utterances({"simulated_user": track((1.0, 2.0), loud=900)}, turn_silence=0.7)
    assert quiet == [{"speaker": "simulated_user", "started": 1.0, "ended": 2.12}]


def test_the_silence_before_and_the_overlaps_follow_from_both_speakers():
    spoken = [{"speaker": "simulated_user", "started": 0.5, "ended": 2.0},
              {"speaker": "agent", "started": 2.8, "ended": 5.0},
              {"speaker": "simulated_user", "started": 4.5, "ended": 6.0}]
    first, second, third = timed(spoken)
    assert first["silence_before"] is None and first["overlaps"] == []
    assert second["silence_before"] == 0.8 and second["overlaps"] == [[4.5, 5.0]]
    assert third["silence_before"] == 0.0 and third["overlaps"] == [[4.5, 5.0]]


def test_utterances_that_start_together_each_have_no_silence_before_them():
    spoken = [{"speaker": "agent", "started": 1.0, "ended": 2.0},
              {"speaker": "simulated_user", "started": 1.0, "ended": 1.5}]
    assert [one["silence_before"] for one in timed(spoken)] == [0.0, 0.0]


def test_a_turn_silence_is_the_whole_frames_that_make_it_at_least():
    assert [silent_frames(seconds) for seconds in (0.1, 0.7, 0.71, 0.729, 2.0)] == [
        5, 35, 36, 37, 100]


def test_a_wav_file_is_written_once_for_every_reader(tmp_path):
    pcm = track((0.5, 1.0), seconds=2.0)
    write_track(tmp_path / "one.wav", pcm)
    assert (tmp_path / "one.wav").read_bytes() == wav(pcm)
    assert read_track(tmp_path / "one.wav") == pcm


def test_a_word_belongs_to_the_utterance_holding_its_midpoint_else_the_nearest():
    spoken = [{"speaker": "agent", "started": 0.0, "ended": 1.0},
              {"speaker": "agent", "started": 3.0, "ended": 4.0}]
    words = [{"speaker": "agent", "text": "in", "started": 0.2, "ended": 0.4},
             {"speaker": "agent", "text": "near", "started": 2.6, "ended": 2.8},
             {"speaker": "simulated_user", "text": "nobody's", "started": 0.2, "ended": 0.4}]
    assert [[word["text"] for word in mine] for mine in placed(words, spoken)] == [
        ["in"], ["near"]]


def _episode():
    spoken = [{"speaker": "simulated_user", "started": 0.5, "ended": 2.0},
              {"speaker": "agent", "started": 3.5, "ended": 5.0},
              {"speaker": "simulated_user", "started": 6.0, "ended": 7.0}]
    words = [{"speaker": "simulated_user", "text": "Cancel", "started": 0.6, "ended": 1.0,
              "confidence": 0.9},
             {"speaker": "simulated_user", "text": "it.", "started": 1.1, "ended": 1.4,
              "confidence": None},
             {"speaker": "agent", "text": "Done.", "started": 3.6, "ended": 4.0,
              "confidence": 0.8},
             {"speaker": "simulated_user", "text": "Thanks.", "started": 6.1, "ended": 6.5,
              "confidence": 0.7}]
    calls = [{"name": "cancel_order", "arguments": {"order_id": "A1"},
              "result": {"outcome": "cancelled"}, "error": None, "via": "otel", "at": 2.4},
             {"name": "look_up_order", "arguments": {"order_id": "A1"},
              "result": {"status": "cancelled"}, "error": None, "via": "otel", "at": 7.5}]
    told = [{"text": "Be brief.", "tools": [], "at": 0.1}]
    return spoken_turns(spoken, words, calls, told)


def test_the_turns_are_the_utterances_in_order_with_their_words_calls_and_timing():
    turns = _episode()
    assert [(turn["sender"], turn["text"]) for turn in turns] == [
        ("simulated_user", "Cancel it."), ("agent", "Done."), ("simulated_user", "Thanks."),
        ("agent", "")]
    assert [call["name"] for call in turns[1]["calls"]] == ["cancel_order"]
    assert turns[1]["instructions"] == "Be brief."
    assert turns[1]["silence_before"] == 1.5
    last = turns[-1]
    assert [call["name"] for call in last["calls"]] == ["look_up_order"]
    assert last["started"] is None and last["silence_before"] is None


def test_a_call_is_placed_in_the_utterance_it_was_made_in():
    # Calls made partway through the answers that state what they returned,
    # one between two answers, and one after the last.
    spoken = [{"speaker": "simulated_user", "started": 1.08, "ended": 3.46},
              {"speaker": "agent", "started": 5.04, "ended": 21.38},
              {"speaker": "agent", "started": 22.78, "ended": 25.92},
              {"speaker": "simulated_user", "started": 27.6, "ended": 29.78},
              {"speaker": "agent", "started": 31.44, "ended": 59.34},
              {"speaker": "agent", "started": 65.7, "ended": 75.86}]
    made = [("get_orders", 5.164), ("check_stock", 26.0), ("quote_return", 31.581),
            ("create_return", 66.467), ("issue_label", 67.255), ("transfer", 80.0)]
    calls = [{"name": name, "arguments": {}, "result": {}, "error": None, "at": at}
             for name, at in made]
    turns = spoken_turns(spoken, [], calls)
    assert [(turn["started"], [call["name"] for call in turn["calls"]])
            for turn in turns if turn["sender"] == "agent"] == [
        (5.04, ["get_orders"]), (22.78, []), (31.44, ["check_stock", "quote_return"]),
        (65.7, ["create_return", "issue_label"]), (None, ["transfer"])]
    assert made_in(spoken[1:3], 21.38) == 0 and made_in(spoken[1:3], 21.39) == 1


def test_each_snapshot_stands_after_the_calls_made_before_it_was_taken():
    turns = _episode()
    # The line: message 1, call 1, response 1, message 2, call 2, response 2.
    assert snapshot_points(turns, [0.0, 2.2, 5.5, 6.8, 7.2, 9.0]) == [0, 1, 3, 3, 4, 6]


def _recorded():
    turns = _episode()
    row = {"status": "completed", "stop_reason": "done", "turns": turns,
           "speech": {"snapshots": [0.0, 5.5, 9.0], "recordings": {
        "agent": {"path": "recordings/a.agent.wav", "seconds": 9.5},
        "simulated_user": {"path": "recordings/a.simulated_user.wav", "seconds": 9.25}}}}
    before = {"orders": [{"order_id": "A1", "status": "processing"}]}
    after = {"orders": [{"order_id": "A1", "status": "cancelled"}]}
    return as_recorded(row, [before, after, after], {}, {
        "type": "object", "properties": {"orders": {"type": "array", "items": {
            "type": "object", "properties": {"order_id": {"type": "string"},
                                             "status": {"type": "string"}}}}}})


def test_a_requirement_reads_the_timing_and_the_records_of_a_spoken_episode():
    @requirement(statement="The desk answers within two seconds of the customer finishing.")
    def answers_promptly():
        for response in conversation.responses:
            if response.silence_before is not None:
                check(response.silence_before <= 2.0)

    @requirement(statement="The desk cancels an order only while it is processing.")
    def cancels_only_while_processing():
        for call in conversation.calls:
            if call.name == "cancel_order":
                [order] = records(before=call)["orders"]
                check(order["status"] == "processing")

    recorded = _recorded()
    assert by_code_on(answers_promptly, recorded).outcome == "no breach"
    assert by_code_on(cancels_only_while_processing, recorded).outcome == "no breach"
    run = RequirementRun(recorded)
    run.through(answers_promptly)
    assert any(read.path == ("silence_before",) and read.value == 1.5
               for one in run.checks for read in one.reads)


def test_a_spoken_episode_ended_as_its_recording_does_and_each_side_says_so():
    @requirement(statement="The desk does not leave the customer waiting at the end.")
    def ends_promptly():
        [last] = conversation.messages[-1:]
        check(conversation(after=last).ended - last.ended <= 5.0)

    run = RequirementRun(_recorded())
    run.through(ends_promptly)
    assert _recorded().conversation().ended == 9.5
    assert by_code_on(ends_promptly, _recorded()).outcome == "no breach"
    assert any(read.subject == "conversation" and read.path == ("ended",) and read.value == 9.5
               for one in run.checks for read in one.reads)


def test_a_call_says_when_it_was_made_and_a_read_of_it_is_kept():
    @requirement(statement="The desk cancels the order before it answers.")
    def cancels_before_answering():
        for response in conversation.responses:
            for call in response.calls:
                if response.started is not None:
                    check(call.at <= response.started)

    recorded = _recorded()
    assert [call.at for call in recorded.conversation().calls] == [2.4, 7.5]
    run = RequirementRun(recorded)
    run.through(cancels_before_answering)
    assert any(read.subject == "call 1" and read.path == ("at",) and read.value == 2.4
               for one in run.checks for read in one.reads)


def test_a_text_episode_has_no_timing():
    recorded = as_recorded({"status": "completed", "stop_reason": "done", "turns": [
        {"sender": "simulated_user", "text": "Hi.", "status": "accepted"},
        {"sender": "agent", "text": "Done.", "status": "accepted",
         "calls": [{"name": "cancel_order", "arguments": {}, "result": {}, "error": None}]}]},
        [{}, {}, {}], {}, {"type": "object", "properties": {}})
    [message] = recorded.conversation().messages
    assert (message.started, message.ended, message.silence_before, message.overlaps) == (
        None, None, None, None)
    assert recorded.conversation().ended is None
    [call] = recorded.conversation().calls
    assert call.at is None


def test_a_spoken_transcript_shows_when_each_turn_was_spoken():
    shown = render_transcript(transcript(_episode()))
    assert "[message 1, 0:00.50–0:02.00] Cancel it." in shown
    assert "[response 2] " in shown
    assert clock(63.456) == "1:03.46"


def test_a_turns_text_is_read_without_the_mark_over_speech_no_word_was_heard_of():
    assert unmarked(f"Your refund {UNTRANSCRIBED} goes back to the card.") == (
        "Your refund goes back to the card.")
    assert unmarked(UNTRANSCRIBED) == "" and unmarked("Hello.") == "Hello."


def test_a_comparison_counts_no_mark_among_the_words_the_agent_says(tmp_path):
    turns = [{"sender": "agent", "status": "accepted", "text": f"Hello {UNTRANSCRIBED} there."},
             {"sender": "simulated_user", "status": "accepted", "text": "Hi."}]
    (tmp_path / "episodes.jsonl").write_text(
        json.dumps({"episode": "one", "stop_reason": "done", "turns": turns}) + "\n",
        encoding="utf-8")
    assert _agent_words_per_conversation([("a", tmp_path, {})]) == 2
