"""The line to the agent on a call: an agent at a phone number or a SIP address is refused, since
the engine calls an agent only at a WebSocket address; and a line that names whose failure it
closed on ends the call as that side's."""
from __future__ import annotations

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
from evenwhen.episodes.runner import play_episodes
from evenwhen.episodes.settings import Players, PlayingLimits, Spans
from evenwhen.episodes.sources import AgentSource
from evenwhen.episodes.voice_channel import channel_address
from evenwhen.package.loader import load
from evenwhen.runs import artifacts as run_artifacts

TRACEPARENT = "00-0af7651916cd43dd8448eb211c80319c-b7ad6b7169203331-01"


@pytest.mark.parametrize("address", ["tel:+12025550123", "sip:desk@pbx.example.com",
                                     "SIPS:desk@example.com"])
def test_an_agent_at_a_phone_number_or_sip_address_is_refused(address):
    endpoint = VoiceEndpoint(url_env_var=None, session_id_header="X-Session-Id", url=address)
    with pytest.raises(Refusal, match="calls an agent only at a WebSocket address"):
        channel_address(endpoint, "s-1", {}, TRACEPARENT)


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


def test_a_line_that_failed_on_evenwhens_side_is_played_again(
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
