"""The channels the agent's calls and its instructions reach a run by: the
spans it exports to the receiver a run listens on, attached to a turn by that
turn's trace, and the reply itself, which a turn's spans never override."""
from __future__ import annotations

import json
import socket
import threading
import time
import urllib.request

from conftest import inline_package, planned_row, write_planned
from evenwhen.authoring import Reply
from evenwhen.cli.printed import PRINTED
from evenwhen.core.completion import ProviderCompletion
from evenwhen.core.contracts import ATTRIBUTED_TO_THE_AGENT
from evenwhen.core.data import read_jsonl
from evenwhen.episodes.model_simulated_user import ModelSimulatedUser
from evenwhen.episodes.receiver import Receiver
from evenwhen.episodes.runner import play_episodes
from evenwhen.episodes.settings import Players, PlayingLimits, Spans
from evenwhen.episodes.sources import AgentSource
from evenwhen.episodes.traces import trace_id_of
from evenwhen.runs import artifacts as run_artifacts
from otlp_payloads import (
    gen_ai_model_call,
    gen_ai_tool,
    openinference_model_call,
    openinference_tool,
    protobuf,
    request,
    tool_span,
)


def cancel_order_succeeded(result):
    return result["status"] == "cancelled"


TOOLS = {"cancel_order": {
    "description": "Cancels an order.",
    "arguments": {"type": "object", "properties": {"order_id": {"type": "string"}}},
    "result": {"type": "object", "properties": {"status": {"type": "string"}}},
    "succeeded_when": cancel_order_succeeded}}

CANCELS = {"order_id": "O-1"}
CANCELLED = {"status": "cancelled"}


def says(message: str) -> str:
    """A draw of the counterpart's model that says ``message``."""
    return json.dumps({"next": "continue", "message": message})


ASKS_TO_CANCEL = (says("Please cancel O-1."),)


class QueuedModel:
    """The counterpart's model, saying each of ``draws`` in turn."""

    model = "queued"

    def __init__(self, draws=ASKS_TO_CANCEL) -> None:
        self.draws = list(draws)

    def complete_with_metadata(self, prompt, *, system, session=None, cached_prefix=0):
        return ProviderCompletion(output=self.draws.pop(0), model=self.model)

    def to_run_parameters(self) -> dict:
        return {"provider": "queued", "model": self.model}


def _free_port() -> int:
    with socket.socket() as bound:
        bound.bind(("127.0.0.1", 0))
        return bound.getsockname()[1]


class _Exporting:
    """An agent that answers each turn and exports the spans ``spans_for``
    makes of the turn's trace id to ``port``, as an OpenTelemetry exporter
    would, in protobuf, or in OTLP's JSON form where ``in_json``, under a
    resource whose attributes are ``resource``; its reply reports
    ``reported`` and ``told``."""

    def __init__(self, port, spans_for, reported=(), told="", in_json=False, resource=None):
        self.port, self.spans_for, self.reported = port, spans_for, list(reported)
        self.told, self.in_json, self.resource = told, in_json, resource
        self.traces: list[str] = []

    def __call__(self, messages, session_id, account, traceparent):
        trace = trace_id_of(traceparent)
        self.traces.append(trace)
        spans = self.spans_for(trace)
        if spans:
            body, kind = ((json.dumps(request(spans, self.resource)).encode(), "application/json")
                          if self.in_json else (protobuf(spans, self.resource),
                                                "application/x-protobuf"))
            sent = urllib.request.Request(
                f"http://127.0.0.1:{self.port}/v1/traces", data=body,
                headers={"Content-Type": kind}, method="POST")
            urllib.request.urlopen(sent, timeout=5).close()
        return Reply(text="Done.", calls=self.reported, done=True, instructions=self.told)


def _play(tmp_path, reply, *, port=None, wait=1.0, max_turns=2, model=None, episodes=1):
    package = inline_package(name="exporting", tools=TOOLS)
    out = tmp_path / "run"
    plan = write_planned(out / run_artifacts.PLANNED_EPISODES,
                         [planned_row(episode=f"episode_{n:03d}", number=n)
                          for n in range(1, episodes + 1)])
    receiver = Receiver(port, wait_seconds=wait).start() if port is not None else None
    try:
        return play_episodes(observer=PRINTED, package=package, planned_path=plan, run_dir=out,
                             players=Players(AgentSource(reply, agent_version="desk-v1"),
                                             ModelSimulatedUser(model or QueuedModel())),
                             limits=PlayingLimits(max_turns=max_turns, max_parallelism=1),
                             spans=Spans(receiver))
    finally:
        if receiver is not None:
            receiver.stop()


def _turn(result):
    [episode] = result["episodes"]
    [_, turn] = episode["turns"]
    return turn


def _calls(result):
    return _turn(result)["calls"]


def _instructed(trace, text, start):
    """A model call's span under the GenAI conventions, carrying ``text`` as
    its system instructions."""
    return tool_span(trace_id=trace, name="chat desk-model", start=start, attributes={
        "gen_ai.operation.name": "chat",
        "gen_ai.system_instructions": json.dumps([{"type": "text", "content": text}])})


def test_spans_the_agent_exports_to_the_run_become_the_calls_of_the_turn_they_trace(
        tmp_path, capsys):
    port = _free_port()
    agent = _Exporting(port, lambda trace: [
        gen_ai_tool(trace_id=trace, tool="cancel_order", arguments=CANCELS,
                    result=CANCELLED, start=2),
        openinference_tool(trace_id=trace, tool="look_up_order", start=1),
        gen_ai_tool(trace_id="0" * 32, tool="cancel_order", start=3)])
    result = _play(tmp_path, agent, port=port)
    looked, cancelled = _calls(result)
    assert cancelled == {"name": "cancel_order", "arguments": CANCELS, "result": CANCELLED,
                         "error": None, "via": "otel"}
    # A lookup is a call like any other, kept by the name it gives.
    assert looked["name"] == "look_up_order" and looked["via"] == "otel"
    calls = result["summary"]["agent"]["calls"]
    assert (calls["by_channel"], calls["naming_no_declared_tool"]) == ({"otel": 2}, 1)
    # The span under a trace no turn was sent under is counted, not attached.
    assert result["summary"]["agent"]["calls"]["spans_outside_any_turn"] == 1
    # The turn's own spans arrived, so the agent joins its trace, and the run says the
    # other span is most likely of a request no turn made.
    err = capsys.readouterr().err
    assert ("note: discarded 1 span that arrived under a trace no turn was sent under. The "
            "agent's other spans did arrive under the traceparent each turn carried, so it joins "
            "that trace, and these are most likely spans of requests no turn made, such as the "
            "package's set-up and snapshot calls") in err
    assert "isn't joining the trace" not in err


def test_the_model_calls_a_turns_spans_record_are_kept_on_it(tmp_path):
    port = _free_port()
    agent = _Exporting(port, lambda trace: [
        openinference_model_call(trace_id=trace, start=2, model_name="desk-model",
                                 token_count_prompt=300, token_count_completion=20),
        gen_ai_model_call(trace_id=trace, start=1, request_model="desk-model",
                          usage_input_tokens=200, usage_output_tokens=10),
        gen_ai_model_call(trace_id="0" * 32, request_model="desk-model")])
    assert _turn(_play(tmp_path, agent, port=port))["model_calls"] == [
        {"model": "desk-model", "input_tokens": 200, "output_tokens": 10},
        {"model": "desk-model", "input_tokens": 300, "output_tokens": 20}]


DESK = {"service.name": "order-desk", "service.version": "2.4.1"}


def test_a_turn_keeps_how_many_of_its_spans_arrived_and_the_services_they_came_from(
        tmp_path):
    port = _free_port()
    agent = _Exporting(port, lambda trace: [
        gen_ai_model_call(trace_id=trace, start=1, request_model="desk-model"),
        gen_ai_tool(trace_id=trace, tool="cancel_order", start=2)], resource=DESK)
    turn = _turn(_play(tmp_path, agent, port=port))
    assert (turn["spans"], turn["services"]) == (2, [{"name": "order-desk",
                                                      "version": "2.4.1"}])
    unheard = _turn(_play(tmp_path / "unheard", _Exporting(port, lambda trace: [])))
    assert (unheard["spans"], unheard["services"]) == (0, [])


def test_a_turn_keeps_the_marks_a_mutants_spans_carry_and_a_turn_without_one_has_none(
        tmp_path):
    port = _free_port()
    agent = _Exporting(port, lambda trace: [
        gen_ai_tool(trace_id=trace, tool="cancel_order", start=1),
        tool_span(trace_id=trace, name="changed code", start=2,
                  attributes={"evenwhen.fault_ran": ["cancels_only_once_confirmed"]})])
    assert _turn(_play(tmp_path, agent, port=port))["fault_ran"] == [
        ["cancels_only_once_confirmed"]]
    unmarked = _Exporting(port, lambda trace: [gen_ai_tool(trace_id=trace, tool="cancel_order")])
    assert "fault_ran" not in _turn(_play(tmp_path / "unmarked", unmarked, port=port))


def _said_once_played(tmp_path, capsys, spans_for, resource=None):
    """What a run of two episodes says on stderr of the system it played,
    the agent exporting the spans ``spans_for`` makes under ``resource``."""
    port = _free_port()
    _play(tmp_path, _Exporting(port, spans_for, resource=resource), port=port, episodes=2,
          model=QueuedModel([says("Please cancel O-1.")] * 2))
    said = [line for line in capsys.readouterr().err.splitlines()
            if "on the first conversation played" in line]
    assert len(said) == 1, "said once, when the first conversation played ends"
    return said[0]


def test_once_its_first_episode_ends_a_run_says_which_system_it_plays(tmp_path, capsys):
    said = _said_once_played(tmp_path, capsys, lambda trace: [
        gen_ai_model_call(trace_id=trace, start=1, request_model="desk-model"),
        gen_ai_model_call(trace_id=trace, start=2, response_model="desk-model-mini")],
        resource=DESK)
    assert said == (
        "note: on the first conversation played, the system under test, as the agent's spans "
        "report it: the models desk-model and desk-model-mini, from the service order-desk at "
        "version 2.4.1. If that isn't the system you meant to test, stop the run now, before you "
        "pay for the rest.")


def test_a_run_whose_first_episode_names_no_model_warns_and_says_why(tmp_path, capsys):
    unheard = _said_once_played(tmp_path / "unheard", capsys, lambda trace: [])
    assert unheard.startswith(
        "warning: on the first conversation played, which models the agent used isn't known: no "
        "span from the agent's turns reached the run. If that isn't the system you meant")
    tools_only = _said_once_played(tmp_path / "tools", capsys, lambda trace: [
        gen_ai_tool(trace_id=trace, tool="cancel_order")], resource=DESK)
    assert tools_only.startswith(
        "warning: on the first conversation played, which models the agent used isn't known: the "
        "agent's turns sent 1 span, and none records a model call; its spans came from the "
        "service order-desk at version 2.4.1.")


def test_an_agent_that_reports_its_calls_in_its_reply_and_exports_no_spans_is_noted(
        tmp_path, capsys):
    """No span reaching the run is the setup of an agent whose reply reports
    its calls: the run notes that which models it used is not known, since
    it exported no spans, and what records it, and does not tell the
    operator to stop it."""
    port = _free_port()
    reported = [{"name": "cancel_order", "arguments": CANCELS, "result": CANCELLED}]
    _play(tmp_path, _Exporting(port, lambda trace: [], reported=reported), port=port,
          episodes=2, model=QueuedModel([says("Please cancel O-1.")] * 2))
    [said] = [line for line in capsys.readouterr().err.splitlines()
              if "on the first conversation played" in line]
    assert said == ("note: on the first conversation played, which models the agent used isn't "
                    "known: the agent exported no spans, and `--agent-version` records what you "
                    "say it runs.")


def test_a_turn_no_span_records_a_model_call_of_holds_none(tmp_path):
    port = _free_port()
    agent = _Exporting(port, lambda trace: [gen_ai_tool(trace_id=trace, tool="cancel_order")])
    assert _turn(_play(tmp_path, agent, port=port))["model_calls"] == []
    assert _turn(_play(tmp_path / "unheard", _Exporting(port, lambda trace: [])))[
        "model_calls"] == []


def test_a_count_a_span_gives_that_is_not_finite_is_not_known(tmp_path):
    port = _free_port()
    agent = _Exporting(port, lambda trace: [
        gen_ai_model_call(trace_id=trace, start=1, request_model="desk-model",
                          usage_input_tokens=float("nan"), usage_output_tokens=10),
        openinference_model_call(trace_id=trace, start=2, model_name="desk-model",
                                 token_count_prompt=float("inf"))])
    assert _turn(_play(tmp_path, agent, port=port))["model_calls"] == [
        {"model": "desk-model", "output_tokens": 10}, {"model": "desk-model"}]


def _refused_by_its_spans(tmp_path, agent, port, given):
    """The episode the spans of ``agent`` failed: its turn charged to the
    agent, the reason naming what the spans ``given``, and every row of the
    run's episodes readable."""
    result = _play(tmp_path, agent, port=port)
    [episode] = result["episodes"]
    turn = _turn(result)
    assert (turn["status"], turn["charged_to"]) == ("failed", ATTRIBUTED_TO_THE_AGENT)
    assert turn["reason"].startswith(f"the {given} from its spans have values JSON can't represent")
    assert (episode["status"], episode["stop_reason"], episode["stopped_by"]) == (
        "failed", "failed", "agent")
    assert episode["failed_attempts"] == []
    [kept] = read_jsonl(tmp_path / "run" / run_artifacts.EPISODES)
    assert kept["turns"][1]["reason"] == turn["reason"]
    return turn


def test_a_span_holding_a_number_that_is_not_finite_fails_the_agents_turn(tmp_path):
    port = _free_port()
    agent = _Exporting(port, lambda trace: [gen_ai_tool(
        trace_id=trace, tool="cancel_order", arguments=CANCELS,
        result={"avg": float("nan")}, start=1)])
    turn = _refused_by_its_spans(tmp_path, agent, port, "calls")
    assert turn["calls"] == []


def test_a_span_holding_a_lone_surrogate_fails_the_agents_turn(tmp_path):
    port = _free_port()
    agent = _Exporting(port, lambda trace: [_instructed(trace, "Refunds \ud83d", 1)],
                       in_json=True)
    turn = _refused_by_its_spans(tmp_path, agent, port, "instructions")
    assert turn["instructions"] == ""


def test_a_turn_whose_reply_reports_calls_keeps_them_over_its_spans(tmp_path):
    port = _free_port()
    reported = [{"name": "cancel_order", "arguments": CANCELS, "result": CANCELLED}]
    agent = _Exporting(port, lambda trace: [gen_ai_tool(
        trace_id=trace, tool="cancel_order", arguments={"order_id": "O-9"},
        result=CANCELLED)], reported=reported)
    (call,) = _calls(_play(tmp_path, agent, port=port))
    assert (call["arguments"], call["via"]) == (CANCELS, "reply")


def test_the_instructions_a_turns_spans_carry_are_its_own(tmp_path):
    port = _free_port()
    agent = _Exporting(port, lambda trace: [
        _instructed(trace, "Refunds take five days.", 1),
        _instructed(trace, "The clock reads 09:30.", 3),
        _instructed(trace, "Refunds take five days.", 4),
        _instructed("0" * 32, "Another turn's.", 2)])
    turn = _turn(_play(tmp_path, agent, port=port))
    assert turn["instructions"] == "Refunds take five days.\n\nThe clock reads 09:30."
    assert turn["tools"] == []


def test_the_tools_a_turns_spans_carry_are_kept_apart_from_its_instructions(tmp_path):
    """The tools the agent was given stand on the turn apart from the
    operator's words, each by its name and description, in the order its
    spans gave them."""
    port = _free_port()
    defined = [{"type": "function", "name": "look_up_order", "description": "Looks one up."},
               {"type": "function", "name": "cancel_order"}]

    agent = _Exporting(port, lambda trace: [tool_span(
        trace_id=trace, name="chat desk-model", start=1, attributes={
            "gen_ai.operation.name": "chat",
            "gen_ai.system_instructions": "Refunds take five days.",
            "gen_ai.tool.definitions": json.dumps(defined)})])
    turn = _turn(_play(tmp_path, agent, port=port))
    assert turn["instructions"] == "Refunds take five days."
    assert [(one["name"], one["description"]) for one in turn["tools"]] == [
        ("look_up_order", "Looks one up."), ("cancel_order", "")]


def test_a_turn_whose_reply_reports_instructions_keeps_them_over_its_spans(tmp_path):
    port = _free_port()
    agent = _Exporting(port, lambda trace: [_instructed(trace, "From the span.", 1)],
                       told="From the reply.")
    turn = _turn(_play(tmp_path, agent, port=port))
    assert (turn["instructions"], turn["tools"]) == ("From the reply.", [])


def test_a_run_warns_of_calls_whose_spans_carry_no_arguments_or_results(tmp_path, capsys):
    port = _free_port()
    agent = _Exporting(port, lambda trace: [gen_ai_tool(trace_id=trace, tool="cancel_order")])
    result = _play(tmp_path, agent, port=port)
    (call,) = _calls(result)
    assert call["arguments"] is None and call["result"] is None
    assert result["summary"]["agent"]["calls"][
        "in_spans_without_arguments_or_results"] == 1
    err = capsys.readouterr().err
    assert f"listening for the agent's spans at http://127.0.0.1:{port}/v1/traces" in err
    assert "no call reached this run" not in err
    assert "1 call came in spans without arguments or results" in err


def test_an_agent_that_starts_its_own_trace_is_warned_of_and_its_spans_discarded(
        tmp_path, capsys):
    port = _free_port()
    agent = _Exporting(port, lambda trace: [gen_ai_tool(
        trace_id="e" * 32, tool="cancel_order", arguments=CANCELS, result=CANCELLED)])
    result = _play(tmp_path, agent, port=port, wait=0.5)
    assert _calls(result) == []
    calls = result["summary"]["agent"]["calls"]
    assert (calls["reported"], calls["spans_outside_any_turn"]) == (0, 1)
    err = capsys.readouterr().err
    assert ("discarded 1 span that arrived under a trace no turn was sent under: the agent isn't "
            "joining the trace from the traceparent header") in err
    assert "agent.py declares TOOLS, but no tool call reached this run" in err


def test_the_spans_of_an_exporter_that_batches_reach_every_turn(tmp_path):
    """The agent's exporter sends every two seconds, as an SDK's batch
    exporter does: the spans of the last turn arrive in a batch after the
    first, and every turn still takes its own."""
    port = _free_port()
    queued: list[dict] = []
    lock = threading.Lock()
    stop = threading.Event()

    def export():
        while not stop.wait(2):
            with lock:
                batch, queued[:] = list(queued), []
            if batch:
                sent = urllib.request.Request(
                    f"http://127.0.0.1:{port}/v1/traces", data=protobuf(batch),
                    headers={"Content-Type": "application/x-protobuf"}, method="POST")
                urllib.request.urlopen(sent, timeout=5).close()

    class Batching:
        def __call__(self, messages, session_id, account, traceparent):
            with lock:
                queued.append(gen_ai_tool(trace_id=trace_id_of(traceparent), tool="cancel_order",
                                          arguments=CANCELS, result=CANCELLED))
            time.sleep(0.6)
            return Reply(text=f"Done, {len(queued)}.")

    exporter = threading.Thread(target=export, daemon=True)
    exporter.start()
    try:
        result = _play(tmp_path, Batching(), port=port, wait=3, max_turns=8,
                       model=QueuedModel([says(f"Go on, {number}.") for number in range(4)]))
    finally:
        stop.set()
        exporter.join()
    [episode] = result["episodes"]
    agent_turns = [turn for turn in episode["turns"] if turn["sender"] == "agent"]
    assert len(agent_turns) == 4
    assert [len(turn["calls"]) for turn in agent_turns] == [1, 1, 1, 1]
    assert result["summary"]["agent"]["calls"]["spans_after_their_episode"] == 0


def test_spans_outside_a_spoken_call_are_said_against_the_calls_traceparent():
    """On a spoken run, where no call's spans arrived the agent isn't starting the call's spans
    under the websocket's traceparent; where they did, the others are most likely requests no
    call made."""
    from evenwhen.episodes.run_messages import outside_said

    def rows(spans):
        return [{"speech": {"utterances": []}, "turns": [{"sender": "agent", "spans": spans},
                                         {"sender": "counterpart"}]}]

    assert outside_said(3, rows(0)) == (
        "warning: discarded 3 spans that arrived under a trace no call was opened under: the "
        "agent isn't joining the trace from the traceparent header the call's websocket opens "
        "with. Start the call's spans under it, its model calls and tool calls among them, so "
        "they reach the run.")
    said = outside_said(3, rows(5))
    assert said.startswith("note: discarded 3 spans that arrived under a trace no call was "
                           "opened under. The agent's other spans did arrive under the "
                           "traceparent each call carried")
    assert "pass it the call's trace context" in said


class _Overlapping:
    """An agent whose first turn exports a span of its own trace, where it
    ``exports``, and then waits, up to a few seconds, for a second
    conversation to reach it: ``overlapped`` says whether one did."""

    def __init__(self, port, exports):
        self.port, self.exports = port, exports
        self.calls, self.lock = 0, threading.Lock()
        self.second = threading.Event()
        self.overlapped = False

    def __call__(self, messages, session_id, account, traceparent):
        with self.lock:
            self.calls += 1
            first = self.calls == 1
        if not first:
            self.second.set()
            return Reply(text="Done.", done=True)
        if self.exports:
            sent = urllib.request.Request(
                f"http://127.0.0.1:{self.port}/v1/traces",
                data=protobuf([gen_ai_tool(trace_id=trace_id_of(traceparent), tool="look")]),
                headers={"Content-Type": "application/x-protobuf"}, method="POST")
            urllib.request.urlopen(sent, timeout=5).close()
        self.overlapped = self.second.wait(3)
        return Reply(text="Done.", done=True)


def test_the_other_conversations_start_once_a_span_of_the_first_arrives(tmp_path):
    """With the run set to stop where no span reaches it, the second
    conversation starts as soon as a span of the first arrives, while the
    first is still being played; with none, the run stops after the first."""
    for exports in (True, False):
        port = _free_port()
        agent = _Overlapping(port, exports)
        package = inline_package(name="exporting", tools=TOOLS)
        out = tmp_path / f"run_{exports}"
        plan = write_planned(out / run_artifacts.PLANNED_EPISODES,
                             [planned_row(episode=f"episode_{n:03d}", number=n)
                              for n in (1, 2)])
        receiver = Receiver(port, wait_seconds=0.5).start()
        try:
            result = play_episodes(observer=PRINTED,
                package=package, planned_path=plan, run_dir=out,
                players=Players(AgentSource(agent, agent_version="desk-v1"),
                                ModelSimulatedUser(QueuedModel([says("Please cancel O-1.")] * 2))),
                limits=PlayingLimits(max_turns=2, max_parallelism=2),
                spans=Spans(receiver, stop_without=True))
        finally:
            receiver.stop()
        assert agent.overlapped is exports
        assert result["no_spans"] is not exports
        assert len(result["episodes"]) == (2 if exports else 1)
