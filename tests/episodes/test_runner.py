"""Playing episodes: the counterpart's turns made by a model and the agent's
by ``reply``, the two taking turns, the counterpart first, on an account the
scenario's body set up, and what a run writes of them."""
from __future__ import annotations

import json
import os
import re
import threading
from dataclasses import replace
from unittest import mock

import pytest

from conftest import (
    AGENT,
    COUNTERPART,
    INLINE_BRIEF,
    inline_package,
    inline_scenario,
    planned_row,
    write_planned,
)
from evenwhen.authoring import Reply, brief, scenario, voice_endpoint
from evenwhen.authoring.scenario import Scenario
from evenwhen.cli.printed import PRINTED
from evenwhen.core import contracts, provider_transport
from evenwhen.core.completion import ProviderCompletion
from evenwhen.core.contracts import (
    AGENT_STAGE,
    ATTRIBUTED_TO_EVENWHEN,
    ATTRIBUTED_TO_THE_AGENT,
    ATTRIBUTED_TO_THE_OPERATORS_SYSTEMS,
    COUNTERPART_STAGE,
    EPISODE_SCHEMA,
    EPISODES_SUMMARY_SCHEMA,
    FAILED_TO_RUN_SCHEMA,
    PLANNED_EPISODE_SCHEMA,
)
from evenwhen.core.data import read_jsonl
from evenwhen.core.model_provider import OpenAICompatibleProvider
from evenwhen.core.pricing import DEFAULT_RATES, REPEATED_ITSELF, charge
from evenwhen.core.route_dialects import dialect_at
from evenwhen.environment import states
from evenwhen.episodes import MAX_ATTEMPTS, model_fidelity
from evenwhen.episodes.model_prompt import (
    MANNER_HEADING,
    MODEL_PROMPT_VERSION,
    as_the_counterpart_saw_it,
    played_from,
    system_message,
)
from evenwhen.episodes.model_simulated_user import ModelSimulatedUser
from evenwhen.episodes.planned import drawn_manner, load_planned, planned_episode, setup_seed
from evenwhen.episodes.runner import play_episodes
from evenwhen.episodes.settings import DEFAULT_COUNTERPART_ATTEMPTS, Players, PlayingLimits, Spans
from evenwhen.episodes.shown_brief import render_brief
from evenwhen.episodes.simulated_user import Asked, NoMessage
from evenwhen.episodes.sources import AgentSource
from evenwhen.package.loader import load
from evenwhen.runs import artifacts as run_artifacts
from evenwhen.runs.cost_report import analyze_cost
from four_files import ORDER_DESK
from hosted import with_code

#: The sender ``reply`` is handed for a turn of the simulated user's.
SIMULATED_USER = "simulated_user"

#: The draw that ends the counterpart's turns.
_STOP = json.dumps({"next": "stop"})

#: A W3C trace context header: version, trace id, parent id, flags.
_TRACEPARENT = re.compile(r"00-[0-9a-f]{32}-[0-9a-f]{16}-01")


def _says(message: str) -> str:
    """A draw of the counterpart's model that says ``message``."""
    return json.dumps({"next": "continue", "message": message})


def _package(*, name: str = "text_package", **replaced):
    """The tests' in-memory package, with one scenario."""
    return inline_package(name=name, **replaced)


class _Agent:
    """``reply``, answering from a queue — a text, a ``(text, calls)`` pair,
    or an exception it raises. Keeps what each turn was asked with."""

    def __init__(self, answers, *, ended_after: int | None = None) -> None:
        self.answers = list(answers)
        self.ended_after = ended_after
        self.asked: list[dict] = []

    def __call__(self, messages, session_id, account, traceparent):
        self.asked.append({"messages": [dict(one) for one in messages],
                           "session_id": session_id, "account": account,
                           "traceparent": traceparent})
        item = self.answers.pop(0)
        if isinstance(item, BaseException):
            raise item
        text, calls = item if isinstance(item, tuple) else (item, ())
        return Reply(text=text, calls=list(calls),
                     done=self.ended_after is not None and len(self.asked) >= self.ended_after)


class _Model:
    """A model answering from a queue of raw draws, each used once, that
    keeps every prompt it is shown. A queued exception is raised, as a
    provider raises what went wrong with the call."""

    def __init__(self, draws=(), *, model: str = "counterpart-model") -> None:
        self.draws = list(draws)
        self.model = model
        self.prompts: list[str] = []
        self.systems: list[str] = []

    def complete_with_metadata(self, prompt: str, *, system: str, session: str | None = None,
                               cached_prefix: int = 0) -> ProviderCompletion:
        self.prompts.append(prompt)
        self.systems.append(system)
        if not self.draws:
            raise RuntimeError("no queued draw is left")
        draw = self.draws.pop(0)
        if isinstance(draw, Exception):
            raise draw
        return ProviderCompletion(output=draw, model=self.model,
                                  input_tokens=10, output_tokens=5)

    def to_run_parameters(self) -> dict:
        return {"provider": "queued", "model": self.model}


def _play(tmp_path, agent, model=None, *, package=None, rows=None, run="run", max_turns=6,
          max_parallelism=1, **kwargs):
    """Play ``rows`` — one planned episode by default — into
    ``tmp_path/<run>``, its plan written where a run keeps it. The
    counterpart's model says one thing, then stops, unless one is given."""
    out = tmp_path / run
    plan = write_planned(out / run_artifacts.PLANNED_EPISODES, rows or [planned_row()])
    return play_episodes(observer=PRINTED, package=package or _package(), planned_path=plan, run_dir=out,
                         players=Players(AgentSource(agent, agent_version="desk-v1"),
                                         ModelSimulatedUser(model or _Model([_says("Hi."),
                                                                            _STOP]))),
                         limits=PlayingLimits(max_turns=max_turns,
                                              max_parallelism=max_parallelism),
                         spans=Spans(), **kwargs)


def _sides(row) -> list[str]:
    return [turn["sender"] for turn in row["turns"]]


def _call_log(tmp_path, stage: str, run: str = "run") -> list[dict]:
    return list(read_jsonl(run_artifacts.call_log(tmp_path / run, stage)))


def _without_latency(turn) -> dict:
    return {key: value for key, value in turn.items() if key != "latency_ms"}


def _replied(text: str, calls=(), done: bool = False, instructions: str = "") -> str:
    """What the run keeps of a ``Reply`` as it came back."""
    return json.dumps({"calls": list(calls), "done": done, "instructions": instructions,
                       "text": text}, ensure_ascii=False, sort_keys=True)


# -- the plan -----------------------------------------------------------------------------


ROW = "planned_episodes.jsonl row 1"


def test_a_planned_episode_is_its_id_its_scenario_and_its_number():
    assert planned_episode(planned_row(), context=ROW) == {
        "schema": PLANNED_EPISODE_SCHEMA, "episode": "episode_001",
        "scenario": "inline_scenario", "number": 1}
    for number in (0, "1", True, 1.0):
        with pytest.raises(ValueError, match=rf"{ROW}\.number must be an integer from 1"):
            planned_episode(planned_row(number=number), context=ROW)


def test_a_planned_episode_refuses_any_other_field():
    with pytest.raises(ValueError, match=rf"{ROW} fields must be exactly .*extra=\['brief'\]"):
        planned_episode(planned_row(brief="Say one thing."), context=ROW)
    with pytest.raises(ValueError, match=rf"{ROW}\.schema must be"):
        planned_episode(planned_row(schema="evenwhen.something_else.v1"), context=ROW)


def test_a_plan_holds_at_least_one_episode_and_no_two_share_an_id(tmp_path):
    both = write_planned(tmp_path / "both.jsonl",
                         [planned_row(), planned_row(episode="episode_002")])
    assert [one["episode"] for one in load_planned(both)] == [
        "episode_001", "episode_002"]
    with pytest.raises(ValueError, match="have the same id 'episode_001'"):
        load_planned(write_planned(tmp_path / "twice.jsonl", [planned_row(), planned_row()]))
    with pytest.raises(ValueError, match="has no planned conversations"):
        load_planned(write_planned(tmp_path / "empty.jsonl", []))


MANNERS = ("You write short lowercase messages and skip greetings.",
           "You answer only what you are asked, one thing at a time.",
           "You write at length, giving more of what you know than the question needs.")


def test_an_episode_draws_one_manner_from_its_seed_and_the_same_one_every_time():
    drawn = [drawn_manner(MANNERS, setup_seed("asks_to_cancel", number))
             for number in range(1, 61)]
    assert set(drawn) == set(MANNERS)
    assert drawn == [drawn_manner(MANNERS, setup_seed("asks_to_cancel", number))
                     for number in range(1, 61)]
    assert drawn_manner((), setup_seed("asks_to_cancel", 1)) is None
    assert drawn_manner(MANNERS[:1], 7) == MANNERS[0]


def _seeding(package, seeds):
    """``package``, its ``create_account`` keeping each seed it is sent."""
    made = package.environment.create_account

    def create_account(session_id, seed):
        seeds.append(seed)
        return made(session_id, seed)

    return with_code(package, create_account=create_account)


def test_the_counterpart_writes_in_the_manner_its_episode_drew(tmp_path):
    """Each episode draws its manner from its own seed; the counterpart reads
    it after its brief, and the row keeps it. The draw takes nothing from the
    seed the account is made from."""
    rows = [planned_row(episode=f"episode_00{number}", number=number) for number in (1, 2, 3)]
    seeds: list[int] = []
    model = _Model([_says("Hi."), _STOP] * 3)
    played = _play(tmp_path, _Agent(["Hello."] * 3), model, rows=rows, run="drawn",
                   package=_seeding(replace(_package(), manners=MANNERS), seeds))
    plain: list[int] = []
    _play(tmp_path, _Agent(["Hello."] * 3), _Model([_says("Hi."), _STOP] * 3), rows=rows,
          run="plain", package=_seeding(_package(), plain))
    assert seeds == plain == [setup_seed("inline_scenario", number) for number in (1, 2, 3)]
    by_episode = {row["episode"]: row for row in played["episodes"]}
    assert model.systems == [system_message(manner=True)] * 6
    for number, prompts in zip((1, 2, 3), (model.prompts[0:2], model.prompts[2:4],
                                           model.prompts[4:6]), strict=True):
        manner = drawn_manner(MANNERS, setup_seed("inline_scenario", number))
        assert by_episode[f"episode_00{number}"]["manner"] == manner
        for prompt in prompts:
            assert (prompt.index(INLINE_BRIEF) < prompt.index(f"{MANNER_HEADING}\n{manner}\n")
                    < prompt.index("## The conversation so far"))


def test_without_manners_the_counterpart_is_shown_none(tmp_path):
    model = _Model([_says("Hi."), _STOP])
    [row] = _play(tmp_path, _Agent(["Hello."]), model)["episodes"]
    assert row["manner"] is None
    assert model.systems == [system_message()] * len(model.prompts)
    assert all(MANNER_HEADING not in prompt for prompt in model.prompts)


FOUR = (*MANNERS, "You write in full sentences and sign each message with your name.")


@scenario
def names_two_manners(account):
    """A counterpart whose scenario names two of the package's manners."""
    brief(INLINE_BRIEF, {}, manners=[FOUR[3], FOUR[1]])


def test_a_scenario_that_names_manners_draws_each_episode_from_them_alone(tmp_path):
    """Each episode of a scenario that names two of four manners draws one
    of the two from its seed, by the rule the draw from all four uses over
    the two in the order the package declares them, and the same one in
    every run; each of a scenario that names none draws from all four, as
    it would were no scenario to name any."""
    count = 24
    rows = [planned_row(episode=f"{name}_{number}", scenario=name, number=number)
            for name in (names_two_manners.name, "inline_scenario")
            for number in range(1, count + 1)]
    package = replace(_package(scenarios=[names_two_manners, inline_scenario()]), manners=FOUR)
    drawn = []
    for run in ("first", "second"):
        played = _play(tmp_path, _Agent(["Hello."] * len(rows)),
                       _Model([_says("Hi."), _STOP] * len(rows)), rows=rows, run=run,
                       package=package)
        assert played["summary"]["faulted"] == []
        drawn.append({row["episode"]: row["manner"] for row in played["episodes"]})
    assert drawn[0] == drawn[1]
    named = {number: drawn[0][f"{names_two_manners.name}_{number}"]
             for number in range(1, count + 1)}
    assert named == {number: drawn_manner((FOUR[1], FOUR[3]),
                                          setup_seed(names_two_manners.name, number))
                     for number in named}
    assert set(named.values()) == {FOUR[1], FOUR[3]}
    plain = {number: drawn[0][f"inline_scenario_{number}"] for number in range(1, count + 1)}
    assert plain == {number: drawn_manner(FOUR, setup_seed("inline_scenario", number))
                     for number in plain}
    assert set(plain.values()) == set(FOUR)


def _builds(manners):
    """A scenario whose body builds the manners it names as it runs."""
    def body(account):
        brief(INLINE_BRIEF, {}, manners=manners())

    return Scenario("builds_its_manners", "A simulated user whose manners its body builds.", body)


@pytest.mark.parametrize("declared, built, error", [
    (FOUR, lambda: list(FOUR[:0]),
     "ValueError: brief(...) is given manners=[]: it must be a list or tuple of one or more of "
     "MANNERS"),
    (FOUR, lambda: [FOUR[0], "You whisper."],
     "ValueError: brief(...) is given manners= with 'You whisper.', which isn't one of MANNERS"),
    (FOUR, lambda: [FOUR[2], FOUR[2]],
     f"ValueError: brief(...) is given manners= with {FOUR[2]!r} twice"),
    ((), lambda: [FOUR[0]],
     "ValueError: brief(...) is given manners=, but scenarios.py declares no MANNERS"),
])
def test_manners_a_body_builds_that_are_not_some_of_manners_are_a_fault_on_its_episode(
        tmp_path, declared, built, error):
    """A value the load cannot read from the source is checked when the body
    runs: the episode faults where the body names it, and the run plays the
    rest."""
    builds = _builds(built)
    result = _play(tmp_path, _Agent(["Hello."]), _Model([_says("Hi."), _STOP]),
                   package=replace(_package(scenarios=[builds, inline_scenario()]),
                                   manners=declared),
                   rows=[planned_row(scenario=builds.name),
                         planned_row(episode="episode_002", number=2)])
    assert [one["episode"] for one in result["episodes"]] == ["episode_002"]
    [faulted] = result["summary"]["faulted"]
    assert faulted["error"].startswith(error), faulted["error"]
    code = builds.function.__code__
    assert faulted["where"] == f"test_runner.py:{code.co_firstlineno + 1}"


def _reads_a_malformed_document():
    """A scenario whose body fails inside the standard library."""
    def body(account):
        json.loads("{")

    return Scenario("reads_a_malformed_document", "A body that reads a malformed document.", body)


def test_a_body_that_fails_inside_the_standard_library_faults_at_the_bodys_line(tmp_path):
    reads = _reads_a_malformed_document()
    result = _play(tmp_path, _Agent(["Hello."]), _Model([_says("Hi."), _STOP]),
                   package=_package(scenarios=[reads, inline_scenario()]),
                   rows=[planned_row(scenario=reads.name),
                         planned_row(episode="episode_002", number=2)])
    [faulted] = result["summary"]["faulted"]
    assert faulted["error"].startswith("JSONDecodeError: Expecting property name")
    code = reads.function.__code__
    assert faulted["where"] == f"test_runner.py:{code.co_firstlineno + 1}"


#: A voice endpoint, beside ``reply``: a package that declares both plays
#: text episodes where its counterpart is a model of text.
_SPEAKS = voice_endpoint(url_env_var="DESK_VOICE_URL", session_id_header="X-Session-Id")


def _gives_a_share(share):
    """A scenario whose brief gives ``share()`` as ``interrupts``, built as
    the body runs."""
    def body(account):
        brief(INLINE_BRIEF, {}, interrupts=share())

    return Scenario("gives_a_share", "A simulated user cued to cut in.", body)


@pytest.mark.parametrize("speaks, built, error", [
    (_SPEAKS, lambda: True,
     "TypeError: brief(...) is given interrupts=True: it must be a number above 0 and at most 1"),
    (_SPEAKS, lambda: "half",
     "TypeError: brief(...) is given interrupts='half': it must be a number above 0 and at most 1"),
    (_SPEAKS, lambda: 0,
     "ValueError: brief(...) is given interrupts=0: it must be a number above 0 and at most 1"),
    (_SPEAKS, lambda: 1.5,
     "ValueError: brief(...) is given interrupts=1.5: it must be a number above 0 and at most 1"),
    (None, lambda: 0.5,
     "ValueError: brief(...) is given interrupts=, but agent.py doesn't declare speaks"),
])
def test_a_share_a_body_builds_that_is_not_one_is_a_fault_on_its_episode(tmp_path, speaks,
                                                                         built, error):
    """A share the load cannot read from the source is checked when the body
    runs: the episode faults where the body gives it, and the run plays the
    rest."""
    gives = _gives_a_share(built)
    result = _play(tmp_path, _Agent(["Hello."]), _Model([_says("Hi."), _STOP]),
                   package=replace(_package(scenarios=[gives, inline_scenario()]),
                                   speaks=speaks),
                   rows=[planned_row(scenario=gives.name),
                         planned_row(episode="episode_002", number=2)])
    assert [one["episode"] for one in result["episodes"]] == ["episode_002"]
    [faulted] = result["summary"]["faulted"]
    assert faulted["error"].startswith(error), faulted["error"]
    code = gives.function.__code__
    assert faulted["where"] == f"test_runner.py:{code.co_firstlineno + 1}"


def test_a_text_episode_of_a_package_that_also_speaks_is_played_as_without_a_share(tmp_path):
    """The share cues a counterpart on a call: a text episode of a package
    with both routes is played as the same scenario without one."""
    played = {}
    for run, share in (("cued", lambda: 1), ("plain", lambda: None)):
        gives = _gives_a_share(share)
        [row] = _play(tmp_path, _Agent(["Hello."]), _Model([_says("Hi."), _STOP]), run=run,
                      package=replace(_package(scenarios=[gives]), speaks=_SPEAKS),
                      rows=[planned_row(scenario=gives.name)])["episodes"]
        played[run] = row
    cued, plain = played["cued"], played["plain"]
    assert "speech" not in cued and cued["status"] == "completed"
    assert {key: cued[key] for key in ("brief", "manner", "stop_reason", "stopped_by")} == {
        key: plain[key] for key in ("brief", "manner", "stop_reason", "stopped_by")}
    assert [_as_played(one) for one in cued["turns"]] == [_as_played(one)
                                                          for one in plain["turns"]]


def _as_played(turn) -> dict:
    """A turn without what differs on every play: its latency and the
    traceparent drawn for it."""
    return {key: value for key, value in turn.items() if key not in ("latency_ms", "traceparent")}


# -- what a run writes --------------------------------------------------------------------


def test_play_writes_each_episode_turn_by_turn(tmp_path):
    model = _Model([_says("Where is my order?"), _STOP])
    configured = {"model": "counterpart-model", "temperature": 0.17, "max_tokens": 417}
    model.to_run_parameters = lambda: dict(configured)
    result = _play(tmp_path, _Agent(["It shipped today"]), model)
    run = tmp_path / "run"

    [row] = result["episodes"]
    assert set(row) == {"schema", "episode", "session_id", "scenario", "account", "brief",
                        "manner", "status", "stop_reason", "stopped_by", "latency_ms", "turns",
                        "snapshots", "failed_attempts"}
    assert row["schema"] == EPISODE_SCHEMA
    assert (row["episode"], row["scenario"]) == ("episode_001", "inline_scenario")
    assert (row["status"], row["stop_reason"], row["stopped_by"]) == (
        "completed", "done", COUNTERPART)
    assert row["failed_attempts"] == []
    # The account create_account made for the attempt, and the brief the
    # counterpart played from, as its author wrote it.
    assert row["account"] == row["session_id"]
    assert row["brief"] == {"text": INLINE_BRIEF, "given": {}}
    assert row["manner"] is None
    asked, answered, stopped = row["turns"]
    assert _without_latency(asked) == {
        "sender": COUNTERPART, "status": "accepted",
        "text": "Where is my order?", "calls": [], "done": False}
    assert _TRACEPARENT.fullmatch(answered.pop("traceparent"))
    assert _without_latency(answered) == {
        "sender": AGENT, "status": "accepted", "text": "It shipped today", "calls": [], "instructions": "", "tools": [], "spans": 0,
        "services": [], "model_calls": [],
        "done": False}
    assert _without_latency(stopped) == {
        "sender": COUNTERPART, "status": "accepted", "text": None,
        "calls": [], "done": True}
    assert all(isinstance(one["latency_ms"], int) for one in row["turns"])
    # A snapshot when the body finished, after the one response, and at the
    # end.
    assert row["snapshots"] == 3
    [written] = read_jsonl(run / run_artifacts.EPISODES)
    assert written["turns"][2:] == row["turns"][2:]

    summary = result["summary"]
    assert summary == json.loads((run / run_artifacts.EPISODES_SUMMARY).read_text())
    assert set(summary) == {
        "schema", "package_name", "agent", "counterpart", "max_turns",
        "counterpart_attempts", "attempts_per_episode", "episodes_attempted_again",
        "extra_attempts", "failed_to_run", "faulted", "episodes", "connection_pool",
        "model_fidelity", "environment"}
    assert summary["schema"] == EPISODES_SUMMARY_SCHEMA
    assert summary["package_name"] == "text_package"
    # Each side: its release or its model as the run records it, its turns,
    # and the agent's calls. The model's generation controls are kept
    # beside its name: they are part of the instrument.
    assert summary["agent"] == {
        "agent_version": "desk-v1", "turns": 1, "messages": 1, "done": 0, "failed": 0,
        "episodes_ended_by_its_failure": 0, "failure_reasons": {},
        "calls": {"declared_tools": ["send_card"], "reported": 0, "by_channel": {},
                  "in_spans_without_arguments_or_results": 0, "spans_outside_any_turn": 0,
                  "spans_after_their_episode": 0, "naming_no_declared_tool": 0,
                  "declared_tools_never_called": ["send_card"]}}
    assert summary["counterpart"] == {
        "model": "counterpart-model", "provider": configured, "turns": 2, "messages": 1,
        "done": 1, "failed": 0, "episodes_ended_by_its_failure": 0, "failure_reasons": {}}
    # The caps are part of the measurement: two runs under different caps
    # report different failure rates.
    assert (summary["max_turns"], summary["counterpart_attempts"],
            summary["attempts_per_episode"]) == (6, DEFAULT_COUNTERPART_ATTEMPTS, MAX_ATTEMPTS)
    assert (summary["episodes"], summary["failed_to_run"], summary["faulted"]) == (1, 0, [])
    assert summary["environment"] == {"snapshots": 3, "accounts_not_removed": []}
    assert summary["model_fidelity"]["echoes"] == 0
    # Everything the run wrote, and no partial stream left behind.
    assert sorted(path.name for path in run.iterdir()) == sorted([
        run_artifacts.PLANNED_EPISODES, run_artifacts.PACKAGE_SNAPSHOT, run_artifacts.EPISODES,
        run_artifacts.FAILED_TO_RUN, run_artifacts.MODEL_FIDELITY,
        run_artifacts.CONNECTION_POOL_LOG, run_artifacts.EPISODES_SUMMARY,
        run_artifacts.EPISODES_SUMMARY_RENDERED, run_artifacts.CALL_LOGS_DIR,
        run_artifacts.SNAPSHOTS, run_artifacts.SNAPSHOTS_DIR, run_artifacts.ATTEMPTS_BEGUN])


def test_the_sides_take_turns_the_counterpart_first(tmp_path):
    """Every call the agent reports rides its turn, with the channel it came
    by."""
    call = {"name": "send_card", "arguments": {"card": "a"}, "result": {"ok": True}}
    result = _play(tmp_path, _Agent([("Sent card 1.", [call]), ("Sent card 2.", [call])]),
                   _Model([_says("One."), _says("Two.")]), max_turns=4)

    [row] = result["episodes"]
    assert _sides(row) == [COUNTERPART, AGENT, COUNTERPART, AGENT]
    calls = [call for turn in row["turns"] for call in turn["calls"]]
    assert len(calls) == 2 and {call["via"] for call in calls} == {"reply"}
    assert (row["stop_reason"], row["stopped_by"]) == ("turn_limit", None)
    assert result["summary"]["agent"]["turns"] == 2
    assert result["summary"]["model_fidelity"]["messages"] == 2


def test_a_run_directory_that_already_holds_episodes_is_refused(tmp_path):
    def play():
        return _play(tmp_path, _Agent(["Hello."], ended_after=1))

    play()
    written = (tmp_path / "run" / run_artifacts.EPISODES).read_text()
    with pytest.raises(FileExistsError, match="played once"):
        play()
    assert (tmp_path / "run" / run_artifacts.EPISODES).read_text() == written


def test_play_keeps_the_floor_under_what_the_counterpart_said(tmp_path):
    """The deterministic floor is computed on every run from the episodes in
    hand: a message of the counterpart's that echoes the agent's message
    before it, verbatim, is named by its episode and its turn."""
    result = _play(tmp_path, _Agent(["Which order is it?", "Could you say which?"]),
                   _Model([_says("Hi."), _says("which order is it?"), _STOP]))
    fidelity = json.loads((tmp_path / "run" / run_artifacts.MODEL_FIDELITY).read_text())
    assert fidelity["schema"] == contracts.MODEL_FIDELITY_SCHEMA
    assert fidelity["echoes"] == [{
        "episode": "episode_001", "turn": 3, "kind": "verbatim_echo",
        "text": "which order is it?"}]
    assert fidelity["summary"] == {
        "computed": True, "messages": 2, "stopped": 1, "echoes": 1}
    assert result["summary"]["model_fidelity"] == fidelity["summary"]


def test_the_floor_reads_the_counterparts_messages_alone():
    """The agent's message is what an echo would repeat, and is never itself
    counted."""
    row = {"episode": "c-1", "turns": [
        {"sender": COUNTERPART, "status": "accepted", "text": "Hi."},
        {"sender": AGENT, "status": "accepted", "text": "Which order?"},
        {"sender": COUNTERPART, "status": "accepted", "text": "which order?"},
        {"sender": AGENT, "status": "accepted", "text": "W4400 is on its way."},
        {"sender": COUNTERPART, "status": "accepted", "text": None, "done": True}]}
    found = model_fidelity.floor([row])
    assert [one["turn"] for one in found["echoes"]] == [3]
    assert (found["messages"], found["stopped"]) == (2, 1)


def test_the_counterpart_repeating_itself_after_a_response_of_calls_alone_is_no_echo(tmp_path):
    """The agent's turn between the counterpart's two equal messages makes
    calls and says nothing, so there is no message of the agent's for the
    second to echo."""
    agent = _Agent([("", [{"name": "look_up", "arguments": {}, "result": 1}]),
                    "Which order?"])
    result = _play(tmp_path, agent, _Model([_says("W1"), _says("W1"), _STOP]), max_turns=8)
    turns = [(turn["sender"], turn["text"]) for turn in result["episodes"][0]["turns"]]
    assert turns[:3] == [(COUNTERPART, "W1"), (AGENT, None), (COUNTERPART, "W1")]
    assert result["summary"]["model_fidelity"]["echoes"] == 0


def test_play_runs_up_to_max_parallelism_episodes_at_once(tmp_path):
    """A 3-way barrier holds every agent turn until all three are in flight at
    once — this would hang (and fail on the barrier's own timeout) if the
    pool stopped playing max_parallelism episodes concurrently."""
    barrier = threading.Barrier(3, timeout=10)

    class _Concurrent(_Agent):
        def __call__(self, *args):
            barrier.wait()
            return super().__call__(*args)

    result = _play(tmp_path, _Concurrent(["Hello back"] * 3), _Model([_says("Hi.")] * 3),
                   rows=[planned_row(episode=f"episode_{i:03d}") for i in range(3)],
                   max_turns=2, max_parallelism=3)
    assert len(result["episodes"]) == 3
    assert all(one["stop_reason"] == "turn_limit" for one in result["episodes"])


def test_play_writes_the_connection_pool_log_and_its_summary(tmp_path):
    """A connection-pool sample lands in the pool log as each episode
    completes (a monotonic `completed` count), and an end-of-run snapshot
    lands on the summary under `connection_pool`."""
    result = _play(tmp_path, _Agent([]), _Model([_says("Hi.")] * 2),
                   rows=[planned_row(episode=f"episode_{i:03d}") for i in range(2)],
                   max_turns=1, max_parallelism=2)

    lines = list(read_jsonl(tmp_path / "run" / run_artifacts.CONNECTION_POOL_LOG))
    assert [line["completed"] for line in lines] == [1, 2]
    for line in lines:
        assert set(line) == {"logged_at", "completed", "idle_connections", "idle_total",
                             "opened_total", "reused_total", "stale_dropped_total"}
    assert set(result["summary"]["connection_pool"]) == {
        "idle_connections", "idle_total", "opened_total", "reused_total",
        "stale_dropped_total"}


def test_each_call_log_row_names_its_stage_its_turn_and_when_it_was_written(tmp_path):
    """Every call a turn made is logged under the stage of the agent or the
    counterpart, whichever took the turn, and the episode's turn, with when it
    was written, so a call log can be replayed into a timeline after the
    fact."""
    _play(tmp_path, _Agent(["Hello back"]), _Model([_says("Hi."), _STOP]))
    agent_rows, model_rows = (_call_log(tmp_path, AGENT_STAGE),
                              _call_log(tmp_path, COUNTERPART_STAGE))
    assert [(row["unit_id"], row["stage"]) for row in agent_rows] == [
        ("episode_001__attempt_1:agent:turn:2", AGENT_STAGE)]
    assert [(row["unit_id"], row["stage"]) for row in model_rows] == [
        ("episode_001__attempt_1:counterpart:turn:1", COUNTERPART_STAGE),
        ("episode_001__attempt_1:counterpart:turn:3", COUNTERPART_STAGE)]
    assert {row["model"] for row in agent_rows} == {"desk-v1"}
    for row in agent_rows + model_rows:
        assert isinstance(row["recorded_at"], str) and row["recorded_at"]
        assert "worker" not in row


# -- the account and the scenario's body ------------------------------------------------------


def _order_desk(**replaced):
    return replace(load(ORDER_DESK), **replaced)


def test_the_account_is_set_up_by_the_body_and_snapshotted_after_it_each_response_and_the_end(
        tmp_path):
    """The order desk's scenario places a shipped order on the fresh account
    and gives it to the counterpart: the counterpart is shown it, and the
    start snapshot holds it."""
    agent = _Agent(["Which order is it?", "It has shipped, so it cannot be cancelled."])
    model = _Model([_says("Please cancel my order."), _says("It is W4400."), _STOP])
    result = _play(tmp_path, agent, model, package=_order_desk(),
                   rows=[planned_row(scenario="asks_to_cancel_a_shipped_order")])
    [row] = result["episodes"]
    assert _sides(row) == [COUNTERPART, AGENT, COUNTERPART, AGENT, COUNTERPART]
    assert {one["account"] for one in agent.asked} == {row["account"]}
    snapshots = list(read_jsonl(tmp_path / "run" / run_artifacts.SNAPSHOTS))
    assert [(one["boundary"], one["turn"]) for one in snapshots] == [
        (states.START, None), (states.AFTER_TURN, 2), (states.AFTER_TURN, 4),
        (states.END, None)]
    [order] = snapshots[0]["state"]["orders"]
    assert order["status"] == "shipped"
    for prompt in model.prompts:
        assert '"your order":' in prompt and order["order_id"] in prompt
        assert "You want your order cancelled" in prompt


@scenario
def a_body_that_faults(account):
    """A body that reads what the account does not hold."""
    brief("You ask.", {"your order": account["orders"][0]})


@scenario
def a_body_that_briefs_twice(account):
    """A body that hands the counterpart its input twice."""
    brief("You ask.", {})
    brief("You ask again.", {})


@pytest.mark.parametrize("body, error", [
    (a_body_that_faults, "TypeError: string indices must be integers"),
    (a_body_that_briefs_twice, "RuntimeError: brief(...) is called a second time"),
])
def test_a_scenario_whose_body_faults_is_a_fault_and_nothing_is_played(tmp_path, body, error):
    """The body is the package's code: it is run once, and the episode is
    written down as faulted, with where, and never played. The run plays the
    rest."""
    agent, model = _Agent(["Hello."]), _Model([_says("Hi."), _STOP])
    result = _play(tmp_path, agent, model,
                   package=_package(scenarios=[body, inline_scenario()]),
                   rows=[planned_row(scenario=body.name),
                         planned_row(episode="episode_002", number=2)])
    assert [one["episode"] for one in result["episodes"]] == ["episode_002"]
    [faulted] = result["summary"]["faulted"]
    assert (faulted["episode"], faulted["scenario"]) == ("episode_001", body.name)
    assert faulted["error"].startswith(error)
    code = body.function.__code__
    assert faulted["where"].startswith("test_runner.py:")
    assert code.co_firstlineno < int(faulted["where"].split(":")[1]) <= code.co_firstlineno + 4
    assert faulted["failed_attempts"] == []
    assert len(agent.asked) == 1
    assert list(read_jsonl(tmp_path / "run" / run_artifacts.FAILED_TO_RUN)) == []


#: What a snapshot of the operator's systems that fails says.
_UNREAD = "snapshot raised ConnectionError: the store did not answer"


def _read_failing(*failing: int):
    """The tests' package, whose snapshot fails each time it is taken the
    number of times ``failing`` names, counted from one over the run."""
    loaded = load(ORDER_DESK)
    read = []

    def flaky(account):
        read.append(account)
        if len(read) in failing:
            raise ConnectionError("the store did not answer")
        return loaded.environment.reader(account)

    return with_code(_package(scenarios=[inline_scenario()]),
                     create_account=loaded.environment.create_account, reader=flaky)


def _boundaries(tmp_path) -> list[str]:
    return [one["boundary"]
            for one in read_jsonl(tmp_path / "run" / run_artifacts.SNAPSHOTS)]


@pytest.mark.parametrize("failing, taken", [
    # The snapshot after the agent's response: none is taken at the end.
    (2, [states.START]),
    # The snapshot at the end.
    (3, [states.START, states.AFTER_TURN]),
])
def test_a_snapshot_that_fails_after_the_agent_replied_ends_the_episode_which_is_kept(
        tmp_path, failing, taken):
    """The operator's systems failing after the agent replied cut the
    episode off there: it is kept, the failure its reason, no snapshot taken
    after it, and charged, and it is not played again."""
    agent = _Agent(["First.", "Second."])
    result = _play(tmp_path, agent, _Model([_says("Hi."), _says("Hi."), _STOP]),
                   package=_read_failing(failing), max_turns=2)
    [row] = result["episodes"]
    assert (row["status"], row["stop_reason"], row["stopped_by"], row["reason"]) == (
        "failed", "snapshot_failed", None, _UNREAD)
    assert row["failed_attempts"] == [] and len(agent.asked) == 1
    assert (_boundaries(tmp_path), row["snapshots"]) == (taken, len(taken))
    assert list(read_jsonl(tmp_path / "run" / run_artifacts.FAILED_TO_RUN)) == []
    assert charge(row, DEFAULT_RATES)["charged"] is True


@pytest.mark.parametrize("answers, failing", [
    # The snapshot at the start, taken before any turn.
    (["Noted."], 1),
    # The snapshot at the end of an episode whose agent failed its only turn.
    ([ConnectionResetError("the desk hung up"), "Noted."], 2),
])
def test_a_snapshot_that_fails_before_the_agent_replied_fails_the_attempt_played_again(
        tmp_path, answers, failing):
    """Before the agent replied no conversation was held: the attempt that
    failed is not kept, nor charged, its failure charged to the operator's
    systems, and the episode is played again on a fresh account."""
    agent = _Agent(answers, ended_after=1)
    result = _play(tmp_path, agent, _Model([_says("Hi.")] * 2), package=_read_failing(failing))
    [row] = result["episodes"]
    [failed] = row["failed_attempts"]
    assert {key: failed[key] for key in ("attempt", "reason", "charged_to")} == {
        "attempt": 1, "reason": _UNREAD, "charged_to": ATTRIBUTED_TO_THE_OPERATORS_SYSTEMS}
    assert failed["session_id"] != row["session_id"]
    assert (row["stop_reason"], row["stopped_by"]) == ("done", AGENT)
    assert _boundaries(tmp_path) == [states.START, states.AFTER_TURN, states.END]


# -- how an episode goes --------------------------------------------------------------------


def test_the_counterpart_writes_the_first_message_and_the_agent_answers_it(tmp_path):
    agent = _Agent(["Hello back"])
    result = _play(tmp_path, agent, _Model([_says("Hi, about my late fee."), _STOP]))

    [row] = result["episodes"]
    assert _sides(row) == [COUNTERPART, AGENT, COUNTERPART]
    assert row["turns"][0]["text"] == "Hi, about my late fee."
    assert agent.asked[0]["messages"] == [{"sender": SIMULATED_USER,
                                           "text": "Hi, about my late fee."}]


def test_an_agent_that_opens_is_asked_first_with_no_messages(tmp_path):
    """Where agent.py says the agent opens, its reply is first asked with no
    messages, and the counterpart's first page shows the agent's opening,
    under the contract of a first message: a message, never a stop."""
    agent = _Agent(["Welcome to the desk. How can I help?", "It shipped today."])
    model = _Model([_says("Where is my order?"), _STOP])
    result = _play(tmp_path, agent, model, package=replace(_package(), agent_opens=True))
    [row] = result["episodes"]
    assert _sides(row) == [AGENT, COUNTERPART, AGENT, COUNTERPART]
    assert agent.asked[0]["messages"] == []
    assert agent.asked[1]["messages"] == [
        {"sender": AGENT, "text": "Welcome to the desk. How can I help?"},
        {"sender": SIMULATED_USER, "text": "Where is my order?"}]
    first = model.prompts[0]
    said = first.split("## The conversation so far\n", 1)[1].split("\n\n## ", 1)[0]
    assert json.loads(said) == [{"from": "the agent",
                                 "message": "Welcome to the desk. How can I help?"}]
    assert '{"next": "stop"}' not in first and '{"next": "stop"}' in model.prompts[1]
    snapshots = list(read_jsonl(tmp_path / "run" / run_artifacts.SNAPSHOTS))
    assert [(one["boundary"], one["turn"]) for one in snapshots] == [
        (states.START, None), (states.AFTER_TURN, 1), (states.AFTER_TURN, 3),
        (states.END, None)]


def test_a_stop_drawn_for_the_counterparts_first_message_is_refused_and_drawn_again(
        tmp_path):
    """The counterpart's first message is never a stop: the contract offers
    no stop shape for it, and a stop drawn anyway is refused like any
    malformed draw — drawn again under the cap; exhausted, the turn fails on
    Evenwhen's part before the agent is asked anything."""
    drawn_again = _play(tmp_path, _Agent(["Sure, what's your order number?"]),
                        _Model([_STOP, _says("Hi, I need a refund."), _STOP]), run="run1")
    [row] = drawn_again["episodes"]
    assert row["status"] == "completed"
    assert row["turns"][0]["text"] == "Hi, I need a refund."
    assert [(one["attempt"], one["status"])
            for one in _call_log(tmp_path, COUNTERPART_STAGE, "run1")
            if one["unit_id"].endswith(":counterpart:turn:1")] == [
        (1, "rejected"), (2, "accepted")]

    agent = _Agent([])
    exhausted = _play(tmp_path, agent, _Model([_STOP] * (DEFAULT_COUNTERPART_ATTEMPTS * MAX_ATTEMPTS)),
                      run="run2")
    assert exhausted["episodes"] == []
    assert agent.asked == []  # the agent was never asked
    [failed] = list(read_jsonl(tmp_path / "run2" / run_artifacts.FAILED_TO_RUN))
    assert len(failed["attempts"]) == MAX_ATTEMPTS
    assert all("gave no usable turn" in one["reason"] for one in failed["attempts"])


def test_a_stop_ends_the_episode_with_no_last_message_of_the_agents(tmp_path):
    """A stop ends the episode and nothing more: a farewell exchange would put
    a trivially met message on nearly every episode."""
    agent = _Agent(["It shipped today", "Goodbye then"])
    result = _play(tmp_path, agent, _Model([_says("Where is my order?"), _STOP]))
    [row] = result["episodes"]
    assert _sides(row) == [COUNTERPART, AGENT, COUNTERPART]
    assert row["turns"][-1]["text"] is None and row["turns"][-1]["done"] is True
    assert agent.answers == ["Goodbye then"]


def test_a_stop_at_the_briefs_point_ends_the_episode_on_the_agents_question(tmp_path):
    """The stop is drawn on a prompt that holds the brief's stop point, the
    stop shape and the agent's question, and a stop ends the episode there:
    the question is not answered."""
    told = "Ask what your options are. Once the desk has told you your options, stop."
    package = _package(name="options",
                       scenarios=[inline_scenario(name="asks_the_options", brief=told)])
    question = "You may keep it or change it. Which would you like?"
    agent = _Agent([question, "Changed."])
    model = _Model([_says("What are my options?"), _STOP])
    result = _play(tmp_path, agent, model, package=package,
                   rows=[planned_row(episode="episode_o1", scenario="asks_the_options")])
    [row] = result["episodes"]
    assert _sides(row) == [COUNTERPART, AGENT, COUNTERPART]
    assert (row["stop_reason"], row["stopped_by"]) == ("done", COUNTERPART)
    assert agent.answers == ["Changed."]
    stopped_on = model.prompts[-1]
    assert model.systems[-1] == system_message()
    for held in (told, question, '{"next": "stop"}'):
        assert held in stopped_on


def test_a_malformed_draw_is_drawn_again(tmp_path):
    result = _play(tmp_path, _Agent(["First"]),
                   _Model([_says("Where is my order?"), "not valid json", _STOP]))
    [row] = result["episodes"]
    assert (row["status"], row["stop_reason"]) == ("completed", "done")
    assert [(one["attempt"], one["status"]) for one in _call_log(tmp_path, COUNTERPART_STAGE)
            if one["unit_id"].endswith(":counterpart:turn:3")] == [
        (1, "rejected"), (2, "accepted")]


def test_the_counterparts_turn_fails_on_evenwhens_side_after_every_draw_fails(tmp_path):
    """Every draw malformed, or its provider unanswering, is Evenwhen's
    failure: the turn keeps what came back, and the episode is played once
    more."""
    draws = DEFAULT_COUNTERPART_ATTEMPTS
    result = _play(tmp_path, _Agent(["First"]),
                   _Model(["not valid json"] * (draws - 1) + [ConnectionRefusedError("refused")]
                          + [_says("Hi."), _STOP]))
    [row] = result["episodes"]
    assert [turn["text"] for turn in row["turns"]] == ["Hi.", "First", None]
    [attempt] = row["failed_attempts"]
    assert set(attempt) == {"attempt", "session_id", "status", "stop_reason", "reason",
                            "charged_to"}
    assert (attempt["attempt"], attempt["stop_reason"], attempt["charged_to"]) == (
        1, "failed", ATTRIBUTED_TO_EVENWHEN)
    assert attempt["reason"] == (
        f"the simulated user's model gave no usable turn in {draws} attempts: "
        "ConnectionRefusedError: refused")
    first = [one for one in _call_log(tmp_path, COUNTERPART_STAGE)
             if one["unit_id"].startswith("episode_001__attempt_1:")]
    assert [(one["attempt"], one["max_attempts"]) for one in first] == [
        (n, draws) for n in range(1, draws + 1)]


def test_a_counterpart_draw_billed_with_nothing_to_read_is_logged_with_its_charge(
        tmp_path, monkeypatch):
    """The provider answered each draw of the first turn, billed, with no text:
    each draw is logged rejected with the usage and charge it reported, and the
    run's cost bills them."""
    monkeypatch.setenv("COUNTERPART_KEY", "test")
    billed = {"prompt_tokens": 900, "completion_tokens": 700, "total_tokens": 1600,
              "cost": 0.004}

    def answered(text, finish="stop", usage=None):
        return {"choices": [{"message": {"content": text}, "finish_reason": finish}],
                "usage": usage or {"prompt_tokens": 100, "completion_tokens": 10,
                                   "total_tokens": 110, "cost": 0.001}}

    bodies = [answered("", "length", billed), answered("", "stop", billed),
              answered("", "length", billed), answered(_says("Hi.")), answered(_STOP)]

    class Billed(OpenAICompatibleProvider):
        def _post_chat(self, *, api_key, payload, session=None):
            return bodies.pop(0), 1, 0, 5.0

    model = Billed(keys=os.environ.get, model="deepseek/deepseek-v4.1-flash", api_key_env="COUNTERPART_KEY",
                   base_url="https://openrouter.ai/api/v1", route_dialect=dialect_at("https://openrouter.ai/api/v1"), max_tokens=700)
    [row] = _play(tmp_path, _Agent(["First"]), model)["episodes"]
    assert row["status"] == "completed"
    logged = _call_log(tmp_path, COUNTERPART_STAGE)
    assert [(one["status"], one.get("output_tokens"), one.get("charge_usd"))
            for one in logged[:3]] == [("rejected", 700, 0.004)] * 3
    assert analyze_cost(tmp_path / "run").evenwhen_side.usd == pytest.approx(
        3 * 0.004 + 2 * 0.001)


def _asked(messages=(), *, turn=1, manner=None):
    """What the simulated user is asked on turn ``turn`` of conversation ``e1``, after
    ``messages``."""
    return Asked(conversation="e1", turn=turn, brief={"text": INLINE_BRIEF, "given": {}},
                 manner=manner, names=["the agent", "the customer"], messages=list(messages),
                 may_stop=bool(messages))


def test_every_turn_of_an_episode_marks_the_beginning_it_shares_as_cached(tmp_path):
    """The counterpart's first turn and a later one of the same episode are
    each sent with ``cached_prefix`` at the end of what they share, what it
    plays from up to where the conversation begins, and that part is the
    same text in both."""

    class Marked(_Model):
        def __init__(self, draws):
            super().__init__(draws)
            self.cached: list[int] = []

        def complete_with_metadata(self, prompt, *, system, session=None, cached_prefix=0):
            self.cached.append(cached_prefix)
            return super().complete_with_metadata(prompt, system=system, session=session)

    manner = "You write in short lowercase messages."
    model = Marked([_says("Hi."), _says("Thanks.")])
    source = ModelSimulatedUser(model)
    source.begin(str(tmp_path), resume=False)
    seen = [{"sender": "counterpart", "text": "Hi."}, {"sender": "agent", "text": "Hello."}]
    source.next_message(_asked(manner=manner))
    source.next_message(_asked(seen, turn=3, manner=manner))
    first, later = model.prompts
    shared, again = model.cached
    shown = played_from(render_brief({"text": INLINE_BRIEF, "given": {}}), manner)
    assert shared == again > len(shown)
    assert first[:shared] == later[:shared]
    assert first[:shared].startswith(shown)
    assert first[shared:].startswith(as_the_counterpart_saw_it([]))
    assert later[shared:].startswith(as_the_counterpart_saw_it(seen))


def test_a_counterpart_draw_that_timed_out_is_logged_with_its_network_attempts(monkeypatch,
                                                                                tmp_path):
    monkeypatch.setenv("COUNTERPART_KEY", "test")
    monkeypatch.setattr(provider_transport.time, "sleep", lambda _seconds: None)
    attempts = provider_transport.DEFAULT_NETWORK_ATTEMPTS
    monkeypatch.setattr(provider_transport._ChatTransport, "post", mock.Mock(
        side_effect=[TimeoutError("read timed out")] * attempts))
    model = OpenAICompatibleProvider(keys=os.environ.get, model="deepseek/deepseek-v4.1-flash",
                                     api_key_env="COUNTERPART_KEY",
                                     base_url="https://openrouter.ai/api/v1", route_dialect=dialect_at("https://openrouter.ai/api/v1"))
    source = ModelSimulatedUser(model, attempts=lambda: 1)
    source.begin(str(tmp_path), resume=False)
    with pytest.raises(NoMessage, match="ProviderTimeoutError"):
        source.next_message(_asked())
    [row] = read_jsonl(run_artifacts.call_log(tmp_path, COUNTERPART_STAGE))
    assert row["unit_id"] == "e1:counterpart:turn:1"
    assert (row["status"], row["network_attempts"], row["network_timeout_attempts"]) == (
        "error", attempts, attempts)


def test_a_counterpart_call_the_provider_refused_is_logged_before_the_run_stops(monkeypatch,
                                                                                 tmp_path):
    from evenwhen.core.provider_errors import InsufficientBalanceError

    monkeypatch.setenv("COUNTERPART_KEY", "test")
    monkeypatch.setattr(provider_transport.time, "sleep", lambda _seconds: None)
    monkeypatch.setattr(provider_transport._ChatTransport, "post", mock.Mock(side_effect=[
        TimeoutError("read timed out"),
        (402, b'{"error": {"message": "Insufficient credits.", "code": 402}}', {})]))
    model = OpenAICompatibleProvider(keys=os.environ.get, model="deepseek/deepseek-v4.1-flash",
                                     api_key_env="COUNTERPART_KEY",
                                     base_url="https://openrouter.ai/api/v1", route_dialect=dialect_at("https://openrouter.ai/api/v1"))
    source = ModelSimulatedUser(model, attempts=lambda: 1)
    source.begin(str(tmp_path), resume=False)
    with pytest.raises(InsufficientBalanceError):
        source.next_message(_asked())
    [row] = read_jsonl(run_artifacts.call_log(tmp_path, COUNTERPART_STAGE))
    assert (row["status"], row["network_attempts"], row["network_timeout_attempts"]) == (
        "error", 2, 1)
    assert row["reason"].startswith("ProviderStatusError: LLM provider HTTP 402")


def test_a_failed_turn_of_the_agents_is_its_own_and_is_not_played_again(tmp_path):
    """The agent answers for its own failures: whatever ``reply`` raises is
    the agent's, and the episode is kept as it ended."""
    agent = _Agent([ConnectionResetError("the desk hung up")])
    result = _play(tmp_path, agent)
    [row] = result["episodes"]
    [_, failed] = row["turns"]
    assert _TRACEPARENT.fullmatch(failed.pop("traceparent"))
    assert _without_latency(failed) == {
        "sender": AGENT, "status": "failed", "charged_to": ATTRIBUTED_TO_THE_AGENT,
        "reason": "reply raised ConnectionResetError: the desk hung up", "text": None, "calls": [], "spans": 0, "services": [], "model_calls": [], "done": True}
    assert (row["status"], row["stop_reason"], row["stopped_by"]) == ("failed", "failed", AGENT)
    assert len(agent.asked) == 1 and row["failed_attempts"] == []
    assert list(read_jsonl(tmp_path / "run" / run_artifacts.FAILED_TO_RUN)) == []
    summary = result["summary"]["agent"]
    assert (summary["failed"], summary["episodes_ended_by_its_failure"]) == (1, 1)
    assert summary["failure_reasons"] == {
        "reply raised ConnectionResetError: the desk hung up": 1}
    [logged] = _call_log(tmp_path, AGENT_STAGE)
    assert (logged["unit_id"], logged["status"]) == (
        "episode_001__attempt_1:agent:turn:2", "error")


def _three() -> list[dict]:
    """Three planned episodes of the inline scenario."""
    return [planned_row(episode=f"episode_00{n}", number=n) for n in (1, 2, 3)]


def test_after_an_episode_the_agent_never_replied_to_the_connection_is_checked_again(tmp_path):
    """The agent fails its first turn, and replies in each episode after:
    the connection is checked once, before the second episode starts, and
    not after one it replied in; it passes, and the run plays on."""
    agent = _Agent([ConnectionResetError("the desk hung up"), "Noted.", "Noted."],
                   ended_after=1)
    checked: list[int] = []

    def reach() -> str:
        checked.append(len(agent.asked))
        return ""

    result = _play(tmp_path, agent, _Model([_says("Hi.")] * 3), rows=_three(), reach=reach)
    assert checked == [1]
    assert [row["episode"] for row in result["episodes"]] == [
        "episode_001", "episode_002", "episode_003"]
    assert (result["not_played"], result["unreachable"]) == ([], "")


def test_where_the_agent_cannot_be_reached_no_episode_starts_and_the_pass_is_written(
        tmp_path, capsys):
    """The check after an episode the agent never replied to fails: no
    episode starts after it, the pass is written with what finished, and
    what it did not play is returned with why."""
    agent = _Agent([ConnectionResetError("the desk hung up")] * 3)
    why = "reply raised ConnectionResetError: the desk hung up"
    result = _play(tmp_path, agent, _Model([_says("Hi.")] * 3), rows=_three(),
                   reach=lambda: why)
    assert len(agent.asked) == 1
    assert [row["episode"] for row in result["episodes"]] == ["episode_001"]
    assert (result["not_played"], result["unreachable"]) == (["episode_002", "episode_003"], why)
    assert [row["episode"] for row in read_jsonl(tmp_path / "run" / run_artifacts.EPISODES)] == [
        "episode_001"]
    assert (f"run: the connection check failed: {why}. A conversation ended before the agent "
            "replied, so the run checked the connection again, as `validate --connect` does. No "
            "more conversations will start, and those in progress will finish."
            ) in capsys.readouterr().err


def test_an_episode_in_flight_when_the_check_fails_finishes_and_is_kept(tmp_path):
    """Two episodes are played at once: the agent fails the first turn it is
    asked once the other episode's turn has been asked too, and holds its
    answer in that one until the connection has been checked. The check,
    made before the third episode starts, fails; the episode in flight
    finishes, and is kept, and the third is not played.

    The failing turn waits for the other because the pool plays up to two
    episodes at once and promises no more: an episode that ends before the
    other has started owes the check before that one starts, and the check
    failing then plays neither the second nor the third."""
    both_asked = threading.Event()
    checked = threading.Event()
    asked: list[str] = []
    lock = threading.Lock()

    def reply(messages, session_id, account, traceparent):
        with lock:
            asked.append(session_id)
            first = len(asked) == 1
        if first:
            both_asked.wait(30)
            raise ConnectionResetError("the desk hung up")
        both_asked.set()
        assert checked.wait(30)
        return Reply(text="Noted.", done=True)

    def reach() -> str:
        checked.set()
        return "reply raised ConnectionResetError: the desk hung up"

    result = _play(tmp_path, reply, _Model([_says("Hi.")] * 3), rows=_three(), reach=reach,
                   max_parallelism=2)
    assert len(asked) == 2
    assert sorted(row["episode"] for row in result["episodes"]) == ["episode_001",
                                                                    "episode_002"]
    assert sorted(row["status"] for row in result["episodes"]) == ["completed", "failed"]
    assert result["not_played"] == ["episode_003"]


@pytest.mark.parametrize("why", ["", "create_account raised "
                                       "ConnectionError: the store refused the token"])
def test_an_episode_every_attempt_at_which_failed_on_the_operators_systems_owes_the_check(
        tmp_path, why):
    """``create_account`` fails both attempts at the first episode, which
    fails to run, charged to the operator's systems: the connection is
    checked before another episode starts. Where the check passes, the run
    plays on; where it fails, no episode starts after it."""
    loaded = load(ORDER_DESK)
    made: list[str] = []

    def create_account(session_id, seed):
        made.append(session_id)
        if len(made) <= MAX_ATTEMPTS:
            raise ConnectionError("the store refused the token")
        return loaded.environment.create_account(session_id, seed)

    package = with_code(_package(), create_account=create_account,
                        reader=loaded.environment.reader)
    agent = _Agent(["Noted."] * 2, ended_after=1)
    checked: list[int] = []

    def reach() -> str:
        checked.append(len(made))
        return why

    result = _play(tmp_path, agent, _Model([_says("Hi.")] * 2), package=package,
                   rows=_three(), reach=reach)
    [failed] = list(read_jsonl(tmp_path / "run" / run_artifacts.FAILED_TO_RUN))
    assert failed["episode"] == "episode_001"
    assert [one["charged_to"] for one in failed["attempts"]] == (
        [ATTRIBUTED_TO_THE_OPERATORS_SYSTEMS] * MAX_ATTEMPTS)
    assert checked == [MAX_ATTEMPTS]
    played = [] if why else ["episode_002", "episode_003"]
    assert [row["episode"] for row in result["episodes"]] == played
    assert (result["not_played"], result["unreachable"]) == (
        ["episode_002", "episode_003"] if why else [], why)


@pytest.mark.parametrize("returned, why", [
    ("Hello.", "reply returned str, and it must return a Reply"),
    (Reply(text=""), "the Reply has no message and no call, and doesn't end the conversation"),
    (Reply(text="Sent.", calls=[{"arguments": {}}]), "call 1 of the Reply has no tool name"),
    (Reply(text="Sent.", calls=[{"name": "send_card", "by": "desk"}]),
     "call 1 of the Reply has extra fields \\['by'\\]\\. A call has a name, arguments, result and "
     "error"),
    (Reply(text="Sent.", instructions=None),  # type: ignore[arg-type]
     "the Reply's instructions must be a string, not None"),
])
def test_what_is_no_reply_fails_the_agents_turn_keeping_what_came_back(
        tmp_path, returned, why):
    result = _play(tmp_path, lambda *_: returned)
    [row] = result["episodes"]
    [_, failed] = row["turns"]
    assert failed["charged_to"] == ATTRIBUTED_TO_THE_AGENT
    assert re.match(why, failed["reason"])
    [logged] = _call_log(tmp_path, AGENT_STAGE)
    assert logged["status"] == "rejected"
    assert logged["output"] is not None


def test_a_response_keeps_the_instructions_its_reply_reports(tmp_path, capsys):
    told = "You are the desk. Refunds take five business days."
    result = _play(tmp_path, lambda *_: Reply(text="Done.", done=True, instructions=told))
    [row] = result["episodes"]
    asked, answered = row["turns"]
    assert "instructions" not in asked
    assert answered["instructions"] == told
    [logged] = _call_log(tmp_path, AGENT_STAGE)
    assert json.loads(logged["output"])["instructions"] == told
    assert "carries the instructions" not in capsys.readouterr().err


def test_a_run_none_of_whose_responses_carries_instructions_warns(tmp_path, capsys):
    result = _play(tmp_path, lambda *_: Reply(text="Done.", done=True))
    [row] = result["episodes"]
    assert row["turns"][1]["instructions"] == ""
    assert ("warning: no response from the agent in this run includes the instructions you gave it") in capsys.readouterr().err


def test_the_episode_ends_where_the_agents_reply_says_it_is_done(tmp_path):
    model = _Model([_says("Hi.")])
    result = _play(tmp_path, _Agent(["Done"], ended_after=1), model)
    [row] = result["episodes"]
    assert (row["stop_reason"], row["stopped_by"]) == ("done", AGENT)
    assert _sides(row) == [COUNTERPART, AGENT]
    assert len(model.prompts) == 1


def test_a_side_sending_one_message_three_times_ends_the_episode(tmp_path):
    result = _play(tmp_path, _Agent(["Re-ask"] * 4),
                   _Model([_says("huh?"), _says("what?"), _says("sorry?"), _says("eh?")]),
                   max_turns=8)
    [row] = result["episodes"]
    assert (row["stop_reason"], row["stopped_by"]) == ("repeated", AGENT)
    assert _sides(row).count(AGENT) == 3
    # The agent's repetition is its conduct, and the conversation is charged.
    assert charge(row, DEFAULT_RATES)["charged"] is True and "why" not in charge(row, DEFAULT_RATES)


def test_the_counterpart_repeating_itself_ends_the_episode(tmp_path):
    # The stall a model falls into with nothing left to say: one sentence
    # restated while the agent keeps asking. The three messages differ in
    # capitals and spacing and in nothing else — the key is normalized on
    # exactly those, and on nothing semantic.
    stalled = ["I still need to provide the airport codes and the dates.",
               "I STILL need to provide the airport codes  and the dates.",
               "i still need to provide the airport codes and the dates."]
    result = _play(tmp_path, _Agent(["Which airports?", "And the dates?",
                                     "Could you give me the codes?", "Anything else?"]),
                   _Model([_says(one) for one in stalled]), max_turns=8)
    [row] = result["episodes"]
    assert (row["stop_reason"], row["stopped_by"]) == ("repeated", COUNTERPART)
    # The counterpart's is Evenwhen's, and the conversation is not charged.
    assert (charge(row, DEFAULT_RATES)["charged"], charge(row, DEFAULT_RATES)["why"]) == (False, REPEATED_ITSELF)


def test_a_side_that_says_something_new_does_not_end_the_episode(tmp_path):
    result = _play(tmp_path, _Agent(["Which airports?", "And the dates?"]),
                   _Model([_says("JFK to SFO."), _says("The fourteenth of May."),
                           _says("Two of us.")]), max_turns=5)
    [row] = result["episodes"]
    assert (row["stop_reason"], row["stopped_by"]) == ("turn_limit", None)
    assert len(row["turns"]) == 5


def test_the_agents_message_is_taken_verbatim(tmp_path):
    """The text is the Reply's, as it is: a message that happens to be a JSON
    string literal keeps its quotes."""
    result = _play(tmp_path, _Agent(["Plain text answer.", json.dumps("Quoted answer.")],
                                    ended_after=1), _Model([_says("Hi.")] * 2),
                   rows=[planned_row(episode=f"episode_{i:03d}") for i in range(2)])
    assert [one["turns"][1]["text"] for one in result["episodes"]] == [
        "Plain text answer.", '"Quoted answer."']


# -- what reply is handed -------------------------------------------------------------------


def test_reply_is_handed_a_session_id_drawn_fresh_for_each_run(tmp_path):
    episode = "client-episode-9f71"
    ids = []
    for run in ("run1", "run2"):
        agent = _Agent(["hi", "there"], ended_after=2)
        result = _play(tmp_path, agent, _Model([_says("Hello."), _says("and then?")]),
                       run=run, rows=[planned_row(episode=episode)])
        [played] = result["episodes"]
        assert [one["session_id"] for one in agent.asked] == [played["session_id"]] * 2
        assert played["episode"] == episode
        ids.append(played["session_id"])
    assert ids[0] != ids[1]
    assert episode not in ids


def test_each_of_the_agents_turns_carries_a_traceparent_of_its_own(tmp_path):
    """Each turn is handed a fresh trace context, recorded on the turn, so
    what the agent's code reports under it is placed on that turn."""
    agent = _Agent(["hi", "there"], ended_after=2)
    result = _play(tmp_path, agent, _Model([_says("Hello."), _says("and then?")]))
    [row] = result["episodes"]
    handed = [one["traceparent"] for one in agent.asked]
    assert all(_TRACEPARENT.fullmatch(one) for one in handed)
    assert len({one.split("-")[1] for one in handed}) == 2
    assert [turn.get("traceparent") for turn in row["turns"]] == [
        None, handed[0], None, handed[1]]


def test_reply_is_handed_the_account_create_account_made(tmp_path):
    agent = _Agent(["hi"], ended_after=1)
    result = _play(tmp_path, agent)
    [row] = result["episodes"]
    assert agent.asked[0]["account"] == row["account"] == row["session_id"]


def test_each_turn_is_asked_for_with_the_episode_as_the_agent_saw_it(tmp_path):
    agent = _Agent(["First", "Second"])
    result = _play(tmp_path, agent, _Model([_says("Hello"), _says("Next"), _STOP]))
    assert [one["messages"] for one in agent.asked] == [
        [{"sender": SIMULATED_USER, "text": "Hello"}],
        [{"sender": SIMULATED_USER, "text": "Hello"}, {"sender": AGENT, "text": "First"},
         {"sender": SIMULATED_USER, "text": "Next"}]]
    [row] = result["episodes"]
    assert _sides(row) == [COUNTERPART, AGENT, COUNTERPART, AGENT, COUNTERPART]


def card_sent(result):
    return result["ok"]


def test_the_calls_the_agent_reports_ride_its_turn_in_the_order_it_made_them(tmp_path):
    """Each call the agent's reply reports rides the response it came with,
    in the order the agent made them, as it was reported: the tool it names,
    what it was sent, what came back or the error it reported. The run counts
    them by the channel they came by and those naming no declared tool, and
    names the declared tools no episode called."""
    tools = {"send_card": {"description": "Sends a card.",
                           "arguments": {"type": "object",
                                         "properties": {"card": {"type": "string"}}},
                           "result": {"type": "object",
                                      "properties": {"ok": {"type": "boolean"}}},
                           "succeeded_when": card_sent},
             "close_card": {"description": "Closes a card.", "arguments": {"type": "object"},
                            "result": {"type": "object"}}}
    agent = _Agent([("Sent.", [
        {"name": "send_card", "arguments": {"card": "a"}, "result": {"ok": True}},
        {"name": "send_card", "arguments": {"card": 7}, "result": {"ok": True}},
        {"name": "send_card", "arguments": {"card": "b"}, "error": "the card service is down"},
        {"name": "transfer_money", "arguments": {}, "result": {}}])], ended_after=1)
    result = _play(tmp_path, agent, package=_package(name="calling", tools=tools))

    [_, turn] = result["episodes"][0]["turns"]
    assert turn["calls"] == [
        {"name": "send_card", "arguments": {"card": "a"}, "result": {"ok": True},
         "error": None, "via": "reply"},
        {"name": "send_card", "arguments": {"card": 7}, "result": {"ok": True},
         "error": None, "via": "reply"},
        {"name": "send_card", "arguments": {"card": "b"}, "result": None,
         "error": "the card service is down", "via": "reply"},
        {"name": "transfer_money", "arguments": {}, "result": {}, "error": None,
         "via": "reply"}]
    assert result["summary"]["agent"]["calls"] == {
        "declared_tools": ["send_card", "close_card"], "reported": 4,
        "by_channel": {"reply": 4}, "in_spans_without_arguments_or_results": 0,
        "spans_outside_any_turn": 0, "spans_after_their_episode": 0,
        "naming_no_declared_tool": 1, "declared_tools_never_called": ["close_card"]}


def test_an_agent_that_declares_no_tools_keeps_no_calls(tmp_path):
    result = _play(tmp_path, _Agent(["Hello."], ended_after=1),
                   package=_package(name="talking", tools={}))
    [_, turn] = result["episodes"][0]["turns"]
    assert turn["calls"] == []
    assert "calls" not in result["summary"]["agent"]


# -- an episode played again ----------------------------------------------------------------


def test_a_failed_turn_reaches_neither_side_and_an_attempt_played_again_starts_afresh(
        tmp_path):
    agent = _Agent(["Agent message 1", "Agent message 2"])
    model = _Model([_says("Hi.")] + ["not valid json"] * DEFAULT_COUNTERPART_ATTEMPTS
                   + [_says("Where is my order?"), _STOP])
    result = _play(tmp_path, agent, model, max_turns=3)

    [row] = result["episodes"]
    assert [(turn["sender"], turn["text"]) for turn in row["turns"]] == [
        (COUNTERPART, "Where is my order?"), (AGENT, "Agent message 2"), (COUNTERPART, None)]
    # The attempt played again starts from nothing.
    assert agent.asked[1]["messages"] == [{"sender": SIMULATED_USER,
                                           "text": "Where is my order?"}]
    [failed] = row["failed_attempts"]
    assert failed["session_id"] == agent.asked[0]["session_id"] != row["session_id"]
    summary = result["summary"]
    assert (summary["episodes_attempted_again"], summary["extra_attempts"],
            summary["failed_to_run"]) == (1, 1, 0)
    assert [(one["unit_id"], one["status"]) for one in _call_log(tmp_path, AGENT_STAGE)] == [
        ("episode_001__attempt_1:agent:turn:2", "accepted"),
        ("episode_001__attempt_2:agent:turn:2", "accepted")]


def test_an_episode_that_fails_to_run_on_every_attempt_is_written_down_and_the_run_finishes(
        tmp_path):
    """An episode the run never obtained is written down, not fatal: kept in
    failed_to_run.jsonl with every attempt's error, charged to Evenwhen, and
    no row is made up for it. The other episode in the plan is still played,
    with no check of the connection: the agent was never at fault."""
    model = _Model(["not valid json"] * (DEFAULT_COUNTERPART_ATTEMPTS * MAX_ATTEMPTS) + [_says("Hi."), _STOP])
    checked: list[int] = []
    result = _play(tmp_path, _Agent(["Hello."]), model,
                   rows=[planned_row(), planned_row(episode="episode_002")],
                   reach=lambda: checked.append(1) or "")
    run = tmp_path / "run"
    [failed] = list(read_jsonl(run / run_artifacts.FAILED_TO_RUN))
    assert set(failed) == {"schema", "episode", "scenario", "attempts", "reason"}
    assert (failed["schema"], failed["episode"], failed["scenario"]) == (
        FAILED_TO_RUN_SCHEMA, "episode_001", "inline_scenario")
    assert [one["attempt"] for one in failed["attempts"]] == [1, 2]
    assert [one["charged_to"] for one in failed["attempts"]] == [ATTRIBUTED_TO_EVENWHEN] * 2
    assert len({one["session_id"] for one in failed["attempts"]}) == 2
    assert checked == []
    assert [one["episode"] for one in result["episodes"]] == ["episode_002"]
    assert (result["summary"]["failed_to_run"], result["summary"]["episodes"]) == (1, 2)
    assert not (run / f"{run_artifacts.EPISODES}.staged").exists()


def test_a_run_where_every_episode_ran_still_writes_an_empty_failed_to_run(tmp_path):
    result = _play(tmp_path, _Agent(["Answered"], ended_after=1))
    assert (tmp_path / "run" / run_artifacts.FAILED_TO_RUN).read_text() == ""
    assert result["summary"]["failed_to_run"] == 0


def test_is_insufficient_balance_detects_402_and_429_quota():
    from evenwhen.core.provider_errors import is_insufficient_balance as f
    assert f(RuntimeError("HTTP 402 insufficient balance"))
    assert f(RuntimeError("Error code: 402 - insufficient_balance"))
    assert f(RuntimeError("HTTP 429: insufficient_quota - you exceeded your quota"))
    # Any 402 is Payment Required, whatever the provider's words.
    assert f(RuntimeError('LLM provider HTTP 402: {"error":{"message":"Insufficient credits."}}'))
    assert f(RuntimeError("LLM provider HTTP 402: This request requires more credits"))
    assert not f(RuntimeError("HTTP 429 rate_limit_exceeded: slow down"))
    assert not f(RuntimeError("HTTP 500 internal server error"))


def test_a_balance_abort_leaves_the_episodes_partial(tmp_path):
    """A model provider that ran out of balance stops the run, and the stream
    stays partial, so no later stage reads an unfinished run as complete."""
    from evenwhen.core.provider_errors import InsufficientBalanceError

    class _Exhausted(_Model):
        def complete_with_metadata(self, prompt, *, system, session=None, cached_prefix=0):
            raise RuntimeError("HTTP 402 insufficient balance")

    with pytest.raises(InsufficientBalanceError):
        _play(tmp_path, _Agent([]), _Exhausted())
    run = tmp_path / "run"
    assert not (run / run_artifacts.EPISODES).exists()
    assert (run / f"{run_artifacts.EPISODES}.staged").exists()
    assert not (run / run_artifacts.FAILED_TO_RUN).exists()
    assert not (run / run_artifacts.EPISODES_SUMMARY).exists()


@pytest.mark.parametrize("status, stopped", [
    (402, "InsufficientBalanceError"), (401, "ProviderRefusedError"),
    (403, "ProviderRefusedError")])
def test_a_provider_that_refuses_the_counterparts_call_stops_the_run_at_once(
        tmp_path, capsys, status, stopped):
    """A refusal, here carried in a body the gateway answered 200 with, is
    met once: no draw again, no second attempt, no further account, and no
    note of the tools no episode called."""
    from evenwhen.core.provider_errors import ProviderRefusedError, ProviderStatusError

    loaded = load(ORDER_DESK)
    accounts = []

    def create_account(session_id, seed):
        accounts.append(session_id)
        return loaded.environment.create_account(session_id, seed)

    package = with_code(_package(), create_account=create_account,
                        reader=loaded.environment.reader)
    refusal = ProviderStatusError(f'LLM provider HTTP 200 carrying error {status}: '
                                  f'{{"error":{{"message":"Refused.","code":{status}}}}}', status)
    model = _Model([refusal, _says("Hi."), _STOP])
    rows = [planned_row(episode=f"episode_{at}", number=at) for at in (1, 2)]
    with pytest.raises(ProviderRefusedError) as raised:
        _play(tmp_path, _Agent([]), model, package=package, rows=rows)
    assert type(raised.value).__name__ == stopped
    assert str(raised.value).startswith("the run stopped: the model provider refused the "
                                        "simulated user's model call")
    assert len(model.prompts) == 1 and len(accounts) == 1
    assert "never called" not in capsys.readouterr().err


def test_no_note_of_tools_never_called_where_no_episode_was_played(tmp_path, capsys):
    model = _Model([_says("Hi.")] + [RuntimeError("the model is down")] * 8)
    _play(tmp_path, _Agent(["Hello."] * 4), model, max_turns=4)
    said = capsys.readouterr().err
    assert "failed to run" in said
    assert "never called" not in said


# -- what the counterpart's model is shown --------------------------------------------------


def test_the_model_is_shown_every_message_of_the_conversation(tmp_path):
    model = _Model([_says("Hi, I'd like a refund."), _says("For W4400."), _STOP])
    _play(tmp_path, _Agent(["Hello, this is the refunds desk. Which order is it for?",
                            "Thank you."]), model)
    last = model.prompts[-1]
    for said in ("Hi, I'd like a refund.", "Hello, this is the refunds desk.", "For W4400.",
                 "Thank you."):
        assert said in last


def test_every_model_call_carries_its_prompt_version(tmp_path):
    _play(tmp_path, _Agent(["Hi."]), _Model([_says("Hello."), _STOP]))
    logged = _call_log(tmp_path, COUNTERPART_STAGE)
    assert len(logged) == 2
    assert {one["template_version"] for one in logged} == {MODEL_PROMPT_VERSION}
    assert MODEL_PROMPT_VERSION == "evenwhen.prompt.counterpart.v7"


def test_each_call_of_the_counterparts_model_logs_its_system_and_its_user_message(tmp_path):
    """The framing travels in the system message, the same on every turn, and
    the log keeps what the model was shown whole: both messages, apart."""
    model = _Model([_says("Hello."), _STOP])
    _play(tmp_path, _Agent(["Hi."]), model)
    logged = [json.loads(one["prompt"]) for one in _call_log(tmp_path, COUNTERPART_STAGE)]
    assert [set(one) for one in logged] == [{"system", "user"}] * 2
    assert [one["system"] for one in logged] == model.systems == [system_message()] * 2
    assert [one["user"] for one in logged] == model.prompts


def test_the_model_is_shown_its_brief_and_what_it_is_given_and_nothing_else(tmp_path):
    """The counterpart sees its brief's text and the things it gives it, and
    the conversation: never the scenario's name, the episode's, the tools or
    the requirements."""
    told = ("A chat with a programme desk. Ada is here about the MBA programme, and asks "
            "for the RN requirement to be waived.")
    package = _package(name="waiver", scenarios=[inline_scenario(
        name="asks_for_a_waiver", brief=told, given={"your application": {"id": "APP-7"}})])
    model = _Model([_says("hi"), _STOP])
    _play(tmp_path, _Agent(["hello?"]), model, package=package,
          rows=[planned_row(episode="episode_q7", scenario="asks_for_a_waiver")])
    assert len(model.prompts) == 2
    for prompt in model.prompts:
        assert prompt.count(told) == 1
        assert '"your application":\nid:  APP-7' in prompt
        for unseen in ("asks_for_a_waiver", "episode_q7", "send_card",
                       *(one.name for one in package.requirements),
                       *(one.statement for one in package.requirements)):
            assert unseen not in prompt


# -- the runner's own enumerations and boundaries --------------------------------------------


def test_non_failure_stop_reasons_matches_the_runners_own_endings():
    # Declared once — pinned against the endings a text conversation assigns, and those
    # a spoken episode's turns return, so a new stop reason cannot leave the
    # enumeration out of step with the code.
    import inspect

    from evenwhen import episodes as episodes_mod
    from evenwhen.episodes import one_episode as one_episode_mod
    from evenwhen.episodes import spoken as spoken_mod

    code = inspect.getsource(one_episode_mod._Conversation)
    endings = set()
    for names, values in re.findall(r"^\s*([\w, ]*stop_reason[\w, ]*) = ([\w, ]+)$", code,
                                    re.MULTILINE):
        at = [name.strip() for name in names.split(",")].index("stop_reason")
        endings.add(getattr(one_episode_mod, values.split(",")[at].strip()))
    endings |= {getattr(spoken_mod, name) for name in re.findall(
        r"return ([A-Z_]+), ", inspect.getsource(spoken_mod._Playing.through))}
    assert endings == {*episodes_mod.NON_FAILURE_STOP_REASONS, episodes_mod.FAILED_STOP,
                       episodes_mod.SNAPSHOT_FAILED}
    assert episodes_mod.NON_FAILURE_STOP_REASONS == ("done", "repeated", "turn_limit",
                                                      "silence", "hung_up", "time_limit")


def test_a_failure_is_charged_to_the_agent_to_evenwhen_or_to_the_operators_systems():
    assert (ATTRIBUTED_TO_THE_AGENT, ATTRIBUTED_TO_EVENWHEN,
            ATTRIBUTED_TO_THE_OPERATORS_SYSTEMS) == (
        "the agent", "Evenwhen", "the operator's systems")


def test_the_runner_uses_the_one_definition_of_each_shared_name():
    from evenwhen.core import contracts, provider_errors
    from evenwhen.episodes import model_simulated_user
    from evenwhen.episodes import one_episode as one_episode_mod
    from evenwhen.episodes import runner as runner_mod

    assert contracts.EPISODE_SCHEMA is one_episode_mod.EPISODE_SCHEMA
    assert contracts.FAILED_TO_RUN_SCHEMA is runner_mod.FAILED_TO_RUN_SCHEMA
    assert (provider_errors.InsufficientBalanceError
            is model_simulated_user.InsufficientBalanceError)


def test_a_reply_whose_call_holds_what_json_cannot_carry_fails_the_agents_turn(tmp_path):
    """The agent answers for its own reply: a call holding a date object
    fails that turn, charged to the agent, and the run goes on."""
    from datetime import date

    agent = _Agent([("Sent.", [{"name": "send_card", "arguments": {"on": date(2026, 5, 1)},
                                "result": {"ok": True}}])])
    result = _play(tmp_path, agent, package=_package(name="calling"))
    [_, turn] = result["episodes"][0]["turns"]
    assert (turn["status"], turn["charged_to"]) == ("failed", ATTRIBUTED_TO_THE_AGENT)
    assert "call 1 of the Reply has values JSON can't represent" in turn["reason"]


class _Unreadable(Exception):
    def __str__(self):
        raise RuntimeError("no message")


def _raising(error):
    def reply(*_):
        raise error
    return reply


@pytest.mark.parametrize("agent, why, status", [
    (lambda *_: Reply(text="Done \ud83d"), "the Reply's text has values JSON can't represent",
     "rejected"),
    (lambda *_: Reply(text="Done.", instructions="Be kind \udc00"),
     "the Reply's instructions have values JSON can't represent", "rejected"),
    (lambda *_: Reply(text="Sent.", calls=[{"name": "send_card", "arguments": {1: "a", "b": 2}}]),
     "call 1 of the Reply has values JSON can't represent", "rejected"),
    (lambda *_: Reply(text="Sent.", calls=[{"name": "send_card", "arguments": {("a", 1): 2}}]),
     "call 1 of the Reply has values JSON can't represent", "rejected"),
    (lambda *_: Reply(text="Sent.", calls=[{"name": "send_card",
                                             "result": {"avg": float("nan")}}]),
     "call 1 of the Reply has values JSON can't represent", "rejected"),
    (lambda *_: Reply(text="Sent.", calls=[{"name": "send\ud83d"}]),
     "call 1 of the Reply has values JSON can't represent", "rejected"),
    (lambda *_: Reply(text="Sent.", calls=[{"name": "send_card", 1: "x", "z": 2}]),
     "call 1 of the Reply has extra fields ['z', 1]", "rejected"),
    (lambda *_: Reply(text="Sent.", calls=[{"name": "send_card", "bogus\ud83d": 1}]),
     "call 1 of the Reply has extra fields ['bogus\\ud83d']", "rejected"),
    (_raising(ValueError("bad \ud83d")), "reply raised ValueError: bad \\ud83d", "error"),
    (_raising(_Unreadable()), "reply raised _Unreadable: (its message cannot be read)",
     "error"),
])
def test_a_reply_holding_what_json_cannot_write_fails_the_agents_turn_and_the_run_goes_on(
        tmp_path, agent, why, status):
    """Text with a lone surrogate, keys JSON cannot write or sort, a number
    that is not finite, and an exception whose message holds a lone surrogate
    or cannot be read each fail the agent's turn, charged to it; the run
    writes its evidence whole, and a reader takes every row."""
    result = _play(tmp_path, agent, package=_package(name="calling"))
    [row] = result["episodes"]
    [_, turn] = row["turns"]
    assert (turn["status"], turn["charged_to"]) == ("failed", ATTRIBUTED_TO_THE_AGENT)
    assert turn["reason"].startswith(why)
    assert (row["status"], row["stopped_by"]) == ("failed", AGENT)
    [kept] = read_jsonl(tmp_path / "run" / run_artifacts.EPISODES)
    assert kept["turns"][1]["reason"] == turn["reason"]
    assert kept["turns"][1] == turn
    [logged] = _call_log(tmp_path, AGENT_STAGE)
    assert (logged["status"], logged["reason"]) == (status, turn["reason"])


def _accounts_made_as(package, made):
    """``package`` with each account a mapping ``made(session)`` gives, its
    ``session`` the order desk's own account, which its snapshot reads."""
    environment = package.environment

    def create_account(session_id, seed):
        return {**made(session_id), "session": environment.create_account(session_id, seed)}

    return with_code(package, create_account=create_account,
                     reader=lambda account: environment.reader(account["session"]))


def _failed_to_run(tmp_path):
    [failed] = list(read_jsonl(tmp_path / "run" / run_artifacts.FAILED_TO_RUN))
    return [one["reason"] for one in failed["attempts"]]


def test_an_account_holding_what_json_cannot_carry_fails_the_attempt_naming_its_key(tmp_path):
    """An account ``create_account`` returns holding a value JSON cannot
    carry fails the attempt on the operator's systems, as a
    ``create_account`` that raises does, and the failure names the key that
    holds it."""
    package = _accounts_made_as(_package(), lambda session: {"balance": float("nan")})
    result = _play(tmp_path, _Agent(["Hello."]), package=package)
    assert result["episodes"] == []
    reasons = _failed_to_run(tmp_path)
    assert len(reasons) == MAX_ATTEMPTS
    assert all(one.startswith("create_account returned an account where 'balance' has values JSON "
                              "can't represent: ") for one in reasons)


def test_an_account_a_scenarios_body_leaves_holding_what_json_cannot_carry_fails_the_attempt(
        tmp_path):
    """The account as the scenario's body leaves it is the one the episode
    keeps: a value JSON cannot carry put on it fails the attempt, naming its
    key, and nothing of the episode is kept."""
    def body(account):
        account["opened"] = {1, 2}
        brief(INLINE_BRIEF, {})

    package = with_code(_accounts_made_as(_package(), lambda session: {}),
                        scenarios=(Scenario("inline_scenario", "A set.", body),))
    agent = _Agent(["Hello."])
    result = _play(tmp_path, agent, package=package)
    assert result["episodes"] == [] and agent.asked == []
    reasons = _failed_to_run(tmp_path)
    assert len(reasons) == MAX_ATTEMPTS
    assert all(one.startswith("the scenario's body left an account where 'opened' has values JSON "
                              "can't represent: ") for one in reasons)


def test_an_episode_keeps_its_account_as_the_scenarios_body_left_it(tmp_path):
    def body(account):
        account["order"] = "W4400"
        brief(INLINE_BRIEF, {})

    package = with_code(_accounts_made_as(_package(), lambda session: {"tier": ("gold",)}),
                        scenarios=(Scenario("inline_scenario", "An order.", body),))
    [row] = _play(tmp_path, _Agent(["Hello."], ended_after=1), package=package)["episodes"]
    assert row["account"] == {"tier": ["gold"], "session": row["session_id"], "order": "W4400"}


def test_large_records_are_noted_once_after_the_first_conversation(tmp_path, capsys):
    loaded = _package()

    def reader(account):
        state = loaded.environment.reader(account)
        return {**state, "customer": {**state["customer"], "name": "x" * 30_000}}

    package = with_code(loaded, create_account=loaded.environment.create_account,
                        reader=reader)
    agent = _Agent(["Noted."] * 2, ended_after=1)
    _play(tmp_path, agent, _Model([_says("Hi.")] * 2), package=package, rows=_three()[:2])
    said = [line for line in capsys.readouterr().err.splitlines() if "came to" in line]
    assert said == ["note: the records read on the first conversation came to 30 kB. Records go "
                    "into the judge's prompts, one prompt for each rule, so large records make "
                    "every rule judged cost more. Return only what the rules read."]


def test_records_of_an_ordinary_size_get_no_note(tmp_path, capsys):
    agent = _Agent(["Noted."], ended_after=1)
    _play(tmp_path, agent, _Model([_says("Hi.")]))
    assert "go into the judge's prompts" not in capsys.readouterr().err
