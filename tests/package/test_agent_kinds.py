"""The packages `init --agent` writes: each kind loads with a scenario for every rule, sends its
server what the server takes, and reads the text and the tool calls out of what it answers. The
answers under `tests/fixtures/agents/` are ones a running server of that kind gave."""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import sys
import threading
import types
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

import lab_command
from evenwhen.package.agent_kinds import AGENT_KINDS
from evenwhen.package.loader import load

ANSWERS = Path(__file__).resolve().parents[1] / "fixtures" / "agents"
SAID = "Here is what I found: it is confirmed. Anything else?"
TWO_TURNS = [{"sender": "simulated_user", "text": "Hello."}, {"sender": "agent", "text": "Hi."},
             {"sender": "simulated_user", "text": "Find me a room."}]


def _init(*args) -> str:
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed):
        assert lab_command.main(["init", *args]) == 0
    return printed.getvalue()


def _agent(tmp_path, kind):
    """The `agent.py` that `init --agent <kind>` writes, imported."""
    _init(str(tmp_path / "shop"), "--agent", kind)
    spec = importlib.util.spec_from_file_location("written_agent", tmp_path / "shop" / "agent.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


@contextlib.contextmanager
def _answering(body: bytes, status: int = 200):
    """A local server that answers every request with ``body``: its address, and the requests it
    was sent, each its path, headers and body."""
    sent = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers["Content-Length"])
            sent.append((self.path, self.headers, self.rfile.read(length).decode()))
            self.send_response(status)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", sent
    finally:
        server.shutdown()
        server.server_close()


def _replied(tmp_path, monkeypatch, kind, body, path=""):
    """What the written `reply` returns on the second turn where the agent answers ``body``, and
    the requests it sent."""
    agent = _agent(tmp_path, kind)
    with _answering(body) as (address, sent):
        monkeypatch.setenv("AGENT_URL", address + path)
        monkeypatch.setenv("AGENT_AUTHORIZATION", "Bearer a-token")
        replied = agent.reply(TWO_TURNS, "a-session", {}, "a-traceparent")
    for _, headers, _ in sent:
        assert headers["Authorization"] == "Bearer a-token"
        assert headers["traceparent"] == "a-traceparent"
    return replied, sent


@pytest.mark.parametrize("kind", sorted(AGENT_KINDS))
def test_the_package_loads_with_a_scenario_for_every_rule(tmp_path, kind):
    _init(str(tmp_path / "shop"), "--agent", kind)
    assert [one.name for one in tmp_path.iterdir()] == ["shop"]
    loaded = load(tmp_path / "shop")
    assert loaded.registration is None
    covered = {rule for scenario in loaded.scenarios for rule in scenario.covers}
    assert covered == {one.name for one in loaded.requirements}


def test_init_agent_without_a_kind_lists_the_kinds():
    assert [line.split(":")[0] for line in _init("--agent").splitlines()[:6]] == list(AGENT_KINDS)


@pytest.mark.parametrize("flags, said", [
    (("--agent", "nothing"), "there is no kind 'nothing'"),
    (("--agent", "http", "--voice"), "--agent is given without --voice and --kit"),
    (("--agent", "http", "--kit", "retail"), "--agent is given without --voice and --kit")])
def test_a_kind_that_is_not_one_and_a_second_package_are_refused(tmp_path, flags, said):
    with pytest.raises(SystemExit, match=said):
        lab_command.main(["init", str(tmp_path / "shop"), *flags])
    assert not (tmp_path / "shop").exists()


def test_http_posts_the_newest_message_under_the_session(tmp_path, monkeypatch):
    replied, [(path, headers, body)] = _replied(
        tmp_path, monkeypatch, "http", json.dumps({"reply": SAID}).encode(), "/chat")
    assert (path, json.loads(body)) == ("/chat", {"message": "Find me a room."})
    assert headers["X-Session-Id"] == "a-session"
    assert (replied.text, list(replied.calls)) == (SAID, [])


def test_agno_posts_a_form_and_reads_the_runs_tools(tmp_path, monkeypatch):
    answer = (ANSWERS / "agno.json").read_bytes()
    replied, [(_, _, body)] = _replied(tmp_path, monkeypatch, "agno", answer)
    assert dict(urllib.parse.parse_qsl(body)) == {
        "message": "Find me a room.", "session_id": "a-session", "stream": "false"}
    assert replied.text == SAID
    assert replied.calls == [{"name": "query_docs_filesystem", "arguments": {"command": "paris"},
                              "result": "unsupported command: 'paris'"}]


def test_agno_reports_a_failed_call_and_refuses_a_run_that_did_not_complete(tmp_path, monkeypatch):
    run = json.loads((ANSWERS / "agno.json").read_text())
    run["tools"][0]["tool_call_error"] = True
    replied, _ = _replied(tmp_path / "one", monkeypatch, "agno", json.dumps(run).encode())
    assert replied.calls[0]["error"] == "unsupported command: 'paris'"
    run["status"] = "ERROR"
    with pytest.raises(RuntimeError, match="the run ended ERROR"):
        _replied(tmp_path / "two", monkeypatch, "agno", json.dumps(run).encode())


def test_langgraph_reads_the_calls_of_the_newest_turn_alone(tmp_path, monkeypatch):
    """The server answers the whole conversation, two turns with a call in each."""
    answer = (ANSWERS / "langgraph.json").read_bytes()
    replied, [(made, _, thread), (ran, _, body)] = _replied(
        tmp_path, monkeypatch, "langgraph", answer)
    assert (made, json.loads(thread)["thread_id"]) == ("/threads", "a-session")
    assert ran == "/threads/a-session/runs/wait"
    assert json.loads(body) == {"assistant_id": "agent", "input": {
        "messages": [{"role": "user", "content": "Find me a room."}]}}
    assert replied.text == SAID
    [call] = replied.calls
    assert (call["name"], call["arguments"]) == ("search_hotels", {"location": "paris"})
    assert "Hilton Basel" in call["result"] and "error" not in call


def test_langgraph_refuses_a_graph_that_failed(tmp_path, monkeypatch):
    failed = json.dumps({"__error__": {"error": "ValueError", "message": "no model"}}).encode()
    with pytest.raises(RuntimeError, match="the graph failed"):
        _replied(tmp_path, monkeypatch, "langgraph", failed)


def test_mastra_sends_the_conversation_and_reads_a_call_that_failed(tmp_path, monkeypatch):
    answer = (ANSWERS / "mastra.json").read_bytes()
    replied, [(_, _, body)] = _replied(tmp_path, monkeypatch, "mastra", answer)
    assert json.loads(body) == {"messages": [
        {"role": "user", "content": "Hello."}, {"role": "assistant", "content": "Hi."},
        {"role": "user", "content": "Find me a room."}]}
    assert replied.text == SAID
    assert replied.calls == [{"name": "getUserBalance", "arguments": {"user": "paris"},
                              "result": "User 'paris' not found",
                              "error": "User 'paris' not found"}]


def test_vercel_ai_reads_the_text_and_a_calls_last_output_from_the_stream(tmp_path, monkeypatch):
    answer = (ANSWERS / "vercel-ai.txt").read_bytes()
    replied, [(_, _, body)] = _replied(tmp_path, monkeypatch, "vercel-ai", answer)
    sent = json.loads(body)
    assert sent["id"] == "a-session"
    assert [(one["role"], one["parts"][0]["text"]) for one in sent["messages"]] == [
        ("user", "Hello."), ("assistant", "Hi."), ("user", "Find me a room.")]
    assert replied.text == SAID
    assert replied.calls == [{"name": "weather", "arguments": {"city": "paris"}, "result": {
        "state": "ready", "temperature": 72, "weather": "cloudy"}}]


def test_vercel_ai_refuses_a_stream_that_reports_an_error(tmp_path, monkeypatch):
    with pytest.raises(RuntimeError, match="reported an error: no model"):
        _replied(tmp_path, monkeypatch, "vercel-ai",
                 b'data: {"type":"error","errorText":"no model"}\n\n')


@pytest.mark.parametrize("kind", sorted(set(AGENT_KINDS) - {"openai-agents"}))
def test_a_refused_request_and_a_missing_address_say_what_is_wrong(tmp_path, monkeypatch, kind):
    agent = _agent(tmp_path, kind)
    monkeypatch.delenv("AGENT_URL", raising=False)
    with pytest.raises(RuntimeError, match="set AGENT_URL"):
        agent.reply(TWO_TURNS, "a-session", {}, "a-traceparent")
    with _answering(b"the model is down", status=503) as (address, _):
        monkeypatch.setenv("AGENT_URL", address)
        with pytest.raises(RuntimeError, match="answered HTTP 503: the model is down"):
            agent.reply(TWO_TURNS, "a-session", {}, "a-traceparent")


@pytest.fixture
def agents_sdk(monkeypatch):
    """A stand-in for the OpenAI Agents SDK, which the engine doesn't install: each run hands off
    from the agent it is given, calls one tool, and answers with who it started from."""
    def item(kind, output=None, **raw):
        return types.SimpleNamespace(type=kind, raw_item=raw, output=output)

    class Runner:
        @staticmethod
        async def run(agent, message, session):
            session.said.append(message)
            return types.SimpleNamespace(
                final_output=f"{agent} heard {', '.join(session.said)}", last_agent="billing",
                new_items=[
                    item("tool_call_item", call_id="c1", name="look_up", arguments='{"id": 4}'),
                    item("tool_call_output_item", {"status": "shipped"}, call_id="c1")])

    class SQLiteSession:
        def __init__(self, session_id):
            self.said = []

    monkeypatch.setitem(sys.modules, "agents", types.SimpleNamespace(
        Runner=Runner, SQLiteSession=SQLiteSession))
    monkeypatch.setitem(sys.modules, "support_desk", types.SimpleNamespace(triage="triage"))
    monkeypatch.setenv("AGENT_IMPORT", "support_desk:triage")


def test_openai_agents_keeps_each_conversation_and_the_agent_it_was_handed_to(
        tmp_path, agents_sdk):
    agent = _agent(tmp_path, "openai-agents")

    def talk(number):
        return [agent.reply([{"sender": "simulated_user", "text": text}], f"s{number}", {}, "t")
                for text in ("one", "two")]

    with ThreadPoolExecutor(8) as threads:
        played = list(threads.map(talk, range(16)))
    assert len(agent.LOOPS) == 1
    for first, second in played:
        assert (first.text, second.text) == ("triage heard one", "billing heard one, two")
        assert first.calls == [{"name": "look_up", "arguments": {"id": 4},
                                "result": {"status": "shipped"}}]


def test_openai_agents_says_when_the_agent_is_not_named(tmp_path, agents_sdk, monkeypatch):
    monkeypatch.setenv("AGENT_IMPORT", "support_desk")
    with pytest.raises(RuntimeError, match="set AGENT_IMPORT to module:name"):
        _agent(tmp_path, "openai-agents").reply(TWO_TURNS, "a-session", {}, "t")
