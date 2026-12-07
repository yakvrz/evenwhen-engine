"""A spoken conversation whose call Evenwhen's service broke off: the pass stops there with what
happened, as a pass its caller cancels, keeping nothing of the call, so the run is resumed later."""
from __future__ import annotations

from pathlib import Path

import pytest

import voice_desk
from conftest import planned_row, write_planned
from evenwhen.cli.printed import PRINTED
from evenwhen.episodes.runner import play_episodes
from evenwhen.episodes.settings import Players, PlayingLimits, Spans
from evenwhen.episodes.sources import AgentSource
from evenwhen.episodes.stops import ServiceFailed
from evenwhen.package.loader import load

BROKE_OFF = "Evenwhen's simulated caller broke off the call before it ended"


class BrokeOff:
    """``caller``, every call of which the service breaks off as it begins."""

    def __init__(self, caller) -> None:
        self.caller = caller

    def __getattr__(self, name: str):
        return getattr(self.caller, name)

    def call(self, asked, line=None):
        raise ServiceFailed(BROKE_OFF)
        yield


def test_a_call_the_service_broke_off_stops_the_pass_with_what_happened(tmp_path: Path):
    package = load(voice_desk.package(tmp_path))
    accounts = package.environment.create_account.__globals__["_ACCOUNTS"]
    planned = write_planned(tmp_path / "planned.jsonl", [planned_row(
        scenario="asks_to_cancel_a_shipped_order", episode="episode_001", number=1)])
    with pytest.MonkeyPatch.context() as monkeypatch, \
            voice_desk.the_desk(accounts, monkeypatch) as (_desk, live, transcription):
        caller = BrokeOff(live.counterpart(transcription.transcriber()))
        result = play_episodes(
            observer=PRINTED, package=package, planned_path=planned, run_dir=tmp_path / "run",
            players=Players(AgentSource(None, agent_version="desk-v1"), caller, spoken=True),
            limits=PlayingLimits(max_parallelism=1), spans=Spans(None))
    assert result["episodes"] == []
    assert isinstance(result["stopped_by"], ServiceFailed)
    assert str(result["stopped_by"].reason) == BROKE_OFF
