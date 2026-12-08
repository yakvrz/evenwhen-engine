"""The seats of a spoken episode. The transcriber reads each word with its
times: a reply without them is a seat that gave nothing to use, saying why,
a reply that gives no segments gives each word no confidence, so its page
names no word in doubt, and a word a reply gives twice is heard once. A
rate limit or a server's failure is asked again, an exhausted quota is
not. The
counterpart's sessions are opened at its base URL's live sessions, which an
address that is not http or https cannot give, and each is billed for the
seconds its ``session.closed`` reports, or, where it reports none, for how
long it was open."""
from __future__ import annotations

import io
import json
import os
import time
import urllib.error
import urllib.request

import pytest

from evenwhen.core.call_log import CallLog
from evenwhen.core.contracts import COUNTERPART_STAGE, TRANSCRIBER_STAGE
from evenwhen.core.data import read_jsonl
from evenwhen.core.refusal import RefusedValue
from evenwhen.episodes import seats
from evenwhen.episodes.model_prompt import SPOKEN_PROMPT_VERSION
from evenwhen.episodes.seats import LiveCounterpart, LiveSession, SeatFailed, Transcriber, _live_url
from evenwhen.evaluation.page_conversation import DOUBTED, PlayedConversation
from evenwhen.evaluation.page_requirement import requirement_page
from evenwhen.package.recorded import Recorded
from evenwhen.package.spoken import spoken_turns, timed
from order_desk import NAMES, RECORDS, TOOLS, records_of


def test_a_transcription_without_its_words_times_fails_naming_the_model_it_needs(
        tmp_path, monkeypatch):
    monkeypatch.setenv("SEATS_KEY", "key")
    monkeypatch.setattr(Transcriber, "_post",
                        lambda self, path, body, content_type: (b'{"text": "hello"}', 1.0))
    transcriber = Transcriber(keys=os.environ.get, model="no-timestamps", api_key_env="SEATS_KEY",
                              base_url="http://seats.test/v1")
    log_path = tmp_path / "transcriber.jsonl"
    with pytest.raises(SeatFailed, match="has no words with their times"):
        transcriber.transcribe(bytes(960), log=CallLog(log_path), unit="one")
    (row,) = read_jsonl(log_path)
    assert row["stage"] == TRANSCRIBER_STAGE and row["status"] == "error"


def test_a_transcription_without_segments_gives_no_confidence_and_its_page_no_doubt(
        tmp_path, monkeypatch):
    monkeypatch.setenv("SEATS_KEY", "key")
    reply = {"text": "Cancel W4400.", "words": [{"word": "Cancel", "start": 0.5, "end": 0.9},
                                                 {"word": "W4400.", "start": 1.0, "end": 2.0}],
             "usage": {"seconds": 2.0, "cost": 0.00011}}
    monkeypatch.setattr(Transcriber, "_post", lambda self, path, body, content_type: (
        json.dumps(reply).encode(), 1.0))
    transcriber = Transcriber(keys=os.environ.get, model="microsoft/mai-transcribe-2", api_key_env="SEATS_KEY",
                              base_url="http://seats.test/v1")
    log_path = tmp_path / "transcriber.jsonl"
    words = [{"speaker": "simulated_user", **word} for word in transcriber.transcribe(
        bytes(96_000), log=CallLog(log_path), unit="one")]
    assert [word["confidence"] for word in words] == [None, None]
    (row,) = read_jsonl(log_path)
    assert (row["status"], row["charge_usd"], row["audio_seconds"]) == ("accepted", 0.00011, 2.0)
    spoken = [{"speaker": "simulated_user", "started": 0.5, "ended": 2.0}]
    recorded = Recorded(spoken_turns(timed(spoken), words, []), [records_of({})] * 2, TOOLS,
                        RECORDS)
    speech = {"utterances": spoken, "words": words,
              "transcript": {"model": transcriber.model, "words": words, "retried": []}}
    recorded.speech = speech
    page = requirement_page("The desk answers.",
                            PlayedConversation(recorded.conversation(), speech=speech),
                            records_of({}), records_of({}), TOOLS, NAMES)
    assert "Cancel W4400." in page.user
    assert DOUBTED.split("{")[0] not in page.user


def test_a_word_the_transcriber_gives_twice_is_heard_once(tmp_path, monkeypatch):
    monkeypatch.setenv("SEATS_KEY", "key")
    given = [("anything", 99.4, 99.6), ("else,", 99.7, 100.0), ("just", 100.2, 100.359),
             ("Just", 100.24, 100.38), ("reach", 100.44, 100.599),
             ("reach", 100.44, 100.599), ("out.", 100.64, 100.879), ("out.", 100.64, 100.879),
             ("Out", 101.5, 101.8), ("so", 102.0, 102.0), ("so", 102.0, 102.0),
             ("so", 102.3, 102.5)]
    reply = {"text": "anything else, just Just reach reach out. out. Out so so so",
             "words": [{"word": word, "start": start, "end": end}
                       for word, start, end in given]}
    raw = json.dumps(reply).encode()
    monkeypatch.setattr(Transcriber, "_post", lambda self, path, body, content_type: (raw, 1.0))
    transcriber = Transcriber(keys=os.environ.get, model="microsoft/mai-transcribe-2", api_key_env="SEATS_KEY",
                              base_url="http://seats.test/v1")
    log_path = tmp_path / "transcriber.jsonl"
    heard = transcriber.transcribe(bytes(96_000), log=CallLog(log_path), unit="one")
    assert [(one["text"], one["started"], one["ended"]) for one in heard] == [
        ("anything", 99.4, 99.6), ("else,", 99.7, 100.0), ("just", 100.2, 100.359),
        ("reach", 100.44, 100.599), ("out.", 100.64, 100.879), ("Out", 101.5, 101.8),
        ("so", 102.0, 102.0), ("so", 102.3, 102.5)]
    # The call log keeps the reply as it came.
    (row,) = read_jsonl(log_path)
    assert row["output"] == raw.decode()


def test_the_counterparts_sessions_are_opened_at_its_base_urls_live_sessions():
    assert _live_url("https://api.openai.com/v1") == "wss://api.openai.com/v1/live/sessions"
    assert _live_url("http://127.0.0.1:8000/v1/") == "ws://127.0.0.1:8000/v1/live/sessions"
    with pytest.raises(RefusedValue, match="isn't an http or https URL"):
        LiveCounterpart(keys=os.environ.get, model="gpt-live-1", api_key_env="KEY", base_url="api.openai.com/v1")


class _Closing:
    """A live session's socket that answers ``session.close`` with ``closed``."""

    def __init__(self, closed: dict) -> None:
        self.closed, self.sent = closed, []

    def send(self, message: str) -> None:
        self.sent.append(json.loads(message))

    def recv(self, timeout: float) -> str:
        return json.dumps(self.closed)


def _closed_session(tmp_path, closed: dict, open_for: float) -> dict:
    """The call log's row of a session open ``open_for`` seconds and closed
    with ``closed``."""
    seat = LiveCounterpart(keys=os.environ.get, model="gpt-live-1", api_key_env="KEY", base_url="https://live.test/v1")
    log_path = tmp_path / "simulated_user.jsonl"
    session = LiveSession(seat, "instructions", CallLog(log_path), "one", SPOKEN_PROMPT_VERSION)
    session.socket, session.started, session.used = _Closing(closed), time.monotonic() - open_for, True
    assert session.close(1.0) == ([], None)
    assert session.socket.sent == [{"type": "session.close"}]
    (row,) = read_jsonl(log_path)
    assert row["stage"] == COUNTERPART_STAGE and row["status"] == "accepted"
    return row


def test_a_session_is_billed_for_the_seconds_its_close_reports(tmp_path):
    row = _closed_session(tmp_path, {"type": "session.closed", "reason": "close_requested",
                                     "usage": {"seconds": 12}}, open_for=15.0)
    assert row["audio_seconds"] == 12
    assert 15.0 <= row["latency_ms"] / 1000 < 16.0


def test_a_session_whose_close_reports_no_usage_is_billed_for_how_long_it_was_open(tmp_path):
    row = _closed_session(tmp_path, {"type": "session.closed", "reason": "close_requested"},
                          open_for=15.0)
    assert 15.0 <= row["audio_seconds"] < 16.0


_HEARD = {"text": "Cancel.", "words": [{"word": "Cancel.", "start": 0.5, "end": 0.9}]}


def _answering(monkeypatch, *answers):
    """The transcriber's endpoint answering each request with the next of
    ``answers``: an HTTP status and its body; the requests it was sent kept,
    and no backoff waited."""
    sent = []

    def urlopen(request, timeout):
        sent.append(request.full_url)
        status, body = answers[len(sent) - 1]
        if status != 200:
            raise urllib.error.HTTPError(request.full_url, status, "refused", {},
                                         io.BytesIO(body.encode()))
        return io.BytesIO(body.encode())

    monkeypatch.setenv("SEATS_KEY", "key")
    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(seats.time, "sleep", lambda seconds: None)
    return sent


def _transcribed(tmp_path):
    transcriber = Transcriber(keys=os.environ.get, model="microsoft/mai-transcribe-2", api_key_env="SEATS_KEY",
                              base_url="http://seats.test/v1")
    log_path = tmp_path / "transcriber.jsonl"
    try:
        return transcriber.transcribe(bytes(960), log=CallLog(log_path), unit="one"), \
            list(read_jsonl(log_path))
    except SeatFailed as failed:
        return failed, list(read_jsonl(log_path))


def test_a_transcription_rate_limited_is_asked_again(tmp_path, monkeypatch):
    sent = _answering(monkeypatch, (429, '{"error": {"message": "Provider returned 429"}}'),
                      (503, "unavailable"), (200, json.dumps(_HEARD)))
    words, (row,) = _transcribed(tmp_path)
    assert [one["text"] for one in words] == ["Cancel."]
    assert len(sent) == 3
    assert (row["status"], row["network_attempts"]) == ("accepted", 3)


def test_a_transcription_still_refused_after_its_attempts_fails_saying_so(tmp_path, monkeypatch):
    sent = _answering(monkeypatch, *[(429, "slow down")] * 3)
    failed, (row,) = _transcribed(tmp_path)
    assert isinstance(failed, SeatFailed) and "answered 429: slow down" in str(failed)
    assert len(sent) == 3
    assert (row["status"], row["network_attempts"]) == ("error", 3)


def test_a_transcription_refused_for_its_quota_or_its_request_is_not_asked_again(
        tmp_path, monkeypatch):
    for answer in ((429, '{"error": {"code": "insufficient_quota"}}'), (400, "bad request")):
        sent = _answering(monkeypatch, answer)
        failed, (row,) = _transcribed(tmp_path)
        assert isinstance(failed, SeatFailed) and len(sent) == 1
        assert row["network_attempts"] == 1
        (tmp_path / "transcriber.jsonl").unlink()
