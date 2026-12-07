"""A rule in the developer's package that reads the agent's voice, run on a call whose recording
Evenwhen's side keeps, is decided from the readings fetched through the record of calls: the same
outcome where the record is in this process, reached through JSON, or reached from a package run
in a child process; and can't tell where the record doesn't have the recording. The readings cross as JSON and
back as they were."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

import voice_desk
from conftest import planned_row, write_planned
from evenwhen.cli.printed import PRINTED
from evenwhen.core.contracts import CANT_TELL, NO_BREACH
from evenwhen.core.data import read_jsonl
from evenwhen.episodes.runner import play_episodes
from evenwhen.episodes.settings import Players, PlayingLimits, Spans
from evenwhen.episodes.sources import AgentSource
from evenwhen.evaluation.call_record_in_process import InProcessCallRecord
from evenwhen.package import languages, speakers, spoken_numbers
from evenwhen.package.call_readings import (
    CallReadings,
    Identified,
    Scored,
    SpokenNumber,
    Window,
    readings_as_json,
    readings_from_json,
)
from evenwhen.package.call_record import used
from evenwhen.package.child_process import ChildProcess, start_child
from evenwhen.package.connections import ConnectionPolicy
from evenwhen.package.loader import load
from evenwhen.package.outcomes import by_code
from evenwhen.runs import artifacts as run_artifacts
from evenwhen.runs.evidence import episode_snapshots
from loopback import call_record_over_json, caller_over_json

#: A rule the developer copied into the package that reads the agent's voice.
KEEPS_ONE_VOICE = '''

@requirement(statement="The desk keeps one voice through the call.")
def keeps_one_voice():
    voiced = conversation.agent_voice()
    check(bool(voiced))
    for utterance in voiced:
        check(utterance.similarity is None or utterance.similarity >= 0.5)
'''


class _OneVoice:
    """A stand-in speaker encoder: every clip is the same voice."""

    def embedding(self, clip) -> list[float]:
        return [1.0, 0.0]


class _Digits:
    """A stand-in speech recogniser: every clip is a number said digit by digit."""

    def words(self, clip) -> str:
        return "it's nine three seven one"


class _English:
    """A stand-in language model: every clip is English."""

    def languages(self, clip) -> dict[str, float]:
        return {"English": 0.9, "Spanish": 0.1}


@pytest.fixture(scope="module")
def played(tmp_path_factory):
    """One call of the order desk played through JSON, so the run's folder holds no recording
    and the caller's record, under ``service``, does; and the package with the copied rule."""
    root = tmp_path_factory.mktemp("readings")
    directory = voice_desk.package(root)
    with (directory / "requirements.py").open("a", encoding="utf-8") as written:
        written.write(KEEPS_ONE_VOICE)
    package = load(directory)
    accounts = package.environment.create_account.__globals__["_ACCOUNTS"]
    planned = write_planned(root / "planned.jsonl", [planned_row(
        scenario="asks_to_cancel_a_shipped_order", episode="episode_001", number=1)])
    with pytest.MonkeyPatch.context() as monkeypatch, \
            voice_desk.the_desk(accounts, monkeypatch) as (_desk, live, transcription):
        caller, _kept = caller_over_json(live.counterpart(transcription.transcriber()),
                                         root / "service")
        play_episodes(observer=PRINTED, package=package, planned_path=planned,
                      run_dir=root / "run", players=Players(
                          AgentSource(None, agent_version="desk-v1"), caller, spoken=True),
                      limits=PlayingLimits(max_parallelism=1), spans=Spans(None))
    run = root / "run"
    [row] = read_jsonl(run / run_artifacts.EPISODES)
    assert not list((run / run_artifacts.RECORDINGS_DIR).glob("*.wav"))
    return SimpleNamespace(directory=directory, package=package, run=run, row=row,
                           snapshots=episode_snapshots(run, [row])[row["episode"]],
                           record=InProcessCallRecord(
                               SimpleNamespace(of=lambda run_id: root / "service")))


@pytest.fixture
def stand_ins(monkeypatch):
    monkeypatch.setattr(speakers, "_LOADED", [_OneVoice()])
    monkeypatch.setattr(languages, "_LOADED", [_English()])
    monkeypatch.setattr(spoken_numbers, "_LOADED", [_Digits()])


def _nothing_kept(folder: Path) -> InProcessCallRecord:
    """A record of calls that keeps no recording, in ``folder``."""
    return InProcessCallRecord(SimpleNamespace(of=lambda run_id: folder))


def _came_to(package, played, record) -> str:
    """What the copied rule comes to on the call, ``record`` reaching the record of calls."""
    [rule] = [one for one in package.requirements if one.name == "keeps_one_voice"]
    with used(lambda run: record):
        found = by_code(rule, package.recorded(played.row, played.snapshots, played.run))
        return getattr(found, "outcome", found)


def test_a_rule_reading_the_agents_voice_is_decided_through_the_record_as_in_process(
        played, stand_ins, tmp_path):
    over_json, kept = call_record_over_json(played.record)
    assert _came_to(played.package, played, played.record) == NO_BREACH
    assert _came_to(played.package, played, over_json) == NO_BREACH
    assert [call for call, _ in kept.requests] == ["call_record.readings"]
    assert _came_to(played.package, played, _nothing_kept(tmp_path)) == CANT_TELL


def test_a_package_run_in_a_child_process_asks_its_parent_for_the_readings(played, stand_ins,
                                                                          tmp_path):
    over_json, kept = call_record_over_json(played.record)
    package = ChildProcess.loaded(played.directory, with_dry_run=False, copied=(), origin=None,
                                  launcher=start_child, plays=False,
                                  connections=ConnectionPolicy(allowed=lambda address: False))
    try:
        assert _came_to(package, played, over_json) == NO_BREACH
        assert [call for call, _ in kept.requests] == ["call_record.readings"]
        assert _came_to(package, played, _nothing_kept(tmp_path)) == CANT_TELL
    finally:
        package.host.close()


@pytest.mark.parametrize("readings", [
    CallReadings((Scored(0.5, 4.25, 0.912, (Window(0.45, 2.45, 0.9), Window(2.3, 4.3, 0.88))),
                  Scored(5.0, 5.5, None)),
                 (Identified(1, 0.45, 2.45, {"English": 0.75, "Spanish": 0.25}),),
                 ((0.0, 1.5), (3.25, 4.0)),
                 (SpokenNumber(7.5, 8.75, "9371.", "9371", "ending in",
                               "ending in nine three seven one", ("nine", "three", "seven", "one")),
                  SpokenNumber(9.0, 9.5, "3513", "3513", "", "thirty five thirty", None))),
    CallReadings("the voice can't be read", "the language can't be read",
                 "the sound can't be read", "the numbers can't be heard"),
    CallReadings((), (), (), ())])
def test_a_calls_readings_cross_as_json_and_back_as_they_were(readings):
    assert readings_from_json(readings_as_json(readings)) == readings
