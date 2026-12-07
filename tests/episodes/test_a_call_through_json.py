"""A spoken conversation played through the simulated caller's interface in this process and
through JSON gives the same conversation, the recording and the caller's call logs kept in the
caller's own record; what the developer's side writes of a call played through JSON holds no
sentence of the caller's prompt and no audio, and neither does anything that crosses; the
recording is fetched through the record of calls; a line to the agent the developer's side supplies
crosses as messages beside the call's texts and gives the same conversation; and every value of a
call and of its line crosses as JSON and back as it was."""
from __future__ import annotations

import io
import json
import re
import wave
from pathlib import Path
from types import SimpleNamespace

import pytest

import voice_desk
from conftest import planned_row, write_planned
from evenwhen.cli.printed import PRINTED
from evenwhen.core.contracts import COUNTERPART_STAGE, TRANSCRIBER_STAGE
from evenwhen.core.data import read_jsonl
from evenwhen.episodes.agent_audio import AgentAudio
from evenwhen.episodes.agent_line import Closed, Connected, Received, Sent
from evenwhen.episodes.call_interface import (
    AgentReached,
    CallAsked,
    CallEnded,
    CallLimits,
    CallStopped,
    FailedSide,
    NotConducted,
    TurnEnded,
    Unheard,
)
from evenwhen.episodes.call_json import (
    asked_as_json,
    asked_from_json,
    given_as_json,
    given_from_json,
)
from evenwhen.episodes.carried_line import (
    CLOSE,
    CONNECT,
    LineCarrier,
    Unconnected,
    answer_as_json,
    answer_from_json,
    audio_as_frame,
    audio_from_frame,
    is_line_message,
    request_from_json,
)
from evenwhen.episodes.model_prompt import CUT_IN, OPENING, spoken_instructions
from evenwhen.episodes.runner import play_episodes
from evenwhen.episodes.settings import Players, PlayingLimits, Spans
from evenwhen.episodes.shown_brief import render_brief
from evenwhen.episodes.sources import AgentSource
from evenwhen.episodes.voice_channel import ChannelLine
from evenwhen.evaluation.call_record_in_process import InProcessCallRecord
from evenwhen.package.loader import load
from evenwhen.runs import artifacts as run_artifacts
from loopback import call_record_over_json, caller_over_json

#: What only the caller's own record keeps of a call.
CALLERS_OWN = ({run_artifacts.call_log(Path(), stage).as_posix()
                for stage in (COUNTERPART_STAGE, TRANSCRIBER_STAGE)})


class _SuppliesLine:
    """``caller``, each call given a line to the agent opened on this side, as the developer's
    install supplies one."""

    def __init__(self, caller) -> None:
        self.caller = caller

    def __getattr__(self, name: str):
        return getattr(self.caller, name)

    def call(self, asked, line=None):
        return self.caller.call(asked, line or ChannelLine(asked.reached))


def _played(root: Path, *, through_json: bool, line_supplied: bool = False) -> dict:
    """One call of the order desk reached as a voice, played under ``root``, its caller in this
    process or behind the service, given a line to the agent opened on this side where
    ``line_supplied``, its record kept under ``root / "service"``."""
    root.mkdir(parents=True, exist_ok=True)
    package = load(voice_desk.package(root, interrupts=1.0))
    accounts = package.environment.create_account.__globals__["_ACCOUNTS"]
    planned = write_planned(root / "planned.jsonl", [planned_row(
        scenario="asks_to_cancel_a_shipped_order", episode="episode_001", number=1)])
    kept = None
    with pytest.MonkeyPatch.context() as monkeypatch, \
            voice_desk.the_desk(accounts, monkeypatch) as (_desk, live, transcription):
        caller = live.counterpart(transcription.transcriber())
        if through_json:
            caller, kept = caller_over_json(caller, root / "service")
        if line_supplied:
            caller = _SuppliesLine(caller)
        result = play_episodes(
            observer=PRINTED, package=package, planned_path=planned, run_dir=root / "run",
            players=Players(AgentSource(None, agent_version="desk-v1"), caller, spoken=True),
            limits=PlayingLimits(max_parallelism=1), spans=Spans(None))
    return {"run": root / "run", "service": root / "service", "row": result["episodes"][0],
            "kept": kept, "package": package}


@pytest.fixture(scope="module")
def both(tmp_path_factory):
    root = tmp_path_factory.mktemp("calls")
    return (_played(root / "in_process", through_json=False),
            _played(root / "through_json", through_json=True))


@pytest.fixture(scope="module")
def line_supplied(tmp_path_factory):
    return _played(tmp_path_factory.mktemp("line") / "through_json", through_json=True,
                   line_supplied=True)


def _files(folder: Path) -> set[str]:
    return {path.relative_to(folder).as_posix() for path in folder.rglob("*") if path.is_file()}


def _said(row: dict) -> list:
    """What a conversation holds apart from the times real-time audio sets."""
    return [(turn["sender"], turn["status"], turn["text"], turn.get("done"),
             [(call["name"], call["via"]) for call in turn.get("calls") or ()])
            for turn in row["turns"]]


def test_a_call_through_json_is_the_call_played_in_this_process(both):
    here, there = both
    assert _said(there["row"]) == _said(here["row"])
    for key in ("status", "stop_reason", "stopped_by", "scenario", "manner"):
        assert there["row"][key] == here["row"][key]
    assert there["row"]["speech"].keys() == here["row"]["speech"].keys()
    assert there["row"]["speech"]["recordings"].keys() == {"agent", "counterpart"}
    recordings = {one["path"] for one in here["row"]["speech"]["recordings"].values()}
    assert _files(there["run"]) == _files(here["run"]) - recordings - CALLERS_OWN
    assert recordings | CALLERS_OWN <= _files(there["service"])


def _sentences(text: str) -> set[str]:
    """Each sentence of ``text`` of five words or more."""
    return {one.strip() for one in re.split(r"(?<=[.!?])\s+", text) if len(one.split()) >= 5}


def _held_text(folder: Path) -> dict[str, bytes]:
    return {name: (folder / name).read_bytes() for name in _files(folder)}


def test_nothing_of_a_call_the_developers_side_holds_has_a_prompt_sentence_or_audio(both):
    here, there = both
    row = there["row"]
    prompt = spoken_instructions(brief=render_brief(row["brief"]), manner=row["manner"],
                                 opens=True)
    # The brief and the manner are the package's own words, which its row keeps.
    theirs = _sentences(render_brief(row["brief"])) | _sentences(str(row["manner"]))
    sentences = (_sentences(prompt) | _sentences(OPENING) | _sentences(CUT_IN)) - theirs
    assert sentences
    # The caller in this process keeps its record in the run's folder, as the lab does: there
    # the check finds the prompt and the recording.
    kept_here = _held_text(here["run"])
    assert any(one in content.decode("utf-8", errors="replace")
               for content in kept_here.values() for one in sentences)
    assert any(content.startswith(b"RIFF") for content in kept_here.values())
    held = _held_text(there["run"])
    crossed = [body for _, body in there["kept"].requests] + there["kept"].answers
    for name, content in held.items():
        assert not content.startswith(b"RIFF"), name
        text = content.decode("utf-8", errors="replace")
        assert not [one for one in sentences if one in text], name
    for body in crossed:
        assert "RIFF" not in body and "UklGR" not in body
        assert not [one for one in sentences if one in body]


def test_the_recording_is_fetched_through_the_record_of_calls(both):
    _here, there = both
    record, kept = call_record_over_json(
        InProcessCallRecord(SimpleNamespace(of=lambda run: there["service"])))
    fetched = record.recording("run", there["row"]["speech"]["recordings"])
    with wave.open(io.BytesIO(fetched)) as played:
        assert played.getnchannels() == 2
        seconds = played.getnframes() / played.getframerate()
    assert seconds == pytest.approx(max(one["seconds"] for one in
                                        there["row"]["speech"]["recordings"].values()), abs=0.01)
    assert [call for call, _ in kept.requests] == ["call_record.recording"]
    rows = list(read_jsonl(there["run"] / run_artifacts.EPISODES))
    assert rows[0]["speech"]["recordings"] == there["row"]["speech"]["recordings"]


ASKED = CallAsked(conversation="c1__attempt_1", brief={"text": "Cancel order O-1.", "given": {}},
                  manner="calm", names=["the desk", "the customer"], agent_opens=False,
                  reached=AgentReached("ws://127.0.0.1:9/v1", {"x-key": "k"}, None, ("k",)),
                  limits=CallLimits(600.0, 0.3, 3.0), interrupts=0.5, pauses=None, seed=7)
FAILED = FailedSide("agent", "the agent closed its voice channel", "agent")


@pytest.mark.parametrize("given", [
    TurnEnded(4),
    CallEnded("done", "agent", {"utterances": [], "words": []}, [{"name": "x", "at": 1.0}],
              [], 0.25, 1_700_000_000.5, FAILED),
    CallEnded("silence", None, {}, [], [], 0.0, 1.0),
    CallEnded("done", "agent", {}, [], [], 0.0, 1.0, None,
              ({"trace_id": "0af7651916cd43dd8448eb211c80319c", "name": "chat m",
                "start": 1_700_000_000_500_000_000, "attributes": {"gen_ai.operation.name": "chat"},
                "events": [], "error": None, "resource": {"service.name": "desk"}},)),
    NotConducted(FAILED), Unheard("the transcriber failed"), CallStopped()])
def test_a_calls_values_cross_as_json_and_back_as_they_were(given):
    assert asked_from_json(asked_as_json(ASKED)) == ASKED
    assert given_from_json(given_as_json(given)) == given


def test_a_line_the_developers_side_supplies_crosses_as_messages_and_plays_the_same_call(
        both, line_supplied):
    here, _there = both
    played = line_supplied
    assert _said(played["row"]) == _said(here["row"])
    for key in ("status", "stop_reason", "stopped_by"):
        assert played["row"][key] == here["row"][key]
    kept = played["kept"]
    [asked] = [body for call, body in kept.requests if call == "caller.call"]
    reached = json.loads(asked)["reached"]
    assert (reached["headers"], reached["start"], reached["hidden"]) == ({}, None, [])
    texts = kept.line_texts
    assert texts[0] == CONNECT and texts[-1] == CLOSE
    assert isinstance(answer_from_json(texts[1]), Connected)
    assert kept.line_frames > 0


def test_nothing_of_a_supplied_line_that_crosses_has_a_prompt_sentence(line_supplied):
    row = line_supplied["row"]
    prompt = spoken_instructions(brief=render_brief(row["brief"]), manner=row["manner"],
                                 opens=True)
    theirs = _sentences(render_brief(row["brief"])) | _sentences(str(row["manner"]))
    sentences = (_sentences(prompt) | _sentences(OPENING) | _sentences(CUT_IN)) - theirs
    kept = line_supplied["kept"]
    for text in [*kept.line_texts, *(body for _, body in kept.requests), *kept.answers]:
        assert not [one for one in sentences if one in text]


@pytest.mark.parametrize("answer", [
    Connected(-0.125, AgentAudio("mulaw", 8000), 1_700_000_000.25),
    Connected(0.0, AgentAudio("pcm16", 24000), 1.0),
    Unconnected("the agent's voice channel at ws://x did not open: refused"),
    Received('{"type": "call", "name": "lookup", "at": 1.5}', 1_700_000_003.125),
    Sent(1_700_000_001.02), Closed(True), Closed(False)])
def test_each_message_back_from_a_line_crosses_as_json_and_back_as_it_was(answer):
    text = answer_as_json(answer)
    assert is_line_message(text)
    back = answer_from_json(text)
    if isinstance(answer, Connected):
        assert (back.offset, back.audio.recorded(), back.opened) == (
            answer.offset, answer.audio.recorded(), answer.opened)
    else:
        assert back == answer


def test_the_agents_audio_crosses_with_when_it_was_taken():
    taken = Received(b"\x01\x02" * 160, 1_700_000_002.5)
    assert audio_from_frame(audio_as_frame(taken)) == taken


def test_each_message_to_a_line_is_the_lines_and_no_other_text_is():
    assert [request_from_json(one) for one in (CONNECT, CLOSE)] == ["connect", "close"]
    assert is_line_message(CONNECT) and is_line_message(CLOSE)
    for other in (given_as_json(TurnEnded(1)), asked_as_json(ASKED), "not json", "[1]"):
        assert not is_line_message(other)
    assert LineCarrier(None, lambda message: None).handle(given_as_json(TurnEnded(1))) is False
