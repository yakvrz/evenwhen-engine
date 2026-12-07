"""A spoken episode played over a voice endpoint, with every seat faked: the
counterpart speaking for itself on a live session of its own, joined to the
agent's channel in the format the agent names, the transcriber hearing both
tracks once it has ended, the recording kept as evidence and measured, and
the turns its timing makes read by a requirement's code."""
from __future__ import annotations

import hashlib
import json
import math
import time
from itertools import pairwise

import pytest

import voice_desk
from conftest import planned_row, write_planned
from evenwhen.cli.printed import PRINTED
from evenwhen.core.contracts import COUNTERPART_STAGE, TRANSCRIBER_STAGE
from evenwhen.core.data import read_jsonl
from evenwhen.core.endings import cut_off
from evenwhen.core.transcript import placed
from evenwhen.environment.setups import Setups
from evenwhen.episodes import spoken
from evenwhen.episodes.model_prompt import (
    CUT_IN,
    OPENING,
    SPOKEN_MANNER_HEADING,
    SPOKEN_PROMPT_VERSION,
)
from evenwhen.episodes.planned import PAUSE_SECONDS, cued, paused, setup_seed
from evenwhen.episodes.receiver import Receiver
from evenwhen.episodes.runner import play_episodes
from evenwhen.episodes.settings import Players, PlayingLimits, Spans
from evenwhen.episodes.shown_brief import render_brief
from evenwhen.episodes.sources import AgentSource
from evenwhen.episodes.spoken import HANG_UP_SECONDS
from evenwhen.evaluation import carried
from evenwhen.evaluation.report import execution
from evenwhen.package.loaded import StepFailed
from evenwhen.package.loader import load
from evenwhen.package.outcomes import by_code
from evenwhen.package.speech_measures import measured_in
from evenwhen.package.spoken import FRAME_SECONDS, HANGOVER_SECONDS, WORD_REACH_SECONDS
from evenwhen.package.tracks import read_track, seconds_of, utterances
from evenwhen.runs import artifacts as run_artifacts
from evenwhen.runs.call_health import analyze_component
from evenwhen.runs.evidence import episode_snapshots


def _play(tmp_path, package, live, transcription, max_turns=32, max_call_seconds=600.0,
          episodes=1, receiver=None):
    """``episodes`` episodes of the order desk reached as a voice,
    ``package``, played with the counterpart's sessions at ``live`` and the
    transcriber at ``transcription``, the agent's spans waited for at
    ``receiver`` where one is given."""
    planned = write_planned(tmp_path / "planned.jsonl", [planned_row(
        scenario="asks_to_cancel_a_shipped_order", episode=f"episode_{number:03d}",
        number=number) for number in range(1, episodes + 1)])
    return play_episodes(observer=PRINTED, package=package, planned_path=planned, run_dir=tmp_path / "run",
                         players=Players(AgentSource(None, agent_version="desk-v1"),
                                         live.counterpart(transcription.transcriber()),
                                         spoken=True),
                         limits=PlayingLimits(max_turns=max_turns,
                                              max_call_seconds=max_call_seconds,
                                              max_parallelism=1),
                         spans=Spans(receiver))


@pytest.fixture(scope="module")
def played(tmp_path_factory):
    """One episode of the order desk reached as a voice, played."""
    tmp_path = tmp_path_factory.mktemp("spoken")
    package = load(voice_desk.package(tmp_path))
    accounts = package.environment.create_account.__globals__["_ACCOUNTS"]
    with pytest.MonkeyPatch.context() as monkeypatch, \
            voice_desk.the_desk(accounts, monkeypatch) as (desk, live, transcription):
        result = _play(tmp_path, package, live, transcription)
    return {"package": package, "out": tmp_path / "run", "row": result["episodes"][0],
            "desk": desk, "live": live, "transcription": transcription}


def test_the_episode_is_the_turns_its_timing_makes_with_the_words_heard_in_them(played):
    row = played["row"]
    assert (row["status"], row["stop_reason"], row["stopped_by"]) == ("completed", "done",
                                                                      "agent")
    said = [(turn["sender"], turn["text"]) for turn in row["turns"]]
    answers = [voice_desk.SCRIPT[one][0] for one in voice_desk.CONVERSATION]
    assert said == [turn for pair in zip(
        [("counterpart", one) for one in voice_desk.CONVERSATION],
        [("agent", one) for one in answers], strict=True) for turn in pair]
    response = row["turns"][3]
    [call] = response["calls"]
    assert (call["name"], call["via"]) == ("look_up_order", "channel")
    assert row["turns"][2]["ended"] <= call["at"] <= response["started"]
    assert all(turn["started"] < turn["ended"] for turn in row["turns"])
    assert response["silence_before"] < 2.0 and response["traceparent"].startswith("00-")
    assert [turn["done"] for turn in row["turns"] if turn["sender"] == "agent"] == [
        False, False, True]


def test_the_agent_was_reached_with_the_session_and_one_traceparent_for_the_episode(played):
    [headers] = played["desk"].headers
    row = played["row"]
    assert headers["x-session-id"] == row["session_id"]
    assert {turn["traceparent"] for turn in row["turns"] if turn["sender"] == "agent"} == {
        headers["traceparent"]}
    assert played["desk"].heard == list(voice_desk.CONVERSATION)


def test_the_counterpart_is_a_session_told_its_brief_and_manner_and_that_it_opens(played):
    [session] = played["live"].sessions
    row = played["row"]
    assert session["path"] == "/v1/live/sessions"
    assert session["headers"]["authorization"] == "Bearer a key the fakes take"
    started = session["start"]["session"]
    assert started["model"] == "fake-live"
    assert started["audio"] == {"format": {"type": "audio/pcm", "rate": 24000},
                                "output": {"voice": "calm"}}
    instructions = started["instructions"]
    assert instructions.startswith("You are on a phone call with the agent")
    assert "never as an assistant" in instructions and "you speak first" in instructions
    assert instructions.endswith(
        f"{render_brief(row['brief'])}\n\n{SPOKEN_MANNER_HEADING}\n{row['manner']}")
    assert row["manner"] == voice_desk.MANNER
    [opening] = started["input"]
    assert opening == {"type": "message", "role": "developer",
                       "content": [{"type": "input_text", "text": OPENING}]}
    assert [one["content"] for one in session["commentary"]] == [OPENING]
    assert session["closed"]


def test_the_session_is_one_call_of_the_counterparts_priced_by_the_seconds_it_reports(played):
    out, row = played["out"], played["row"]
    [logged] = list(read_jsonl(run_artifacts.call_log(out, COUNTERPART_STAGE)))
    [session] = played["live"].sessions
    assert logged["status"] == "accepted" and logged["model"] == "fake-live"
    assert logged["prompt"] == session["start"]["session"]["instructions"]
    assert logged["output"] == "".join(one["text"] for one in row["speech"]["said"])
    assert logged["template_version"] == SPOKEN_PROMPT_VERSION
    assert logged["audio_seconds"] == session["seconds"]
    recorded = row["speech"]["recordings"]["agent"]["seconds"]
    assert recorded <= logged["latency_ms"] / 1000 <= recorded + 5


def test_the_recording_is_kept_and_its_timing_is_read_again_from_it(played):
    row, out = played["row"], played["out"]
    speech = row["speech"]
    tracks = {}
    for speaker, held in speech["recordings"].items():
        path = out / held["path"]
        assert path.parent.name == run_artifacts.RECORDINGS_DIR
        assert hashlib.sha256(path.read_bytes()).hexdigest() == held["sha256"]
        tracks[speaker] = read_track(path)
    package = played["package"]
    assert utterances(tracks, turn_silence=package.speaks.turn_silence) == speech["utterances"]
    assert len(speech["utterances"]) == len(row["turns"])
    assert speech["transcript"]["model"] == "fake-transcriber"
    assert any(word["confidence"] == 0.4 for word in speech["transcript"]["words"])
    assert 99 < speech["clock_offset"] < 101
    assert len(speech["snapshots"]) == row["snapshots"]
    assert {out / held["path"] for held in speech["recordings"].values()} <= set(
        run_artifacts.evidence_files(out))


def test_an_agent_that_names_no_format_is_recorded_as_pcm_at_the_lines_rate(played):
    assert played["row"]["speech"]["agent_audio"] == {"encoding": "pcm16", "sample_rate": 24000}
    [frames] = played["desk"].frames
    assert {len(one) for one in frames} == {960}


def test_an_endpoint_naming_no_parameters_is_sent_no_text_but_the_counterparts_track(played):
    """The frames the desk was sent are the counterpart's track as it is
    recorded, byte for byte, from the episode's start to where the desk
    stopped reading, after its ``done``."""
    [frames] = played["desk"].frames
    assert frames and all(isinstance(one, bytes) for one in frames)
    heard = b"".join(frames)
    kept = played["row"]["speech"]["recordings"]["counterpart"]
    assert heard == read_track(played["out"] / kept["path"])[:len(heard)]


def _heard_by_the_session(speech) -> list[dict]:
    """What the counterpart's session reports it heard of the desk's three
    answers: the first two, and the last where the line ran on long enough
    after it. The session reports an utterance once ten frames of silence
    follow it, and the line stops once the desk's last answer has played, so
    whether it is reported depends on how soon the player stops the line."""
    heard = speech["heard"]
    assert len(heard) in (2, 3)
    return heard


def test_the_counterparts_own_transcripts_are_kept_on_the_episodes_clock(played):
    speech = played["row"]["speech"]
    answers = [voice_desk.SCRIPT[one][0] for one in voice_desk.CONVERSATION]
    heard = _heard_by_the_session(speech)
    assert [one["text"] for one in heard] == answers[:len(heard)]
    mine = [one for one in speech["utterances"] if one["speaker"] == "counterpart"]
    words = [{"speaker": "counterpart", **one} for one in speech["said"]]
    assert ["".join(one["text"] for one in held) for held in placed(words, mine)] == list(
        voice_desk.CONVERSATION)
    for fragment, utterance in zip([held[0] for held in placed(words, mine)], mine, strict=True):
        assert abs(fragment["started"] - utterance["started"]) < 0.3
    agents = [one for one in speech["utterances"] if one["speaker"] == "agent"]
    for one, utterance in zip(heard, agents, strict=False):
        assert abs(one["started"] - utterance["started"]) < 0.3


def _level(words: int, seconds: float) -> float:
    """The level of an utterance of ``words`` words as the fakes say them,
    ``seconds`` long, in decibels of full scale: a tone burst of 8 frames
    for each word, as loud as a sine of 8000, and silence in its other
    frames."""
    return 10 * math.log10(8000 ** 2 / 2 * 8 * words / round(seconds / FRAME_SECONDS)
                           / 32768 ** 2)


def test_the_recorded_call_is_measured_from_its_evidence_by_what_the_fakes_said_and_heard(
        played):
    row = played["row"]
    assert "metrics" not in row["speech"]
    measures, turns = measured_in(played["out"], row["speech"]), row["turns"]
    answers = [voice_desk.SCRIPT[one][0] for one in voice_desk.CONVERSATION]
    said = {"agent": [len(one.split()) for one in answers],
            "counterpart": [len(one.split()) for one in voice_desk.CONVERSATION]}
    assert said == {"agent": [4, 8, 9], "counterpart": [6, 3, 4]}
    lasted = {side: [one["ended"] - one["started"] for one in row["speech"]["utterances"]
                     if one["speaker"] == side] for side in said}
    frames = {side: [round(one / FRAME_SECONDS) for one in held] for side, held in lasted.items()}
    # An utterance of n words lasts 12n - 4 frames of 0.02 seconds and the
    # hangover's 6, the customer's three 3.24 seconds for 13 words; the
    # desk's last ends sooner where the recording ends within its hangover.
    assert frames["counterpart"] == [12 * one + 2 for one in said["counterpart"]]
    assert frames["agent"][:2] == [12 * one + 2 for one in said["agent"][:2]]
    assert 12 * 9 - 4 <= frames["agent"][2] <= 12 * 9 + 2
    spoke = {side: sum(held) for side, held in lasted.items()}
    assert measures["speech_rate"] == {"agent": round(21 / spoke["agent"] * 60, 3),
                                       "simulated_user": 240.741}
    assert measures["talk_share"] == round(spoke["agent"] / sum(spoke.values()), 3)
    # Each answer begins once the customer has finished, after a silence.
    assert measures["response_latency"] == [
        turn["silence_before"] for turn in turns if turn["sender"] == "agent"]
    assert measures["talk_over"] == {"responses": 0, "seconds": 0.0}
    assert measures["barge_in"] == {"seconds": [], "spoken_through": 0}
    assert measures["first_response"] == turns[1]["started"]
    assert measures["longest_silence"] == round(max(
        later["started"] - earlier["ended"] for earlier, later in pairwise(turns)), 3)
    assert measures["duration"] == row["speech"]["recordings"]["agent"]["seconds"]
    # The transcriber hears every tone; the session heard the desk's first
    # two answers, and its last where the line ran on long enough after it
    # (:func:`_heard_by_the_session`): where it did not, 9 words the
    # transcriber gives over the 12 the session heard, and none missing.
    assert measures["simulated_user_transcript_error"] == 0.0
    missed_the_last = len(_heard_by_the_session(row["speech"])) == 2
    assert measures["agent_transcript_error"] == (0.75 if missed_the_last else 0.0)
    assert measures["agent_words_missing"] == 0
    # The gap between two of the desk's words is its own, sent with them,
    # and the line filled nothing within an answer: no dropout.
    assert measures["dropouts"] == {"agent": 0}
    assert measures["clipping"] == {"agent": 0.0, "simulated_user": 0.0}
    # Of three utterances' levels, the 90th percentile less the 10th is 0.8
    # of the loudest less the quietest.
    for side, counts in said.items():
        quietest, middle, loudest = sorted(_level(one, seconds)
                                           for one, seconds in zip(counts, lasted[side], strict=True))
        loudness = measures["loudness"][{"counterpart": "simulated_user"}.get(side, side)]
        assert loudness["median"] == pytest.approx(middle, abs=0.02)
        assert loudness["spread"] == pytest.approx(
            0.8 * (loudest - quietest), abs=0.02)


def _answers(speech) -> list[dict]:
    """The desk's utterances."""
    return [one for one in speech["utterances"] if one["speaker"] == "agent"]


def test_the_line_keeps_the_pauses_it_filled_before_each_answer_and_none_is_a_dropout(played):
    """The desk sends each answer whole, each word followed by a quiet fade
    of its own: the line fills the desk's track from the end of what it sent
    to its next answer, and from its last to the end of the call."""
    row = played["row"]
    speech = row["speech"]
    first, second, third = _answers(speech)
    sent = [round(one["started"] + seconds_of(voice_desk.say(voice_desk.SCRIPT[said][0])), 3)
            for one, said in zip((first, second, third), voice_desk.CONVERSATION, strict=True)]
    filled = speech["agent_filled"]
    assert filled[:3] == [[0.0, first["started"]], [sent[0], second["started"]],
                          [sent[1], third["started"]]]
    assert filled[3:] in ([], [[sent[2],
                                speech["recordings"]["agent"]["seconds"]]])
    assert measured_in(played["out"], speech)["dropouts"] == {"agent": 0}


def test_audio_the_desk_sends_late_mid_word_is_a_stretch_the_line_filled_and_a_dropout(
        tmp_path, monkeypatch):
    """The rest of each answer comes a tenth of a second after the first half
    of its first word has played: the line fills the desk's track from the
    end of that half until the rest arrives, the word on both sides of it and
    the customer silent, a cut through the desk's speech."""
    package, listening = _desk(tmp_path, monkeypatch)
    with listening as (desk, live, transcription):
        desk.late = 0.1
        [row] = _play(tmp_path, package, live, transcription)["episodes"]
    assert (row["status"], row["stop_reason"]) == ("completed", "done")
    speech = row["speech"]
    answers = _answers(speech)
    inside = [[stretch for stretch in speech["agent_filled"]
               if one["started"] <= stretch[0] and stretch[1] <= one["ended"] - HANGOVER_SECONDS]
              for one in answers]
    assert [[started for started, _ended in held] for held in inside] == [
        [round(one["started"] + voice_desk.WORD_SECONDS / 2, 3)] for one in answers]
    assert all(ended - started >= 0.06 for held in inside for started, ended in held)
    assert measured_in(tmp_path / "run", speech)["dropouts"] == {"agent": 3}


def test_the_transcriber_hears_the_two_tracks_once_the_episode_has_ended(played):
    out, transcription = played["out"], played["transcription"]
    assert len(transcription.requests) == 2
    rows = list(read_jsonl(run_artifacts.call_log(out, TRANSCRIBER_STAGE)))
    assert sorted(row["unit_id"].rsplit(":", 1)[1] for row in rows) == ["agent", "counterpart"]
    assert all(one["status"] == "accepted" and one["audio_seconds"] > 0 for one in rows)
    assert all(one["headers"]["Authorization"] == "Bearer a key the fakes take"
               for one in transcription.requests)


def test_the_two_tracks_are_transcribed_at_once_while_the_agents_spans_are_waited_for(
        tmp_path, monkeypatch):
    package, listening = _desk(tmp_path, monkeypatch,
                               transcription=voice_desk.Transcription(delay=1.0))
    receiver = Receiver(0, wait_seconds=1.5).start()
    waited = []
    waiting = receiver.spans_for
    monkeypatch.setattr(receiver, "spans_for",
                        lambda traces: (waiting(traces), waited.append(time.monotonic()))[0])
    try:
        with listening as (_desk_listening, live, transcription):
            [row] = _play(tmp_path, package, live, transcription, receiver=receiver)["episodes"]
    finally:
        receiver.stop()
    assert row["status"] == "completed"
    first, second = sorted(transcription.requests, key=lambda one: one["arrived"])
    assert second["arrived"] < first["answered"]
    [done_waiting] = waited
    assert all(one["arrived"] < done_waiting for one in (first, second))


@pytest.mark.parametrize("refuses", [1, 100])
def test_a_transcriber_that_fails_is_asked_again_on_the_recording_and_the_call_not_replayed(
        tmp_path, monkeypatch, refuses):
    """The transcriber refuses its first request, or every one: the track is
    transcribed again from the recording, and a call it never transcribes
    fails to run on Evenwhen's side, played once."""
    monkeypatch.setattr(spoken, "TRANSCRIBED_AGAIN_SECONDS", 0.0)
    package, listening = _desk(tmp_path, monkeypatch,
                               transcription=voice_desk.Transcription(refuses=refuses))
    with listening as (_desk_listening, live, transcription):
        played = _play(tmp_path, package, live, transcription)
    assert len(live.sessions) == 1
    if refuses == 1:
        [row] = played["episodes"]
        assert row["status"] == "completed" and row["failed_attempts"] == []
        assert transcription.refused == 1 and len(transcription.requests) == 2
        return
    assert played["episodes"] == []
    assert transcription.refused == 2 * spoken.TRANSCRIPTION_ROUNDS
    [failed] = list(read_jsonl(tmp_path / "run" / run_artifacts.FAILED_TO_RUN))
    [attempt] = failed["attempts"]
    assert attempt["charged_to"] == "Evenwhen"
    assert "the transcriber failed on the call's recording 3 times" in attempt["reason"]


def test_a_stretch_the_transcriber_drops_is_heard_again_and_read_in_the_customers_own_words(
        tmp_path, monkeypatch):
    """The transcriber never hears the customer's "It is W4400.": that
    utterance is sent to it again on its own and gives nothing again. The
    transcript's words hold none of it, and the customer's turn reads the
    words its session says it said there, over the speech no word covers,
    with no mark."""
    missed = voice_desk.Transcription(misses=frozenset({"It", "is", "W4400."}))
    package, listening = _desk(tmp_path, monkeypatch, transcription=missed)
    with listening as (_desk_listening, live, transcription):
        [row] = _play(tmp_path, package, live, transcription)["episodes"]
    speech = row["speech"]
    second = [one for one in speech["utterances"] if one["speaker"] == "counterpart"][1]
    assert speech["transcript"]["retried"] == [
        {"speaker": "counterpart", "started": second["started"], "ended": second["ended"],
         "words": 0}]
    assert not any(word["text"] == "W4400." for word in speech["transcript"]["words"])
    messages = [turn for turn in row["turns"] if turn["sender"] == "counterpart"]
    assert [(turn["text"], turn["words_from"]) for turn in messages] == [
        (line, "said") for line in voice_desk.CONVERSATION]
    placed_in = [word for word in speech["words"] if word["text"] in ("It", "is", "W4400.")]
    assert all(second["started"] <= word["started"] < word["ended"] <= second["ended"]
               for word in placed_in) and len(placed_in) == 3
    # The two tracks are transcribed at once, and the stretch after them.
    sent = sorted(one["seconds"] for one in transcription.requests)
    assert len(sent) == 3 and sent[0] == pytest.approx(
        second["ended"] - second["started"] + 2 * WORD_REACH_SECONDS)
    rows = list(read_jsonl(run_artifacts.call_log(tmp_path / "run", TRANSCRIBER_STAGE)))
    by_unit = {one["unit_id"].split(":", 2)[2]: one for one in rows}
    assert sorted(by_unit) == ["agent", "counterpart", "counterpart:retry:1"]
    assert by_unit["counterpart:retry:1"]["audio_seconds"] == pytest.approx(sent[0], abs=0.001)
    # The customer's pace counts the 10 words the transcriber heard.
    spoke = sum(one["ended"] - one["started"] for one in speech["utterances"]
                if one["speaker"] == "counterpart")
    assert measured_in(tmp_path / "run", speech)["speech_rate"]["simulated_user"] == round(
        10 / spoke * 60, 3)


def test_a_word_the_transcriber_ends_past_its_utterance_ends_there_and_the_speech_after_is_heard_again(
        tmp_path, monkeypatch):
    """The transcriber gives "order." an end ten seconds after it, over the silence and the
    customer's whole "It is W4400.", which it never hears. The word ends with the utterance it is
    in, so the customer's first turn reads it, and the speech after it is no longer taken as
    covered: that utterance is sent to the transcriber again on its own, and its turn reads the
    words the customer's session says it said there."""
    overrun = voice_desk.Transcription(misses=frozenset({"It", "is", "W4400."}),
                                       overruns={"order.": 10.0})
    package, listening = _desk(tmp_path, monkeypatch, transcription=overrun)
    with listening as (_desk_listening, live, transcription):
        [row] = _play(tmp_path, package, live, transcription)["episodes"]
    speech = row["speech"]
    first, second = [one for one in speech["utterances"] if one["speaker"] == "counterpart"][:2]
    [order] = [word for word in speech["transcript"]["words"] if word["text"] == "order."]
    assert order["ended"] == first["ended"]
    assert speech["transcript"]["retried"] == [
        {"speaker": "counterpart", "started": second["started"], "ended": second["ended"],
         "words": 0}]
    messages = [turn for turn in row["turns"] if turn["sender"] == "counterpart"]
    assert [turn["text"] for turn in messages] == list(voice_desk.CONVERSATION)
    assert len(transcription.requests) == 3


def test_a_word_the_transcriber_mishears_reads_as_the_customer_said_it(tmp_path, monkeypatch):
    """The transcriber hears the customer's "W4400." as "W4480.": the
    transcript keeps what it heard, and the customer's turn, and a rule's
    code reading it, read what the customer said, at the times the
    transcriber heard it."""
    mishearing = voice_desk.Transcription(mishears={"W4400.": "W4480."})
    package, listening = _desk(tmp_path, monkeypatch, transcription=mishearing)
    with listening as (_desk_listening, live, transcription):
        [row] = _play(tmp_path, package, live, transcription)["episodes"]
    speech = row["speech"]
    [heard] = [word for word in speech["transcript"]["words"] if word["text"] == "W4480."]
    [said] = [word for word in speech["words"] if word["text"] == "W4400."]
    assert (said["started"], said["ended"], said["from"], said["confidence"]) == (
        heard["started"], heard["ended"], "said", None)
    messages = [turn for turn in row["turns"] if turn["sender"] == "counterpart"]
    assert messages[1]["text"] == "It is W4400." and messages[1]["words_from"] == "said"
    assert all(turn["words_from"] == "transcriber" for turn in row["turns"]
               if turn["sender"] == "agent")
    recorded = package.recorded(row, episode_snapshots(tmp_path / "run", [row])[row["episode"]])
    assert [one.text for one in recorded.conversation().messages][1] == "It is W4400."


def test_words_the_customers_session_reports_but_never_spoke_are_in_no_turn(
        tmp_path, monkeypatch):
    """The session reports saying more after "It is W4400." than it spoke,
    as a session cut off in a reply does: no speech is on the customer's
    track there, so the words are in no turn and no word the turns read."""
    package, listening = _desk(tmp_path, monkeypatch, live=voice_desk.LiveServer(
        says_more={"It is W4400.": "Or maybe it was W4500."}))
    with listening as (_desk_listening, live, transcription):
        [row] = _play(tmp_path, package, live, transcription)["episodes"]
    speech = row["speech"]
    assert "Or maybe it was W4500." in "".join(one["text"] for one in speech["said"])
    messages = [turn["text"] for turn in row["turns"] if turn["sender"] == "counterpart"]
    assert messages == list(voice_desk.CONVERSATION)
    assert not any(word["text"] == "W4500." for word in speech["words"])


def test_a_session_reporting_nothing_it_said_leaves_the_customers_turns_to_the_transcriber(
        tmp_path, monkeypatch):
    package, listening = _desk(tmp_path, monkeypatch,
                               live=voice_desk.LiveServer(reports_nothing=True))
    with listening as (_desk_listening, live, transcription):
        [row] = _play(tmp_path, package, live, transcription)["episodes"]
    assert row["speech"]["said"] == []
    messages = [turn for turn in row["turns"] if turn["sender"] == "counterpart"]
    assert [(turn["text"], turn["words_from"]) for turn in messages] == [
        (line, "transcriber") for line in voice_desk.CONVERSATION]
    assert row["speech"]["words"] == [{**word, "from": "transcriber"}
                                      for word in row["speech"]["transcript"]["words"]]


def test_a_requirement_reads_the_spoken_episode_as_it_reads_a_text_one(played):
    package, out, row = played["package"], played["out"], played["row"]
    snapshots = episode_snapshots(out, [row])[row["episode"]]
    recorded = package.recorded(row, snapshots)
    by_name = {one.name: one for one in package.requirements}
    assert by_code(by_name["answers_promptly"], recorded).outcome == "no breach"
    reached = by_code(by_name["tells_whether_it_can_be_cancelled"], recorded)
    assert reached.judged and not reached.stopped


def _until(holds, seconds: float = 5.0) -> bool:
    """Whether ``holds()`` comes true within ``seconds``."""
    deadline = time.monotonic() + seconds
    while not holds():
        if time.monotonic() > deadline:
            return False
        time.sleep(0.02)
    return True


def _desk(tmp_path, monkeypatch, secret_headers=None, parameters=None, interrupts=None,
          pauses=None, turn_silence=0.3, done_after_silence=3.0, **seats):
    """The order desk reached as a voice, its endpoint taking
    ``secret_headers``, ``parameters``, ``turn_silence`` and
    ``done_after_silence`` and its brief giving ``interrupts`` and ``pauses``,
    loaded, and its desk and seats listening."""
    package = load(voice_desk.package(tmp_path / "package", secret_headers=secret_headers,
                                      parameters=parameters, interrupts=interrupts,
                                      pauses=pauses,
                                      turn_silence=turn_silence,
                                      done_after_silence=done_after_silence))
    accounts = package.environment.create_account.__globals__["_ACCOUNTS"]
    return package, voice_desk.the_desk(accounts, monkeypatch, **seats)


def test_a_channel_that_does_not_open_is_the_agents_failure_and_is_not_played_again(
        tmp_path, monkeypatch):
    package, listening = _desk(tmp_path, monkeypatch)
    with listening as (_desk_listening, live, transcription):
        monkeypatch.setenv("DESK_VOICE_URL", "ws://127.0.0.1:9/v1/voice")
        [row] = _play(tmp_path, package, live, transcription)["episodes"]
    [turn] = row["turns"]
    assert (row["status"], turn["charged_to"]) == ("failed", "the agent")
    assert "did not open" in turn["reason"] and "speech" not in row
    assert row["failed_attempts"] == []
    # The session, opened first, is closed, and is no failure of its own: it
    # was not used.
    [session] = live.sessions
    assert session["closed"]
    [logged] = list(read_jsonl(run_artifacts.call_log(tmp_path / "run", COUNTERPART_STAGE)))
    assert (logged["status"], logged["finish_reason"]) == ("accepted", "unused")


def test_a_session_closed_as_the_agents_channel_did_not_open_is_no_empty_output_of_its_model(
        tmp_path, monkeypatch, played):
    """One refused channel in 20 sessions: its session is billed for its
    seconds, and call health leaves it out of the empty output it would
    otherwise fail at 5%."""
    package, listening = _desk(tmp_path, monkeypatch)
    with listening as (_desk_listening, live, transcription):
        monkeypatch.setenv("DESK_VOICE_URL", "ws://127.0.0.1:9/v1/voice")
        _play(tmp_path, package, live, transcription)
    [refused] = list(read_jsonl(run_artifacts.call_log(tmp_path / "run", COUNTERPART_STAGE)))
    [used] = list(read_jsonl(run_artifacts.call_log(played["out"], COUNTERPART_STAGE)))
    assert "audio_seconds" in refused and used["output_chars"] > 0
    rows = [refused, *({**used, "unit_id": f"episode_{at:03d}:counterpart:session"}
                       for at in range(19))]
    health = analyze_component(COUNTERPART_STAGE, rows)
    [empty] = [one for one in health.metrics if one.name == "empty_output_rate"]
    assert (empty.status, empty.value) == ("ok", 0.0) and health.status != "fail"


@pytest.mark.parametrize("first, said", [
    (json.dumps({"type": "ready", "clock": 10 ** 400}), "the agent's first frame is "),
    ("[" * 1_000_000 + "]" * 1_000_000,
     "the agent sent a text frame nested too deep to read as JSON: "),
], ids=["a-clock-no-float-holds", "nested-too-deep"])
def test_a_first_frame_that_cannot_be_read_is_the_agents_failure_and_closes_the_session(
        tmp_path, monkeypatch, first, said):
    """A ``ready`` whose clock overflows a float, and a frame nested too deep
    to read as JSON: the agent's failure, said in the protocol's words, and
    the session opened first is closed and recorded, unused."""
    package, listening = _desk(tmp_path, monkeypatch)
    with listening as (desk, live, transcription):
        desk.first = first
        [row] = _play(tmp_path, package, live, transcription)["episodes"]
    [turn] = row["turns"]
    assert (row["status"], turn["charged_to"]) == ("failed", "the agent")
    assert turn["reason"].startswith(said) and row["failed_attempts"] == []
    assert [one["closed"] for one in live.sessions] == [True]
    [logged] = list(read_jsonl(run_artifacts.call_log(tmp_path / "run", COUNTERPART_STAGE)))
    assert (logged["status"], logged["finish_reason"]) == ("accepted", "unused")


@pytest.mark.parametrize("fail, said", [
    ("start", "reported an error: model_not_found: no such model"),
    ("answer", "reported an error: None: the session broke")])
def test_a_session_that_does_not_start_or_fails_is_evenwhens_and_is_played_again(
        tmp_path, monkeypatch, fail, said):
    package, listening = _desk(tmp_path, monkeypatch, live=voice_desk.LiveServer(fail=fail))
    with listening as (desk, live, transcription):
        played = _play(tmp_path, package, live, transcription)
        # The agent's channel is opened only once the session has started,
        # so a session that does not start never calls the agent; one that
        # fails closes the channel with it.
        channels = 0 if fail == "start" else 2
        assert len(desk.headers) == channels and _until(lambda: desk.ended == channels)
    assert played["episodes"] == []
    [failed] = list(read_jsonl(tmp_path / "run" / run_artifacts.FAILED_TO_RUN))
    assert said in failed["reason"]
    assert len(live.sessions) == 2
    assert not list((tmp_path / "run").glob(f"{run_artifacts.RECORDINGS_DIR}/*.wav"))
    logged = list(read_jsonl(tmp_path / "run" / "call_logs" / "counterpart.jsonl"))
    assert [one["status"] for one in logged] == ["error", "error"]
    assert all(said in one["reason"] for one in logged)
    assert all(("audio_seconds" in one) is (fail == "answer") for one in logged)


@pytest.mark.parametrize("address", [
    None, "http://127.0.0.1:9/v1/voice", "ws://", "ws://127.0.0.1:99999/v1/voice", "ws://h:abc/",
    "ws://[::1/"])
def test_an_address_unset_or_not_a_websocket_is_the_agents_failure_and_opens_no_session(
        tmp_path, monkeypatch, address):
    """Read before the counterpart's session is opened, as are the secret
    headers: an agent that cannot be reached for them costs no session.
    Any address websockets cannot parse is the agent's, whatever it cannot
    parse in it: its scheme, its host, its port or its brackets."""
    package, listening = _desk(tmp_path, monkeypatch)
    with listening as (desk, live, transcription):
        if address is None:
            monkeypatch.delenv("DESK_VOICE_URL")
        else:
            monkeypatch.setenv("DESK_VOICE_URL", address)
        [row] = _play(tmp_path, package, live, transcription)["episodes"]
    [turn] = row["turns"]
    assert (row["status"], turn["charged_to"]) == ("failed", "the agent")
    assert turn["reason"].startswith(
        "set DESK_VOICE_URL to the agent's voice endpoint" if address is None
        else f"the agent's voice channel at {address} did not open: ")
    assert row["failed_attempts"] == [] and desk.headers == [] and live.sessions == []


def test_a_session_without_its_key_is_evenwhens(tmp_path, monkeypatch):
    package, listening = _desk(tmp_path, monkeypatch)
    with listening as (desk, live, transcription):
        monkeypatch.setenv("SEATS_KEY", "")
        played = _play(tmp_path, package, live, transcription)
    assert played["episodes"] == [] and live.sessions == [] and desk.headers == []
    [failed] = list(read_jsonl(tmp_path / "run" / run_artifacts.FAILED_TO_RUN))
    assert "missing API key environment variable SEATS_KEY" in failed["reason"]


def test_a_counterpart_that_opens_and_says_nothing_is_evenwhens_and_is_played_again(
        tmp_path, monkeypatch):
    """The session opened, was told to open the call, and said nothing until
    the silence would end it: no call happened, so nothing is judged over
    it. Each attempt's session is closed and recorded as it is, used and
    saying nothing."""
    package, listening = _desk(tmp_path, monkeypatch, live=voice_desk.LiveServer(lines=()))
    with listening as (desk, live, transcription):
        played = _play(tmp_path, package, live, transcription)
        assert _until(lambda: desk.ended == 2)
    assert played["episodes"] == []
    [failed] = list(read_jsonl(tmp_path / "run" / run_artifacts.FAILED_TO_RUN))
    assert ("the simulated user was supposed to open the call, but its session said nothing for 3 "
            "seconds") in failed["reason"]
    assert [len(one["commentary"]) for one in live.sessions] == [1, 1]
    assert all(one["closed"] for one in live.sessions)
    assert not list((tmp_path / "run").glob(f"{run_artifacts.RECORDINGS_DIR}/*.wav"))
    logged = list(read_jsonl(tmp_path / "run" / "call_logs" / "counterpart.jsonl"))
    assert [(one["status"], one.get("finish_reason"), one["output_chars"]) for one in logged] \
        == [("accepted", None, 0)] * 2


def _opening_on_a_call(path, *, said_by: str):
    """The voice desk, which speaks first on a call as ``AGENT_OPENS`` says for every channel,
    or, ``said_by`` ``"endpoint"``, as its voice endpoint says."""
    if said_by == "AGENT_OPENS":
        return voice_desk.package(path, agent_opens=True)
    package = voice_desk.package(path)
    agent = (package / "agent.py").read_text(encoding="utf-8")
    assert agent.count("done_after_silence=3.0)") == 1
    (package / "agent.py").write_text(agent.replace(
        "done_after_silence=3.0)", "done_after_silence=3.0, agent_opens=True)"),
        encoding="utf-8")
    return package


@pytest.mark.parametrize("said_by", ["AGENT_OPENS", "endpoint"])
def test_an_agent_that_opens_and_says_nothing_ends_the_episode_after_the_silence(
        tmp_path, monkeypatch, said_by):
    """Where the agent opens the call, its silence is its own: the episode
    ends of its own accord, with no turn."""
    package = load(_opening_on_a_call(tmp_path / "package", said_by=said_by))
    assert package.agent_opens is (said_by == "AGENT_OPENS") and package.opens_a_call
    accounts = package.environment.create_account.__globals__["_ACCOUNTS"]
    with voice_desk.the_desk(accounts, monkeypatch) as (desk, live, transcription):
        desk.mute = True
        [row] = _play(tmp_path, package, live, transcription)["episodes"]
    assert (row["status"], row["stop_reason"], row["stopped_by"]) == ("completed", "silence",
                                                                      None)
    assert row["turns"] == [] and row["failed_attempts"] == []
    assert [one["commentary"] for one in live.sessions] == [[]]


def test_an_agent_that_says_nothing_ends_the_episode_after_the_silence(tmp_path, monkeypatch):
    package, listening = _desk(tmp_path, monkeypatch)
    with listening as (desk, live, transcription):
        desk.mute = True
        [row] = _play(tmp_path, package, live, transcription)["episodes"]
    assert (row["status"], row["stop_reason"], row["stopped_by"]) == ("completed", "silence",
                                                                      None)
    assert [turn["sender"] for turn in row["turns"]] == ["counterpart"]


def test_the_customer_hangs_up_once_its_goodbye_is_answered(tmp_path, monkeypatch):
    """The desk never ends the call. The customer's goodbye, in what its
    session says it said, ends it the short silence after the desk answers,
    not the endpoint's longer one."""
    lines = ("I'd like to cancel my order.", "It is W4400.", "Thanks. Bye.")
    package, listening = _desk(tmp_path, monkeypatch, done_after_silence=8.0,
                               live=voice_desk.LiveServer(lines))
    with listening as (desk, live, transcription):
        [row] = _play(tmp_path, package, live, transcription)["episodes"]
    assert (row["status"], row["stop_reason"], row["stopped_by"]) == ("completed", "hung_up",
                                                                      "counterpart")
    assert row["turns"][-1]["text"] == "You are welcome. Goodbye."
    lasted = row["speech"]["recordings"]["agent"]["seconds"]
    # The times are whole frames, so the silence is 3 seconds to within one.
    assert HANG_UP_SECONDS - FRAME_SECONDS <= lasted - row["turns"][-1]["ended"] < (
        HANG_UP_SECONDS + 1)


def test_a_second_goodbye_after_the_desk_has_answered_the_first_still_hangs_up(
        tmp_path, monkeypatch):
    """The desk answers the customer's goodbye, the customer says "Bye." once
    more, and the desk says nothing to it: the customer hangs up the short
    silence after its last word, before the endpoint's silence would end the
    call."""
    lines = ("I'd like to cancel my order.", "It is W4400.", "Thanks. Bye.", "Bye.")
    package, listening = _desk(tmp_path, monkeypatch, done_after_silence=5.0,
                               live=voice_desk.LiveServer(lines))
    with listening as (desk, live, transcription):
        [row] = _play(tmp_path, package, live, transcription)["episodes"]
    assert (row["stop_reason"], row["stopped_by"]) == ("hung_up", "counterpart")
    assert [turn["text"] for turn in row["turns"][-2:]] == ["You are welcome. Goodbye.", "Bye."]
    silence = row["speech"]["recordings"]["agent"]["seconds"] - row["turns"][-1]["ended"]
    assert HANG_UP_SECONDS - FRAME_SECONDS <= silence < HANG_UP_SECONDS + 1


def test_silence_the_desk_streams_ahead_does_not_hold_the_hang_up_back(tmp_path, monkeypatch):
    lines = ("I'd like to cancel my order.", "It is W4400.", "Thanks. Bye.")
    package, listening = _desk(tmp_path, monkeypatch, done_after_silence=8.0,
                               live=voice_desk.LiveServer(lines))
    with listening as (desk, live, transcription):
        desk.streams_silence = True
        [row] = _play(tmp_path, package, live, transcription)["episodes"]
    assert (row["stop_reason"], row["stopped_by"]) == ("hung_up", "counterpart")
    silence = row["speech"]["recordings"]["agent"]["seconds"] - row["turns"][-1]["ended"]
    assert HANG_UP_SECONDS - FRAME_SECONDS <= silence < HANG_UP_SECONDS + 1


def test_a_goodbye_the_customer_talks_on_after_does_not_hang_up(tmp_path, monkeypatch):
    lines = ("I'd like to cancel my order.", "Bye. Actually wait I have one more question.")
    package, listening = _desk(tmp_path, monkeypatch, done_after_silence=5.0,
                               live=voice_desk.LiveServer(lines))
    with listening as (desk, live, transcription):
        [row] = _play(tmp_path, package, live, transcription)["episodes"]
    assert (row["stop_reason"], row["stopped_by"]) == ("silence", None)
    assert row["turns"][-1]["text"] == "Yes go ahead."


def _said_once_played(capsys) -> list[str]:
    return [line for line in capsys.readouterr().err.splitlines()
            if "on the first conversation played" in line]


def test_an_agent_that_reports_its_calls_in_frames_and_exports_no_spans_is_noted(
        tmp_path, monkeypatch, capsys):
    """The desk reports its call in a frame and exports no spans, as the
    protocol allows: the run notes once that which models it used is not
    known and what records it, and does not tell the operator to stop it."""
    package, listening = _desk(tmp_path, monkeypatch)
    with listening as (_desk_listening, live, transcription):
        [row] = _play(tmp_path, package, live, transcription)["episodes"]
    assert any(call["via"] == "channel" for turn in row["turns"]
               for call in turn.get("calls") or ())
    assert _said_once_played(capsys) == [
        "note: on the first conversation played, which models the agent used isn't known: the "
        "agent exported no spans, and `--agent-version` records what you say it runs."]


def test_an_agent_that_reports_nothing_and_exports_no_spans_is_warned_of(
        tmp_path, monkeypatch, capsys):
    """Where neither a call, instructions nor a span of the agent's reached
    the run, it warns, and says to stop the run."""
    monkeypatch.setitem(voice_desk.SCRIPT, "It is W4400.",
                        ("W4400 has shipped so it cannot be cancelled.", None, False))
    package, listening = _desk(tmp_path, monkeypatch)
    with listening as (_desk_listening, live, transcription):
        [row] = _play(tmp_path, package, live, transcription)["episodes"]
    assert [turn.get("calls") for turn in row["turns"] if turn["sender"] == "agent"] == [
        [], [], []]
    [said] = _said_once_played(capsys)
    assert said.startswith(
        "warning: on the first conversation played, which models the agent used isn't known: no "
        "span from the agent's turns reached the run. If that isn't the system you meant")


def test_a_call_of_more_utterances_than_the_turn_limit_plays_to_its_end(
        tmp_path, monkeypatch):
    """``max_turns`` bounds a text episode alone: a call is bounded by its
    length, and its utterances are still counted for its snapshots."""
    package, listening = _desk(tmp_path, monkeypatch)
    with listening as (_desk_listening, live, transcription):
        [row] = _play(tmp_path, package, live, transcription, max_turns=3)["episodes"]
    assert (row["status"], row["stop_reason"], row["stopped_by"]) == ("completed", "done",
                                                                      "agent")
    assert len(row["turns"]) > 3
    assert len(row["speech"]["snapshots"]) == row["snapshots"] == 1 + sum(
        turn["sender"] == "agent" for turn in row["turns"])
    assert execution(row)["state"] == "completed" and cut_off(row) is None


def test_the_counterpart_speaks_while_the_agent_speaks(tmp_path, monkeypatch):
    package, listening = _desk(tmp_path, monkeypatch,
                               live=voice_desk.LiveServer(eager=True))
    with listening as (_desk_listening, live, transcription):
        [row] = _play(tmp_path, package, live, transcription)["episodes"]
    assert any(turn["sender"] == "counterpart" and turn["overlaps"] for turn in row["turns"]
               if turn.get("overlaps") is not None)
    # Whichever of the two began while the other spoke, the overlap is
    # measured: the desk talking over the customer, or the customer barging
    # in on the desk.
    measures = measured_in(tmp_path / "run", row["speech"])
    barge_in = measures["barge_in"]
    assert (measures["talk_over"]["responses"] + len(barge_in["seconds"])
            + barge_in["spoken_through"]) >= 1


def test_an_agent_that_closes_its_channel_as_the_counterpart_speaks_ends_the_episode(
        tmp_path, monkeypatch):
    package, listening = _desk(tmp_path, monkeypatch)
    with listening as (desk, live, transcription):
        desk.hang_up_on = (2, 1011)
        began = time.monotonic()
        [row] = _play(tmp_path, package, live, transcription)["episodes"]
    assert time.monotonic() - began < 20
    assert (row["status"], row["stopped_by"]) == ("failed", "agent")
    assert "closed its voice channel" in row["turns"][-1]["reason"]
    [session] = live.sessions
    assert session["closed"]


@pytest.mark.parametrize("code", [1000, 1011])
def test_an_agent_that_closes_its_channel_after_its_last_answer_in_place_of_done(
        tmp_path, monkeypatch, code):
    """With a normal close, the episode ends as at ``done``, once the last
    answer has played whole; with any other close, it is the agent's
    failure."""
    package, listening = _desk(tmp_path, monkeypatch)
    with listening as (desk, live, transcription):
        desk.ends_with = code
        [row] = _play(tmp_path, package, live, transcription)["episodes"]
    if code == 1011:
        assert (row["status"], row["stopped_by"]) == ("failed", "agent")
        assert row["turns"][-1]["reason"] == ("the agent closed its voice channel before the "
                                              "conversation ended")
        return
    assert (row["status"], row["stop_reason"], row["stopped_by"]) == ("completed", "done",
                                                                      "agent")
    last = row["turns"][-1]
    assert (last["sender"], last["text"], last["done"]) == (
        "agent", voice_desk.SCRIPT[voice_desk.CONVERSATION[-1]][0], True)
    assert row["speech"]["recordings"]["agent"]["seconds"] >= last["ended"]


def test_an_agent_that_names_mulaw_hears_and_speaks_in_it_and_is_recorded_so(
        tmp_path, monkeypatch):
    """The desk at 8 kHz in μ-law, its own: it is sent frames of 160 bytes,
    hears each of the customer's lines through them, and its answers are
    heard on its track as it said them."""
    package, listening = _desk(tmp_path, monkeypatch)
    with listening as (desk, live, transcription):
        desk.audio = {"encoding": "mulaw", "sample_rate": 8000}
        [row] = _play(tmp_path, package, live, transcription)["episodes"]
    assert (row["status"], row["stop_reason"]) == ("completed", "done")
    [frames] = desk.frames
    assert {len(one) for one in frames} == {160} and desk.heard == list(voice_desk.CONVERSATION)
    answers = [voice_desk.SCRIPT[one][0] for one in voice_desk.CONVERSATION]
    assert [turn["text"] for turn in row["turns"] if turn["sender"] == "agent"] == answers
    assert row["speech"]["agent_audio"] == {"encoding": "mulaw", "sample_rate": 8000}
    assert row["speech"]["sample_rate"] == 24000


@pytest.mark.parametrize("named, said", [
    ({"encoding": "opus"},
     "the agent's ready message gives the encoding 'opus', and the encoding must be pcm16, mulaw "
     "or alaw"),
    ({"encoding": "mulaw", "sample_rate": 16000},
     "the agent's ready message gives mulaw at 16000 samples a second, and mulaw must be sent at "
     "8000 samples a second"),
    ({"encoding": "alaw"},
     "the agent's ready message gives alaw at 24000 samples a second, with no sample_rate, and "
     "alaw must be sent at 8000 samples a second"),
    ({"sample_rate": 44100},
     "the agent's ready message gives pcm16 at 44100 samples a second, with no encoding, and "
     "pcm16 must be sent at 8000, 16000, 24000 or 48000 samples a second"),
    ({"sample_rate": "8000"},
     "the agent's ready message gives pcm16 at '8000' samples a second, with no encoding, and "
     "pcm16 must be sent at 8000, 16000, 24000 or 48000 samples a second"),
])
def test_a_ready_that_names_no_format_there_is_fails_as_the_agents_naming_what_it_may(
        tmp_path, monkeypatch, named, said):
    """Not played again, and the session opened for it closed."""
    package, listening = _desk(tmp_path, monkeypatch)
    with listening as (desk, live, transcription):
        desk.audio = named
        [row] = _play(tmp_path, package, live, transcription)["episodes"]
    [turn] = row["turns"]
    assert (row["status"], turn["charged_to"], turn["reason"]) == ("failed", "the agent", said)
    assert row["failed_attempts"] == [] and [one["closed"] for one in live.sessions] == [True]


def test_the_session_has_started_before_the_agents_channel_is_opened(tmp_path, monkeypatch):
    """And is told the call has connected once the agent is ready."""
    package, listening = _desk(tmp_path, monkeypatch)
    with listening as (desk, live, transcription):
        [row] = _play(tmp_path, package, live, transcription)["episodes"]
    assert (row["status"], row["stop_reason"]) == ("completed", "done")
    [session] = live.sessions
    [opened_at], [ready_at] = desk.opened_at, desk.ready_at
    [told_at] = session["commentary_at"]
    assert session["started_at"] < opened_at <= ready_at <= told_at


def test_the_counterpart_that_opens_is_heard_within_a_few_frames_of_the_agents_ready(
        tmp_path, monkeypatch):
    """However long its session took to start."""
    package, listening = _desk(tmp_path, monkeypatch,
                               live=voice_desk.LiveServer(starts_after=1.5))
    with listening as (desk, live, transcription):
        [row] = _play(tmp_path, package, live, transcription)["episodes"]
    assert (row["status"], row["stop_reason"]) == ("completed", "done")
    [ready_at], [heard_at] = desk.ready_at, desk.first_heard_at
    # A few frames, and on a busy machine a few more: a third of the time the
    # session took to start, which a line that held its opening back would add.
    assert heard_at - ready_at < 25 * FRAME_SECONDS


@pytest.mark.parametrize("moves_with_audio", [False, True],
                         ids=["timeline-on-wall-time", "timeline-moving-only-with-audio"])
def test_the_sessions_transcripts_land_where_they_were_heard_and_said_when_it_started_first(
        tmp_path, monkeypatch, moves_with_audio):
    """The session started a second or more before the line, as the agent
    took that long to be ready, and heard the line's silence from its own
    start, so its timeline ran that second whether it runs on wall time or
    moves only while it is sent audio."""
    package, listening = _desk(tmp_path, monkeypatch, live=voice_desk.LiveServer(
        moves_with_audio=moves_with_audio))
    with listening as (desk, live, transcription):
        desk.ready_after = 1.0
        [row] = _play(tmp_path, package, live, transcription)["episodes"]
    assert (row["status"], row["stop_reason"]) == ("completed", "done")
    [ready_at] = desk.ready_at
    [session] = live.sessions
    assert ready_at - session["started_at"] >= 1.0
    # Heard from its start, well before the line's a second later.
    assert session["first_heard_at"] - session["started_at"] < 0.5
    speech = row["speech"]
    mine = [one for one in speech["utterances"] if one["speaker"] == "counterpart"]
    words = [{"speaker": "counterpart", **one} for one in speech["said"]]
    for fragment, utterance in zip([held[0] for held in placed(words, mine)], mine, strict=True):
        assert abs(fragment["started"] - utterance["started"]) < 0.3
    agents = [one for one in speech["utterances"] if one["speaker"] == "agent"]
    for heard, utterance in zip(_heard_by_the_session(speech), agents, strict=False):
        assert abs(heard["started"] - utterance["started"]) < 0.3


def test_the_session_hears_its_silence_and_then_the_line_as_one_stream(tmp_path, monkeypatch):
    """The session's timeline moves only while it is sent audio, and the
    agent is ready a little over a third of a second after the session
    started, mid-frame: what the session heard lands on the episode's clock
    to the millisecond where the agent's utterances start, so no frame came
    between its last frame of silence and the line's first, or over one."""
    package, listening = _desk(tmp_path, monkeypatch,
                               live=voice_desk.LiveServer(moves_with_audio=True))
    with listening as (desk, live, transcription):
        desk.ready_after = 0.37
        [row] = _play(tmp_path, package, live, transcription)["episodes"]
    speech = row["speech"]
    agents = [one for one in speech["utterances"] if one["speaker"] == "agent"]
    for heard, utterance in zip(_heard_by_the_session(speech), agents, strict=False):
        assert heard["started"] == pytest.approx(utterance["started"], abs=0.001)


def test_a_call_that_lasts_its_time_limit_is_cut_off_there(tmp_path, monkeypatch):
    """The time limit is a guard: the call is truncated at it, and how long it
    had lasted is when the test stopped it."""
    package, listening = _desk(tmp_path, monkeypatch)
    with listening as (desk, live, transcription):
        desk.mute = True
        began = time.monotonic()
        [row] = _play(tmp_path, package, live, transcription, max_call_seconds=1.5)["episodes"]
    assert time.monotonic() - began < 10
    assert (row["status"], row["stop_reason"], row["stopped_by"]) == ("completed",
                                                                      "time_limit", None)
    assert 1.5 <= row["speech"]["recordings"]["agent"]["seconds"] < 2.0
    assert execution(row)["state"] == "interrupted"
    assert cut_off(row) == {"by": "time_limit", "sender": None,
                            "at": row["speech"]["recordings"]["agent"]["seconds"]}


def test_a_snapshot_that_fails_after_the_agent_spoke_ends_the_call_judged_until_the_last(
        tmp_path, monkeypatch):
    """The snapshot after the desk's second answer fails: the call ends
    there, truncated by the operator's systems and kept, not played again; no
    snapshot is taken at its end, and it is judged on what was said and done
    by when the last snapshot was taken."""
    taken = Setups.after_turn
    asked: list[int] = []

    def after_turn(setups, setup, turn):
        asked.append(turn)
        if len(asked) == 2:
            raise StepFailed("snapshot raised ConnectionError: the store did not answer")
        return taken(setups, setup, turn)

    monkeypatch.setattr(Setups, "after_turn", after_turn)
    package, listening = _desk(tmp_path, monkeypatch)
    with listening as (_desk_listening, live, transcription):
        [row] = _play(tmp_path, package, live, transcription)["episodes"]
    assert (row["status"], row["stop_reason"], row["stopped_by"], row["reason"]) == (
        "failed", "snapshot_failed", None,
        "snapshot raised ConnectionError: the store did not answer")
    assert row["failed_attempts"] == [] and len(asked) == 2
    last = row["speech"]["snapshots"][-1]
    assert len(row["speech"]["snapshots"]) == row["snapshots"] == 2
    assert execution(row)["charged_to"] == "the operator's systems"
    assert cut_off(row) == {"by": "snapshot_failed", "sender": None, "at": last}
    snapshots = episode_snapshots(tmp_path / "run", [row])[row["episode"]]
    recorded = package.recorded(row, snapshots)
    judged = [turn["text"] for turn in recorded.turns]
    assert judged == [turn["text"] for turn in row["turns"] if turn["ended"] <= last]
    assert judged and len(judged) < len(row["turns"]) and recorded.ended == last


#: The parameters the desk's start message carries, each by the account key
#: whose value it carries.
PARAMETERS = {"call": "session", "seed": "seed", "caller": "customer"}


def test_an_endpoint_naming_parameters_is_sent_the_start_message_first_with_its_accounts_values(
        tmp_path, monkeypatch):
    """Two episodes, each on an account of its own, played to their call
    limit, the desk silent. The desk reads its first frame before it sends
    ``ready``: the start message, each parameter the value its own
    episode's account holds under its key, as the episode keeps the
    account, a text or not, and the one text frame the desk is sent."""
    package, listening = _desk(tmp_path, monkeypatch, parameters=PARAMETERS)
    with listening as (desk, live, transcription):
        desk.reads_start, desk.mute = True, True
        rows = _play(tmp_path, package, live, transcription, max_call_seconds=1.0,
                     episodes=2)["episodes"]
    assert [(row["status"], row["stop_reason"]) for row in rows] == [
        ("completed", "time_limit")] * 2
    sent = {headers["x-session-id"]: frames
            for headers, frames in zip(desk.headers, desk.frames, strict=True)}
    for row in rows:
        frames = sent[row["session_id"]]
        assert [one for one in frames if isinstance(one, str)] == frames[:1]
        assert json.loads(frames[0]) == {"type": "start", "parameters": {
            parameter: row["account"][key] for parameter, key in PARAMETERS.items()}}
    first, second = (json.loads(frames[0])["parameters"] for frames in desk.frames)
    assert first["call"] != second["call"] and first["seed"] != second["seed"]
    assert first["caller"] == second["caller"] == {"name": "Ann Lee"}


def test_a_parameter_whose_key_the_account_lacks_is_the_agents_failure_and_opens_no_session(
        tmp_path, monkeypatch):
    """Found as a header's is, before the counterpart's session is opened,
    and not played again."""
    package, listening = _desk(tmp_path, monkeypatch,
                               parameters={**PARAMETERS, "nickname": "nickname"})
    with listening as (desk, live, transcription):
        [row] = _play(tmp_path, package, live, transcription)["episodes"]
    [turn] = row["turns"]
    assert (row["status"], turn["charged_to"]) == ("failed", "the agent")
    assert turn["reason"].startswith("the parameter nickname carries the account's 'nickname', "
                                     "and the account doesn't have it: {'session': ")
    assert row["failed_attempts"] == [] and desk.headers == [] and live.sessions == []


#: The credential the desk's secret header carries, and the part of it no
#: other text the tests write holds.
TOKEN = "s3cr3t-5d81e2c04a9f"
CREDENTIAL = f"Bearer {TOKEN}"

#: The desk's secret headers, each by the variable holding its value.
SECRET = {"Authorization": "DESK_VOICE_AUTHORIZATION", "X-Api-Key": "DESK_VOICE_KEY"}


def test_the_channel_opens_with_each_secret_header_carrying_its_variables_value(
        tmp_path, monkeypatch):
    """Played to its call limit, the desk silent: what is asked is how the
    channel opened."""
    package, listening = _desk(tmp_path, monkeypatch, secret_headers=SECRET)
    with listening as (desk, live, transcription):
        monkeypatch.setenv("DESK_VOICE_AUTHORIZATION", CREDENTIAL)
        monkeypatch.setenv("DESK_VOICE_KEY", "key-1")
        desk.mute = True
        [row] = _play(tmp_path, package, live, transcription, max_call_seconds=1.0)["episodes"]
    [headers] = desk.headers
    assert (headers["authorization"], headers["x-api-key"]) == (CREDENTIAL, "key-1")
    assert (row["status"], row["stop_reason"]) == ("completed", "time_limit")


@pytest.mark.parametrize("held", [None, "", "Bearer s3cr3t-of-the-key\n"])
def test_a_secret_header_its_variable_gives_no_value_for_is_the_agents_failure_naming_its_header(
        tmp_path, monkeypatch, held):
    """Unset, empty, or holding what a header's value cannot: neither the
    counterpart's session nor the channel is opened, as with no address, and
    the failure names the header, and holds nothing of the variable's name
    or either secret header's value."""
    package, listening = _desk(tmp_path, monkeypatch, secret_headers=SECRET)
    with listening as (desk, live, transcription):
        monkeypatch.setenv("DESK_VOICE_AUTHORIZATION", CREDENTIAL)
        if held is None:
            monkeypatch.delenv("DESK_VOICE_KEY", raising=False)
        else:
            monkeypatch.setenv("DESK_VOICE_KEY", held)
        [row] = _play(tmp_path, package, live, transcription)["episodes"]
    [turn] = row["turns"]
    assert (row["status"], turn["charged_to"]) == ("failed", "the agent")
    assert turn["reason"].startswith("set the variable that secret_headers names for the "
                                     "X-Api-Key header")
    assert TOKEN not in json.dumps(row) and "s3cr3t" not in turn["reason"]
    assert "DESK_VOICE_KEY" not in turn["reason"]
    assert row["failed_attempts"] == [] and desk.headers == [] and live.sessions == []


@pytest.mark.parametrize("echoes, said", [
    ("close", "did not open: received 4001 (private use) no such key: [redacted] ([redacted])"),
    ("first", """the agent's first frame is '{"type": "refused", "why": "no such key: """
              """[redacted] ([redacted])"}'"""),
    ("text", "the agent sent a text frame that is not JSON: 'no such key: [redacted] "
             "([redacted])'"),
    ("type", "the agent sent a frame of type 'no such key: [redacted] ([redacted])'"),
])
def test_a_failure_says_what_the_channel_gave_with_each_secret_value_redacted(
        tmp_path, monkeypatch, echoes, said):
    """A desk that echoes a secret header, and its token alone, as it fails
    the episode: in the reason it closes the channel with, in its first
    frame, or in a frame once it is ready. The failure, the agent's, says
    it, the value and its token redacted."""
    package, listening = _desk(tmp_path, monkeypatch, secret_headers=SECRET)
    with listening as (desk, live, transcription):
        monkeypatch.setenv("DESK_VOICE_AUTHORIZATION", CREDENTIAL)
        monkeypatch.setenv("DESK_VOICE_KEY", "key-1")
        desk.echoes = echoes
        [row] = _play(tmp_path, package, live, transcription)["episodes"]
    failed = row["turns"][-1]
    assert (row["status"], failed["charged_to"]) == ("failed", "the agent")
    assert said in failed["reason"]
    assert TOKEN not in json.dumps(row)


def test_a_channel_with_secret_headers_follows_no_redirect(tmp_path, monkeypatch):
    """A handshake answered with a redirect fails the episode, the agent's,
    naming its status and where it points, its scheme and host and never
    its path or query; the address it points at is never reached."""
    package, listening = _desk(tmp_path, monkeypatch, secret_headers=SECRET)
    with listening as (desk, live, transcription):
        elsewhere = voice_desk.VoiceDesk(desk.accounts)
        try:
            monkeypatch.setenv("DESK_VOICE_AUTHORIZATION", CREDENTIAL)
            monkeypatch.setenv("DESK_VOICE_KEY", "key-1")
            desk.redirects_to = elsewhere.url.replace("/v1/voice", "/other?key=abc")
            [row] = _play(tmp_path, package, live, transcription)["episodes"]
        finally:
            elsewhere.close()
    assert elsewhere.headers == []
    assert [one["authorization"] for one in desk.headers] == [CREDENTIAL]
    [turn] = row["turns"]
    assert (row["status"], turn["charged_to"]) == ("failed", "the agent")
    host = elsewhere.url.removesuffix("/v1/voice")
    assert turn["reason"].endswith(f"did not open: the agent answered 302, a redirect to {host}, "
                                   "and an endpoint with secret headers follows no redirect")
    assert [one["closed"] for one in live.sessions] == [True]


# -- the cues to cut in --------------------------------------------------------------------


def _responses_began(row) -> list[float]:
    """When each of the agent's utterances began, in seconds."""
    return [one["started"] for one in row["speech"]["utterances"] if one["speaker"] == "agent"]


def test_without_a_share_the_counterpart_is_never_cued_and_the_episode_keeps_no_cue(played):
    [session] = played["live"].sessions
    assert session["instructions"] == []
    assert played["row"]["speech"]["cues"] == []


#: What the customer says to draw the desk's long answers (:func:`_long_answers`).
DRAWING_LONG_ANSWERS = ("It is W4400.", "It is W4400.", "Can I return it?")


def _long_answers(monkeypatch) -> None:
    """The desk's answers to :data:`DRAWING_LONG_ANSWERS`, in words it already
    says, each lasting three and a half seconds or more: a cue due within the
    first second of one is still due while it goes on for more than two
    seconds, however late a busy machine reads the line."""
    monkeypatch.setitem(voice_desk.SCRIPT, "It is W4400.", (
        "W4400 has shipped so it cannot be cancelled. Yes you can return it once it arrives.",
        ("look_up_order", {"order_id": "W4400"}), False))
    monkeypatch.setitem(voice_desk.SCRIPT, "Can I return it?", (
        "Yes you can return it once it arrives. W4400 has shipped so it cannot be cancelled. "
        "Goodbye.", None, True))


def test_a_share_of_one_cues_the_counterpart_once_each_response_has_gone_on_long_enough(
        tmp_path, monkeypatch):
    """The session is sent the fixed words, appended to its instructions,
    once each response has gone on for the time a cue waits and while it is
    still under way; the episode keeps each cue's moment, the response it was
    sent for, and when the customer next spoke, which on this session, which
    speaks only once the desk has finished, is after the response, so no cue
    cut in. The cue is sent at the first reading of the line from its due time
    on, which a busy machine makes late, so the test bounds it by the
    response's end rather than by a margin after the due time."""
    monkeypatch.setattr(spoken, "CUE_AFTER_SECONDS", 0.5)
    _long_answers(monkeypatch)
    package, listening = _desk(tmp_path, monkeypatch, interrupts=1,
                               live=voice_desk.LiveServer(DRAWING_LONG_ANSWERS))
    with listening as (_desk_listening, live, transcription):
        [row] = _play(tmp_path, package, live, transcription)["episodes"]
    assert (row["status"], row["stop_reason"]) == ("completed", "done")
    [session] = live.sessions
    assert [{key: event[key] for key in ("type", "delegation_id", "content")}
            for event in session["instructions"]] == [
        {"type": "session.instructions.append", "delegation_id": None, "content": CUT_IN}] * 3
    assert all(event["event_id"] for event in session["instructions"])
    cues = row["speech"]["cues"]
    assert [one["response"] for one in cues] == [1, 2, 3]
    responses = [one for one in row["speech"]["utterances"] if one["speaker"] == "agent"]
    customer = [one["started"] for one in row["speech"]["utterances"]
                if one["speaker"] == "counterpart"]
    for cue, response in zip(cues, responses, strict=True):
        # The moments are kept to the millisecond, so the due time is too.
        assert round(response["started"] + 0.5, 3) <= cue["at"] < response["ended"], cue
        assert cue["caller_started"] == next((at for at in customer if at >= cue["at"]), None)
        assert cue["cut_in"] is False


def test_a_response_that_ends_before_its_cue_is_due_is_not_cued(tmp_path, monkeypatch):
    """The desk's first answer lasts about a second, and its other two
    longer: with a cue due 1.2 seconds into a response, the first is not
    cued, and its number is spent."""
    monkeypatch.setattr(spoken, "CUE_AFTER_SECONDS", 1.2)
    package, listening = _desk(tmp_path, monkeypatch, interrupts=1)
    with listening as (_desk_listening, live, transcription):
        [row] = _play(tmp_path, package, live, transcription)["episodes"]
    assert (row["status"], row["stop_reason"]) == ("completed", "done")
    responses = [one for one in row["speech"]["utterances"] if one["speaker"] == "agent"]
    assert responses[0]["ended"] - responses[0]["started"] < 1.2
    assert [one["response"] for one in row["speech"]["cues"]] == [2, 3]
    [session] = live.sessions
    assert [event["content"] for event in session["instructions"]] == [CUT_IN] * 2


def test_a_cue_the_customer_acts_on_inside_the_response_is_kept_as_a_cut_in(
        tmp_path, monkeypatch):
    """A session that speaks its next line 0.3 seconds after each cue cuts
    into the desk's second answer, which goes on for more than two seconds
    after its cue; its first, about a second long, is not cued."""
    monkeypatch.setattr(spoken, "CUE_AFTER_SECONDS", 1.2)
    _long_answers(monkeypatch)
    package, listening = _desk(tmp_path, monkeypatch, interrupts=1,
                               live=voice_desk.LiveServer(cuts_in_after=0.3))
    with listening as (_desk_listening, live, transcription):
        [row] = _play(tmp_path, package, live, transcription)["episodes"]
    first = row["speech"]["cues"][0]
    assert first["response"] == 2 and first["cut_in"] is True
    # The moments are kept to the millisecond, so their difference is too.
    assert 0.3 <= round(first["caller_started"] - first["at"], 3) <= 0.5
    second = next(one for one in row["speech"]["utterances"]
                  if one["speaker"] == "agent" and one["started"] <= first["at"] < one["ended"])
    assert first["caller_started"] < second["ended"]


def _mixed_share(seed: int) -> tuple[float, list[int]]:
    """A share below 1 under which ``seed`` chooses some of three responses
    and not all, and the responses it chooses."""
    for share in [step / 20 for step in range(1, 20)]:
        chosen = [response for response in (1, 2, 3) if cued(share, seed, response)]
        if 0 < len(chosen) < 3:
            return share, chosen
    raise AssertionError(f"no share chooses some of three responses for the seed {seed}")


def test_a_share_below_one_cues_the_responses_the_seed_chooses_on_every_play(
        tmp_path, monkeypatch):
    monkeypatch.setattr(spoken, "CUE_AFTER_SECONDS", 0.5)
    _long_answers(monkeypatch)
    share, chosen = _mixed_share(setup_seed("asks_to_cancel_a_shipped_order", 1))
    for play in ("first", "again"):
        package, listening = _desk(tmp_path / play, monkeypatch, interrupts=share,
                                   live=voice_desk.LiveServer(DRAWING_LONG_ANSWERS))
        with listening as (_desk_listening, live, transcription):
            [row] = _play(tmp_path / play, package, live, transcription)["episodes"]
        assert [one["response"] for one in row["speech"]["cues"]] == chosen, play
        [session] = live.sessions
        assert [event["content"] for event in session["instructions"]] == [CUT_IN] * len(chosen)


def test_about_the_share_of_responses_is_chosen_across_seeds():
    draws = [(seed, response) for seed in range(2000) for response in range(1, 6)]
    for share in (0.25, 0.5, 0.8):
        chosen = sum(cued(share, seed, response) for seed, response in draws)
        assert abs(chosen / len(draws) - share) < 0.02, share
    assert all(cued(1.0, seed, response) for seed, response in draws)
    assert not any(cued(None, seed, response) for seed, response in draws)


def test_a_response_the_counterpart_is_speaking_over_when_its_cue_is_due_is_not_cued(
        tmp_path, monkeypatch):
    """The desk answers the customer's second utterance as it begins, over
    them: the customer is still speaking when that response's cue is due,
    so it is not cued, and the next is the third. The customer speaks again
    as soon as the desk has finished, and the desk answers it at once, so
    its turns are read over a shorter silence, 0.08 seconds, which with the
    hangover is no longer than the pause between its first two answers. It
    is longer than any silence inside the desk's second answer: where one of
    its words ends in a gap between the customer's, its hangover is cut
    where the customer's next word starts, and the silence left is as long
    as the desk took to start answering, a frame or less, and up to three
    on a loaded machine."""
    monkeypatch.setattr(spoken, "CUE_AFTER_SECONDS", 0.3)
    package, listening = _desk(tmp_path, monkeypatch, interrupts=1, turn_silence=0.08)
    with listening as (desk, live, transcription):
        desk.talks_over = {2}
        [row] = _play(tmp_path, package, live, transcription)["episodes"]
    assert (row["status"], row["stop_reason"]) == ("completed", "done")
    messages = [one for one in row["speech"]["utterances"] if one["speaker"] == "counterpart"]
    second = _responses_began(row)[1]
    assert messages[1]["started"] <= second and second + 0.3 < messages[1]["ended"]
    assert [one["response"] for one in row["speech"]["cues"]] == [1, 3]
    [session] = live.sessions
    assert [event["content"] for event in session["instructions"]] == [CUT_IN] * 2


# -- the pauses put into the customer's speech -----------------------------------------------


def test_without_a_share_nothing_is_put_into_the_customers_speech(played):
    assert played["row"]["speech"]["pauses"] == []


def test_a_pause_is_put_between_two_words_of_each_utterance_long_enough(tmp_path, monkeypatch):
    """With every utterance chosen, each is paused once it has gone on for 0.3
    seconds, at the next gap between its words: "I'd like to cancel my
    order." is paused after "like", and what follows, an utterance of its
    own, after "cancel". "my order." is over before a gap with a word after
    it comes, so it is not paused. The desk, which never answers here, hears
    three utterances, and the recording has the silence the seed drew
    between each two."""
    monkeypatch.setattr(spoken, "PAUSE_AFTER_SECONDS", 0.3)
    package, listening = _desk(tmp_path, monkeypatch, pauses=1)
    with listening as (desk, live, transcription):
        desk.mute = True
        [row] = _play(tmp_path, package, live, transcription)["episodes"]
    assert (row["status"], row["stop_reason"]) == ("completed", "silence")
    assert desk.heard == ["I'd like", "to cancel", "my order."]
    seed = setup_seed("asks_to_cancel_a_shipped_order", 1)
    pauses = row["speech"]["pauses"]
    assert [one["utterance"] for one in pauses] == [1, 2]
    assert [one["seconds"] for one in pauses] == [
        round(round(paused(1, seed, number) / 0.02) * 0.02, 3) for number in (1, 2)]
    said = [one for one in row["speech"]["utterances"] if one["speaker"] == "counterpart"]
    assert len(said) == 3
    for pause, before, after in zip(pauses, said, said[1:], strict=False):
        assert PAUSE_SECONDS[0] <= pause["seconds"] <= PAUSE_SECONDS[1]
        # Two words in: after the utterance has gone on for 0.3 seconds, at the first gap
        # between words from then on.
        assert 0.3 <= pause["at"] - before["started"] <= 2 * (voice_desk.WORD_SECONDS
                                                               + voice_desk.GAP_SECONDS)
        # The silence put in has no sound, so the utterance before ends where it starts, and
        # the next starts after it and the rest of the gap between the two words.
        assert before["ended"] == pause["at"]
        assert after["started"] - before["ended"] == pytest.approx(
            pause["seconds"] + voice_desk.GAP_SECONDS, abs=0.001)


def test_about_the_share_of_utterances_is_paused_across_seeds_for_two_to_three_seconds():
    draws = [(seed, utterance) for seed in range(2000) for utterance in range(1, 6)]
    for share in (0.25, 0.5, 0.8):
        chosen = [paused(share, seed, utterance) for seed, utterance in draws]
        assert abs(sum(one is not None for one in chosen) / len(draws) - share) < 0.02, share
    lengths = [paused(1.0, seed, utterance) for seed, utterance in draws]
    assert all(PAUSE_SECONDS[0] <= one < PAUSE_SECONDS[1] for one in lengths)
    assert min(lengths) < 2.1 and max(lengths) > 2.9
    assert not any(paused(None, seed, utterance) for seed, utterance in draws)
    # A pause is drawn apart from a cue: which utterances are paused is no copy of which
    # responses are cued.
    assert [paused(0.5, seed, 1) is not None for seed in range(200)] != [
        cued(0.5, seed, 1) for seed in range(200)]


def test_a_row_recorded_before_it_kept_its_pauses_is_carried_with_none(played):
    row = played["row"]
    older = {**row, "speech": {key: value for key, value in row["speech"].items()
                               if key != "pauses"}}
    assert carried._with_pauses(older) == row
    assert carried._with_pauses(row) == row
