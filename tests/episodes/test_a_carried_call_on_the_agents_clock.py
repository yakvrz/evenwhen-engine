"""A call whose line to the agent is carried through a relay that holds every message a fixed time
each way is recorded on the clock of the side that reaches the agent: the relay's hold is in none
of the agent's answer times or utterances, which are those of the same call played with the agent
reached directly, and the counterpart's replies come the relay's round trip later, as the agent
heard them.

Both calls run on real time, so how long the agent and the counterpart take to answer varies with
how busy the machine is, from one call to the next. Each figure is compared with the direct call's
to within half the hold, a margin that load doesn't reach, while a figure recorded on the wrong
clock is off by the round trip, four times that."""
from __future__ import annotations

import queue
import threading
import time
from pathlib import Path

import pytest

import voice_desk
from conftest import planned_row, write_planned
from evenwhen.cli.printed import PRINTED
from evenwhen.core.data import read_jsonl
from evenwhen.episodes.carried_line import CarriedLine, LineCarrier
from evenwhen.episodes.runner import play_episodes
from evenwhen.episodes.settings import Players, PlayingLimits, Spans
from evenwhen.episodes.sources import AgentSource
from evenwhen.episodes.voice_channel import ChannelLine
from evenwhen.package.loader import load
from evenwhen.package.speech_measures import measured_in
from evenwhen.runs import artifacts as run_artifacts

#: How long the relay holds each message, each way, in seconds.
HELD = 0.4
#: How far a figure of the relayed call may be from the direct call's, in seconds: within what
#: the machine's load moves it, and far short of the round trip a figure on the wrong clock holds.
WITHIN = HELD / 2


class _Held:
    """Messages handed on by ``deliver``, each :data:`HELD` seconds after it was put, in order,
    on a thread of its own."""

    def __init__(self, deliver) -> None:
        self.deliver = deliver
        self.waiting: queue.Queue = queue.Queue()
        threading.Thread(target=self._handed, daemon=True).start()

    def put(self, message) -> None:
        self.waiting.put((time.monotonic() + HELD, message))

    def _handed(self) -> None:
        while True:
            due, message = self.waiting.get()
            time.sleep(max(0.0, due - time.monotonic()))
            self.deliver(message)


class _Relay:
    """A line carried to ``line`` through a relay that holds each message :data:`HELD` seconds
    each way: :attr:`carried` is the line the call is conducted over."""

    def __init__(self, line) -> None:
        self.back: queue.Queue = queue.Queue()
        returning = _Held(self.back.put)
        self.carrier = LineCarrier(line, returning.put)
        going = _Held(self.carrier.handle)
        self.carried = CarriedLine(going.put, self._received)

    def _received(self, timeout: float):
        try:
            return self.back.get(timeout=timeout)
        except queue.Empty:
            return None


class _Relayed:
    """``caller``, each call conducted over a line to the agent carried through a :class:`_Relay`
    where ``relayed``, or over one opened directly otherwise."""

    def __init__(self, caller, relayed: bool) -> None:
        self.caller, self.relayed = caller, relayed

    def __getattr__(self, name: str):
        return getattr(self.caller, name)

    def call(self, asked, line=None):
        line = ChannelLine(asked.reached)
        return self.caller.call(asked, _Relay(line).carried if self.relayed else line)


def _played(root: Path, *, relayed: bool) -> tuple[dict, dict]:
    """One call of the order desk played under ``root``: its row and its measures."""
    root.mkdir(parents=True, exist_ok=True)
    package = load(voice_desk.package(root))
    accounts = package.environment.create_account.__globals__["_ACCOUNTS"]
    planned = write_planned(root / "planned.jsonl", [planned_row(
        scenario="asks_to_cancel_a_shipped_order", episode="episode_001", number=1)])
    with pytest.MonkeyPatch.context() as monkeypatch, \
            voice_desk.the_desk(accounts, monkeypatch) as (_desk, live, transcription):
        caller = _Relayed(live.counterpart(transcription.transcriber()), relayed)
        play_episodes(observer=PRINTED, package=package, planned_path=planned,
                      run_dir=root / "run", players=Players(
                          AgentSource(None, agent_version="desk-v1"), caller, spoken=True),
                      limits=PlayingLimits(max_parallelism=1), spans=Spans(None))
    [row] = read_jsonl(root / "run" / run_artifacts.EPISODES)
    return row, measured_in(root / "run", row["speech"])


@pytest.fixture(scope="module")
def both(tmp_path_factory):
    root = tmp_path_factory.mktemp("relayed")
    return _played(root / "direct", relayed=False), _played(root / "relayed", relayed=True)


def _replies(row: dict) -> list[float]:
    """For each utterance of the counterpart's after one of the agent's, the seconds from the
    end of the agent's to its start."""
    spoken = row["speech"]["utterances"]
    return [round(one["started"] - before["ended"], 3)
            for before, one in zip(spoken, spoken[1:], strict=False)
            if before["speaker"] == "agent" and one["speaker"] == "counterpart"]


def test_the_agents_answer_times_on_a_relayed_call_are_those_of_a_direct_one(both):
    (direct, measures), (relayed, carried) = both
    assert [turn["text"] for turn in relayed["turns"]] == [
        turn["text"] for turn in direct["turns"]]
    assert len(carried["response_latency"]) == len(measures["response_latency"]) >= 2
    for one, other in zip(carried["response_latency"], measures["response_latency"],
                          strict=True):
        assert one == pytest.approx(other, abs=WITHIN)
    assert carried["talk_over"] == measures["talk_over"]
    assert carried["barge_in"] == measures["barge_in"]
    agent = [(one["ended"] - one["started"]) for one in direct["speech"]["utterances"]
             if one["speaker"] == "agent"]
    assert [(one["ended"] - one["started"]) for one in relayed["speech"]["utterances"]
            if one["speaker"] == "agent"] == pytest.approx(agent, abs=WITHIN)


def test_the_counterparts_replies_on_a_relayed_call_come_the_round_trip_later(both):
    (direct, _), (relayed, _) = both
    later = [one - other for one, other in zip(_replies(relayed), _replies(direct), strict=True)]
    assert later
    assert later == pytest.approx([2 * HELD] * len(later), abs=WITHIN)
