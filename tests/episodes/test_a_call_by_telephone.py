"""An agent at a phone number or a SIP address: what a call to it is placed with, read without
reaching it; the engine in this process refuses to call it; a line that names whose failure it
closed on ends the call as that side's; and the spans a call's end carries, as the side that
conducted the call returns those a deployed agent reported to it, are placed on the call's turns
as the run's own receiver's are."""
from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

import voice_desk
from conftest import planned_row, write_planned
from evenwhen.authoring.voice import VoiceEndpoint
from evenwhen.cli.printed import PRINTED
from evenwhen.core.contracts import ATTRIBUTED_TO_EVENWHEN, ATTRIBUTED_TO_THE_AGENT
from evenwhen.core.data import read_jsonl
from evenwhen.core.refusal import Refusal
from evenwhen.episodes.agent_line import Closed
from evenwhen.episodes.call_interface import (
    AgentReached,
    CallAsked,
    CallEnded,
    CallLimits,
    by_telephone,
)
from evenwhen.episodes.receiver import Receiver
from evenwhen.episodes.runner import play_episodes
from evenwhen.episodes.settings import Players, PlayingLimits, Spans
from evenwhen.episodes.sources import AgentSource
from evenwhen.episodes.traces import Span, trace_id_of
from evenwhen.episodes.voice_channel import ChannelLine, channel_address
from evenwhen.package.loader import load
from evenwhen.runs import artifacts as run_artifacts

TRACEPARENT = "00-0af7651916cd43dd8448eb211c80319c-b7ad6b7169203331-01"
ACCOUNT = {"customer_id": "C-1", "region": "eu"}


def _endpoint(address: str, **declared) -> VoiceEndpoint:
    return VoiceEndpoint(url_env_var=None, session_id_header="X-Session-Id", url=address,
                         **declared)


@pytest.mark.parametrize(("address", "telephone"), [
    ("tel:+12025550123", True), ("sip:desk@pbx.example.com", True), ("SIPS:desk@example.com", True),
    ("wss://agent.example.com/voice", False), ("ws://127.0.0.1:8000/v1/voice", False)])
def test_a_phone_number_or_sip_address_is_told_from_a_websocket_address(address, telephone):
    assert by_telephone(address) is telephone


def test_a_call_to_a_phone_number_carries_no_header():
    assert channel_address(_endpoint("tel:+12025550123"), "s-1", ACCOUNT, TRACEPARENT) == (
        "tel:+12025550123", {}, None, ())


@pytest.mark.parametrize("declared", [
    {"account_headers": {"X-Customer-Id": "customer_id"}},
    {"secret_headers": {"X-Key": "DESK_KEY"}}])
def test_a_phone_number_is_refused_where_the_endpoint_needs_a_header_sent(declared, monkeypatch):
    monkeypatch.setenv("DESK_KEY", "k")
    refused = channel_address(_endpoint("tel:+12025550123", **declared), "s-1", ACCOUNT,
                              TRACEPARENT)
    assert isinstance(refused, str)
    assert "carries no headers" in refused and "SIP address" in refused


def test_a_sip_call_carries_every_header_in_its_invite_the_trace_context_among_them(monkeypatch):
    monkeypatch.setenv("DESK_KEY", "secret-value")
    endpoint = _endpoint("sip:desk@pbx.example.com", account_headers={"X-Customer-Id":
                                                                       "customer_id"},
                         secret_headers={"X-Key": "DESK_KEY"})
    assert channel_address(endpoint, "s-1", ACCOUNT, TRACEPARENT) == (
        "sip:desk@pbx.example.com",
        {"X-Traceparent": TRACEPARENT, "X-Session-Id": "s-1", "X-Customer-Id": "C-1",
         "X-Key": "secret-value"},
        None, ("secret-value",))


@pytest.mark.parametrize(("address", "declared", "said"), [
    ("sip:desk@pbx.example.com", {"account_headers": {"Customer": "customer_id"}},
     "custom SIP header, whose name begins with X-, and the endpoint names Customer"),
    ("sip:desk@pbx.example.com", {"account_parameters": {"region": "region"}},
     "carries no start message"),
    ("tel:+12025550123", {"account_parameters": {"region": "region"}}, "carries no start message"),
    ("tel:12025550123", {}, "is no phone number"),
    ("tel:+012025550123", {}, "is no phone number"),
    ("sip:pbx.example.com", {}, "is no SIP address")])
def test_an_address_or_endpoint_a_telephone_call_cannot_carry_is_refused_saying_why(
        address, declared, said):
    refused = channel_address(_endpoint(address, **declared), "s-1", ACCOUNT, TRACEPARENT)
    assert isinstance(refused, str) and said in refused


def test_the_engine_here_opens_no_channel_to_a_phone_number():
    opened = ChannelLine(AgentReached("tel:+12025550123", {}, None, ())).connect()
    assert isinstance(opened, str) and "only Evenwhen's service calls" in opened


def test_the_engine_here_refuses_to_call_a_phone_number(tmp_path, monkeypatch):
    package = load(voice_desk.package(tmp_path))
    accounts = package.environment.create_account.__globals__["_ACCOUNTS"]
    with voice_desk.the_desk(accounts, monkeypatch) as (_desk, live, transcription):
        caller = live.counterpart(transcription.transcriber())
        caller.begin(str(tmp_path / "run"), resume=False)
        asked = CallAsked("c1", {"text": "Hello.", "given": {}}, None, ["a", "b"], True,
                          AgentReached("sip:desk@pbx.example.com", {}, None, ()),
                          CallLimits(30.0, 0.7, 5.0), None, None, 1)
        with pytest.raises(Refusal, match="calls an agent only at a WebSocket address"):
            next(iter(caller.call(asked)))
        assert live.sessions == []


class _Closes:
    """A line to the agent that closes as it connects, with ``closed``."""

    def __init__(self, closed: Closed) -> None:
        self.closed = closed

    def connect(self) -> Closed:
        return self.closed

    def close(self) -> None:
        pass


class _Supplies:
    """``caller``, each call over the line ``line``."""

    def __init__(self, caller, line) -> None:
        self.caller, self.line = caller, line

    def __getattr__(self, name: str):
        return getattr(self.caller, name)

    def call(self, asked, line=None):
        return self.caller.call(asked, self.line)


def _play(root: Path, caller, receiver=None) -> dict:
    root.mkdir(parents=True, exist_ok=True)
    planned = write_planned(root / "planned.jsonl", [planned_row(
        scenario="asks_to_cancel_a_shipped_order", episode="episode_001", number=1)])
    return play_episodes(
        observer=PRINTED, package=caller.package, planned_path=planned, run_dir=root / "run",
        players=Players(AgentSource(None, agent_version="desk-v1"), caller, spoken=True),
        limits=PlayingLimits(max_parallelism=1), spans=Spans(receiver))


def test_a_line_the_agents_side_closed_as_it_connected_fails_the_call_as_the_agents(
        tmp_path, monkeypatch):
    package = load(voice_desk.package(tmp_path))
    accounts = package.environment.create_account.__globals__["_ACCOUNTS"]
    closed = Closed(False, "the agent's number was busy")
    with voice_desk.the_desk(accounts, monkeypatch) as (_desk, live, transcription):
        caller = _Supplies(live.counterpart(transcription.transcriber()), _Closes(closed))
        caller.package = package
        [row] = _play(tmp_path, caller)["episodes"]
    [failed] = row["turns"]
    assert (row["status"], failed["sender"], failed["charged_to"], failed["reason"]) == (
        "failed", "agent", ATTRIBUTED_TO_THE_AGENT, closed.reason)


def test_a_line_the_conducting_side_could_not_place_is_evenwhens_and_played_again(
        tmp_path, monkeypatch):
    package = load(voice_desk.package(tmp_path))
    accounts = package.environment.create_account.__globals__["_ACCOUNTS"]
    closed = Closed(False, "the telephony provider refused the call", ATTRIBUTED_TO_EVENWHEN)
    with voice_desk.the_desk(accounts, monkeypatch) as (_desk, live, transcription):
        caller = _Supplies(live.counterpart(transcription.transcriber()), _Closes(closed))
        caller.package = package
        assert _play(tmp_path, caller)["episodes"] == []
    [failed] = read_jsonl(tmp_path / "run" / run_artifacts.FAILED_TO_RUN)
    assert [one["reason"] for one in failed["attempts"]] == [closed.reason] * 2
    assert {one["charged_to"] for one in failed["attempts"]} == {ATTRIBUTED_TO_EVENWHEN}


def _spans_in(ended: CallEnded, trace: str) -> list[dict]:
    """A span of the agent's a tenth of a second into each of its utterances, on its clock."""
    return [dataclasses.asdict(Span(
        trace_id=trace, name=f"chat {number}",
        start=int((ended.began + ended.offset + utterance["started"] + 0.1) * 1e9),
        attributes={"gen_ai.operation.name": "chat", "gen_ai.request.model": "m"},
        resource={"service.name": "desk", "service.version": "v1"}))
        for number, utterance in enumerate(
            one for one in ended.speech["utterances"] if one["speaker"] == "agent")]


class _Reports:
    """``caller``, each call's end carrying a span of the agent's in each of its utterances, as
    the side conducting a call returns those a deployed agent reported to it; or, where a
    ``receiver`` is given, those spans kept by the run's receiver instead."""

    def __init__(self, caller, receiver: Receiver | None = None) -> None:
        self.caller, self.receiver = caller, receiver

    def __getattr__(self, name: str):
        return getattr(self.caller, name)

    def call(self, asked, line=None):
        trace = trace_id_of(asked.reached.headers["traceparent"])
        for given in self.caller.call(asked, line):
            if isinstance(given, CallEnded):
                spans = _spans_in(given, trace)
                assert spans
                if self.receiver is not None:
                    self.receiver.keep(Span(**span) for span in spans)
                else:
                    given = dataclasses.replace(given, spans=tuple(spans))
            yield given


def _spanned(row: dict) -> list:
    return [(turn.get("spans"), turn.get("model_calls")) for turn in row["turns"]
            if turn["sender"] == "agent"]


def test_spans_a_calls_end_carries_are_placed_on_its_turns_as_the_receivers_are(
        tmp_path, monkeypatch):
    rows = {}
    for name in ("reported", "received"):
        package = load(voice_desk.package(tmp_path / name))
        accounts = package.environment.create_account.__globals__["_ACCOUNTS"]
        receiver = Receiver(port=0, wait_seconds=0.1).start() if name == "received" else None
        try:
            with pytest.MonkeyPatch.context() as patched, \
                    voice_desk.the_desk(accounts, patched) as (_desk, live, transcription):
                caller = _Reports(live.counterpart(transcription.transcriber()), receiver)
                caller.package = package
                [rows[name]] = _play(tmp_path / name, caller, receiver)["episodes"]
        finally:
            if receiver is not None:
                receiver.stop()
    reported = _spanned(rows["reported"])
    assert all(spans == 1 for spans, _ in reported), reported
    assert reported == _spanned(rows["received"])
