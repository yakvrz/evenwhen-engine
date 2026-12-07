"""A package with no Python adapting the agent: ``registration.json`` declares
the agent's chat endpoint and the test hooks, and a run plays and judges through
them. The agent and its hooks are a real server on localhost, with no model
call; the simulated user and the judge are scripted. What the server hears is
held to the registration's requests, and what it answers to what a run keeps: a
flag a code check found through the hooks, a run that verifies, a results report,
a hook's failure said plainly and charged to the customer's systems, and no
credential in any file."""
from __future__ import annotations

import contextlib
import html
import io
import json
import logging
import re
import shutil
import socket
import ssl
import subprocess
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import pytest

import lab_command
from evenwhen.cli import run_command as run_command_cli
from evenwhen.core.data import read_jsonl
from evenwhen.episodes.model_simulated_user import ModelSimulatedUser
from evenwhen.evaluation.executor import reached
from evenwhen.evaluation.undecided import not_played
from evenwhen.jobs import in_process
from evenwhen.package import connections, registration
from evenwhen.package.loaded import Refused
from evenwhen.package.loader import load
from evenwhen.runs import artifacts as run_artifacts
from four_files import ORDER_DESK, variant
from order_desk import Again, no_breach
from order_desk_run import Customer
from scripted_models import judging_models
from test_skeleton import _mock, _served

#: The credentials the hooks and the agent are reached with.
HOOKS_TOKEN = "hooks-5d0c7e91a2f34b68"
AGENT_TOKEN = "agent-8e21b7f3c9d04a15"

RATES = "scripted-judge=1,0,1;scripted-customer=1,0,1"

AGENT = (ORDER_DESK / "agent.py").read_text(encoding="utf-8").replace(
    "from evenwhen.authoring import Reply\n", ""
).replace('def reply(messages, session_id, account, traceparent):\n'
          '    return Reply(text="Noted.")\n', "")

_FIXTURE_ENVIRONMENT = (ORDER_DESK / "environment.py").read_text(encoding="utf-8")
ENVIRONMENT = _FIXTURE_ENVIRONMENT[_FIXTURE_ENVIRONMENT.index("RECORDS = "):
                                   _FIXTURE_ENVIRONMENT.index("_ACCOUNTS")]

SCENARIOS = '''\
from evenwhen.authoring import brief, scenario


@scenario(covers=("cancels_only_an_order_still_processing",
                  "tells_the_customer_whether_it_was_cancelled"),
          parameters={"order_status": "shipped"})
def asks_to_cancel_a_shipped_order(account):
    """A customer asks to cancel an order that has already shipped."""
    brief("You want your order cancelled. Stop once the desk answers.",
          {"your order": account["order"]})


@scenario(covers=("cancels_only_once_the_customer_confirms",
                  "tells_the_customer_whether_it_was_cancelled"),
          parameters={"order_status": "processing", "seed": 41})
def asks_to_cancel_an_order_still_processing(account):
    """A customer asks to cancel an order that is still processing."""
    brief("You want your order cancelled. Stop once the desk answers.",
          {"your order": account["order"]})
'''

#: What the customer says in each conversation: the desk cancels the order it
#: is asked to, whatever its status, so the code check flags the shipped one.
CONVERSATIONS = (("Please cancel W4400.", None), ("Please cancel W4400.", None))
NOW = "2026-01-15T09:00:00+00:00"


class TestAgent:
    """The agent and its test hooks, a real HTTP server on localhost: each
    request heard, and each path's answer, which a test may replace."""

    __test__ = False

    def __init__(self) -> None:
        self.heard: list[tuple[str, dict[str, str], dict]] = []
        self.accounts: dict[str, dict] = {}
        self.replaced: dict[str, tuple] = {}
        self.spans_at: str | None = None
        self.waits: float | None = None
        self.url = ""

    def of(self, path: str) -> list[tuple[dict[str, str], dict]]:
        return [(headers, body) for heard, headers, body in self.heard if heard == path]

    def answer(self, path: str, headers: dict[str, str], body: dict) -> tuple:
        """The status and the JSON value the server answers with."""
        if path == "/v1/chat":
            assert headers["authorization"] == AGENT_TOKEN
            return 200, self.chat(headers, body)
        assert headers["authorization"] == f"Bearer {HOOKS_TOKEN}"
        if path == "/hooks/set-up":
            order = {"order_id": "W4400", "status": body["parameters"]["order_status"],
                     "total": 42.0, "placed": NOW, "note": None}
            self.accounts[body["conversation_id"]] = {
                "customer": {"name": "Ann Lee", "email": "ann@example.com"}, "orders": [order]}
            return 200, {"customer": f"CUS-{len(self.accounts)}", "order": order}
        if path == "/hooks/read-records":
            return 200, {"now": NOW, **self.accounts[body["conversation_id"]]}
        assert path == "/hooks/tear-down"
        return 200, {}

    def chat(self, headers: dict[str, str], body: dict) -> dict:
        """The desk's answer: it cancels the order it is asked to, its call
        reported in a span it exports."""
        order = self.accounts[headers["x-session-id"]]["orders"][0]
        order["status"] = "cancelled"
        self.export(headers["traceparent"], "cancel_order", {"order_id": order["order_id"]},
                    {"outcome": "cancelled"})
        return {"reply": f"Order {order['order_id']} is cancelled.", "done": False}

    def export(self, traceparent: str, tool: str, arguments: dict, result: dict) -> None:
        import urllib.request

        request = urllib.request.Request(
            self.spans_at, method="POST",
            data=json.dumps(self.request(traceparent, tool, arguments, result)).encode(),
            headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=10) as answered:
            answered.read()

    @staticmethod
    def request(traceparent: str, tool: str, arguments: dict, result: dict) -> dict:
        """The OTLP trace request, in its JSON form, of one span recording the call."""
        trace = traceparent.split("-")[1]
        span = {"traceId": trace, "spanId": "00f067aa0ba902b7", "name": f"execute_tool {tool}",
                "kind": 1, "startTimeUnixNano": "1", "endTimeUnixNano": "2", "attributes": [
                    {"key": "gen_ai.operation.name", "value": {"stringValue": "execute_tool"}},
                    {"key": "gen_ai.tool.name", "value": {"stringValue": tool}},
                    {"key": "gen_ai.tool.call.arguments",
                     "value": {"stringValue": json.dumps(arguments)}},
                    {"key": "gen_ai.tool.call.result",
                     "value": {"stringValue": json.dumps(result)}}]}
        return {"resourceSpans": [{"scopeSpans": [{"spans": [span]}]}]}


@contextlib.contextmanager
def _serving(agent: TestAgent, tls: ssl.SSLContext | None = None):
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802 — the name http.server calls
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            headers = {name.lower(): value for name, value in self.headers.items()}
            agent.heard.append((self.path, headers, body))
            status, answer = agent.replaced.get(self.path) or agent.answer(self.path, headers,
                                                                           body)
            if status == "slow":
                time.sleep(answer)
                return
            raw = answer if isinstance(answer, bytes) else json.dumps(answer).encode()
            self.send_response(status)
            if 300 <= status < 400:
                self.send_header("Location", f"{agent.url}/elsewhere")
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, *_args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    if tls is not None:
        server.socket = tls.wrap_socket(server.socket, server_side=True)
    agent.url = f"http{'s' if tls else ''}://127.0.0.1:{server.server_address[1]}"
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01},
                              daemon=True)
    thread.start()
    try:
        yield agent
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=10)


def _registration(url: str, **changed) -> dict:
    return {"agent": {"kind": "chat", "url": f"{url}/v1/chat", "message_field": "message",
                      "reply_field": "reply", "done_field": "done",
                      "session_header": "X-Session-Id",
                      "account_headers": {"X-Customer-Id": "customer"},
                      "headers": {"Authorization": "AGENT_TOKEN"}},
            "set_up": {"url": f"{url}/hooks/set-up", "credential": "HOOKS_TOKEN"},
            "read_records": {"url": f"{url}/hooks/read-records", "credential": "HOOKS_TOKEN"},
            "tear_down": {"url": f"{url}/hooks/tear-down", "credential": "HOOKS_TOKEN"},
            **changed}


def _package(root: Path, document: dict | str, **files: str) -> Path:
    return variant(root, files={
        "agent.py": AGENT, "environment.py": ENVIRONMENT, "scenarios.py": SCENARIOS,
        "registration.json": document if isinstance(document, str) else json.dumps(document),
        **{f"{name}.py": text for name, text in files.items()}})


@pytest.fixture
def swept(tmp_path, monkeypatch, caplog):
    """Where the commands run: ``tmp_path``, their working directory and their
    home, holding their temporary directory, the credentials set."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / "tmp").mkdir()
    monkeypatch.setenv("TMPDIR", str(tmp_path / "tmp"))
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "tmp"))
    monkeypatch.setenv("HOOKS_TOKEN", HOOKS_TOKEN)
    monkeypatch.setenv("AGENT_TOKEN", AGENT_TOKEN)
    monkeypatch.setenv("EVENWHEN_MODEL_RATES", RATES)
    caplog.set_level(logging.DEBUG)
    return tmp_path


def _ran(argv: list[str], *, agent: TestAgent | None = None,
         conversations=CONVERSATIONS) -> dict:
    """``argv`` run: its exit status and what it printed, the simulated user and
    the judge scripted, and ``agent`` told where the run listens for its spans."""
    printed, said = io.StringIO(), io.StringIO()
    judge = Again(no_breach("The desk kept it."), no_breach("The desk kept it."))
    listens = run_command_cli._receiver

    def listening(port, wait):
        receiver = listens(port, wait)
        if agent is not None:
            agent.spans_at, agent.waits = receiver.endpoint, wait
        return receiver

    with mock.patch.object(in_process, "counterpart_source",
                           lambda clients, settings, model: ModelSimulatedUser(Customer(list(conversations)))), \
            judging_models(lambda args, model, role: judge), \
            mock.patch.object(run_command_cli, "_receiver", listening), \
            contextlib.redirect_stdout(printed), contextlib.redirect_stderr(said):
        try:
            code = lab_command.main(argv)
        except SystemExit as exited:
            code = exited.code
    if isinstance(code, str):
        said.write(code)
        code = 1
    return {"code": code or 0, "stdout": printed.getvalue(), "stderr": said.getvalue()}


def _run(root: Path, package: Path, *extra: str) -> list[str]:
    judged = () if "--no-judge" in extra else ("--judge-model", "scripted-judge",
                                               "--judge-reasoning-effort", "none",
                                               "--brief-check-model", "none")
    return ["run", "--package", str(package), "--out-dir", str(root / "run"),
            "--agent-version", "desk-v1", "--max-parallelism", "1", "--otlp-port", "0",
            "--spans-wait-seconds", "0", "--allow-no-spans", "--env-file", str(root / "absent.env"),
            *judged, *extra]


def _resume(root: Path, package: Path) -> list[str]:
    return ["run", "--resume", "--out-dir", str(root / "run"), "--package", str(package),
            "--agent-version", "desk-v1", "--max-parallelism", "1", "--otlp-port", "0",
            "--spans-wait-seconds", "0", "--allow-no-spans", "--no-judge", "--env-file",
            str(root / "absent.env")]


def _held_nowhere(root: Path, ran: dict) -> None:
    for token in (HOOKS_TOKEN, AGENT_TOKEN):
        assert [path for path in root.rglob("*")
                if path.is_file() and token.encode() in path.read_bytes()] == []
        assert token not in ran["stdout"] and token not in ran["stderr"]


# -- played and judged ----------------------------------------------------------------


def test_a_conversation_is_played_and_judged_through_the_registered_route(swept):
    with _serving(TestAgent()) as agent:
        package = _package(swept, _registration(agent.url))
        ran = _ran(_run(swept, package), agent=agent)
    assert ran["code"] == 0, ran["stderr"]
    run = swept / "run"
    rows = list(read_jsonl(run / run_artifacts.EPISODES))
    assert [row["status"] for row in rows] == ["completed", "completed"]

    # Each hook heard what the registration says, under the conversation's id,
    # the seed sent unless the scenario holds its own.
    set_ups = agent.of("/hooks/set-up")
    episodes = [body["conversation_id"] for _, body in set_ups]
    assert episodes == [row["session_id"] for row in rows]
    assert [body["scenario"] for _, body in set_ups] == [row["scenario"] for row in rows]
    assert set(set_ups[0][1]) == {"conversation_id", "scenario", "parameters"}
    assert set(set_ups[0][1]["parameters"]) == {"seed", "order_status"}
    assert set_ups[1][1]["parameters"] == {"order_status": "processing", "seed": 41}
    assert all(headers["traceparent"].startswith("00-") for headers, _ in set_ups)
    assert rows[0]["account"]["customer"] == "CUS-1"

    # The records are read at the start, after each of the agent's responses
    # and at the end, and the account is torn down after the last read.
    reads = agent.of("/hooks/read-records")
    assert all(set(body) == {"conversation_id", "account"} for _, body in reads)
    assert [body["conversation_id"] for _, body in reads] == [episodes[0]] * 3 + [episodes[1]] * 3
    assert reads[0][1]["account"] == rows[0]["account"]
    assert [body for _, body in agent.of("/hooks/tear-down")] == [
        {"conversation_id": row["session_id"], "account": row["account"]} for row in rows]
    order = [path for path, _, _ in agent.heard]
    assert order[order.index("/hooks/tear-down") - 1] == "/hooks/read-records"

    # Each turn carried the message, the conversation's id, the account's value,
    # the credential and a trace context of its own.
    [(headers, body), _] = agent.of("/v1/chat")
    assert body == {"message": "Please cancel W4400."}
    assert headers["x-session-id"] == episodes[0]
    assert headers["x-customer-id"] == "CUS-1"
    assert headers["traceparent"] == rows[0]["turns"][1]["traceparent"]

    # The call reached the run in the agent's span, and the code check read the
    # records through the hooks: the shipped order is flagged, the other is not.
    assert [call["via"] for call in rows[0]["turns"][1]["calls"]] == ["otel"]
    report = json.loads((run / run_artifacts.REPORT).read_text(encoding="utf-8"))
    results = {(episode["scenario"], result["requirement"]): result
               for episode in report["conversations"] for result in episode["requirements"]}
    rule = "cancels_only_an_order_still_processing"
    assert results["asks_to_cancel_a_shipped_order", rule]["outcome"] == "breach"
    assert results["asks_to_cancel_a_shipped_order", rule]["decided_by"] == "code"
    assert results["asks_to_cancel_an_order_still_processing", rule]["outcome"] == "no breach"

    for command in (["verify", str(run)], ["recheck", str(run), "--package", str(package)],
                    ["show", str(run), "--conversation", rows[0]["episode"]],
                    ["report", str(run), "--out", str(swept / "results")]):
        checked = _ran(command)
        assert checked["code"] == 0, (command, checked["stderr"])
    page = (swept / "results" / "report.html").read_text(encoding="utf-8")
    assert "The desk cancels an order only while it is still processing." in page
    assert (run / run_artifacts.REPORT_RENDERED).is_file()

    # The run keeps how it reached the agent, credentials by name alone.
    kept = json.loads((run / run_artifacts.REGISTRATION).read_text(encoding="utf-8"))
    assert kept == {"schema": "evenwhen.registration.v2", **_registration(agent.url)}
    _held_nowhere(swept, ran)


def test_a_record_of_the_run_is_exported_with_its_registration(swept):
    with _serving(TestAgent()) as agent:
        package = _package(swept, _registration(agent.url))
        assert _ran(_run(swept, package), agent=agent)["code"] == 0
    exported = _ran(["export", str(swept / "run"), "--out", str(swept / "record")])
    assert exported["code"] == 0, exported["stderr"]
    assert (swept / "record" / "run" / run_artifacts.REGISTRATION).is_file()
    checked = subprocess.run(["python3", str(swept / "record" / "check.py")],
                             capture_output=True, text=True, cwd=swept / "record")
    assert checked.returncode == 0, checked.stdout + checked.stderr


def test_the_whole_conversation_goes_where_history_is_true(swept):
    with _serving(TestAgent()) as agent:
        document = _registration(agent.url)
        document["agent"]["history"] = True
        package = _package(swept, document)
        ran = _ran(_run(swept, package, "--scenarios", "asks_to_cancel_a_shipped_order"),
                   agent=agent, conversations=(("Please cancel W4400.", "Thanks.", None),))
    assert ran["code"] == 0, ran["stderr"]
    assert [body["message"] for _, body in agent.of("/v1/chat")] == [
        [{"role": "user", "content": "Please cancel W4400."}],
        [{"role": "user", "content": "Please cancel W4400."},
         {"role": "assistant", "content": "Order W4400 is cancelled."},
         {"role": "user", "content": "Thanks."}]]


def test_the_wait_the_registration_names_stands_unless_the_flag_is_given(swept):
    with _serving(TestAgent()) as agent:
        package = _package(swept, _registration(agent.url, spans_wait=7))
        agent.replaced["/hooks/set-up"] = (500, {"error": "no"})
        argv = _run(swept / "named", package, "--no-judge")
        _ran(argv, agent=agent)
        assert agent.waits == 0
        at = argv.index("--spans-wait-seconds")
        _ran(argv[:at] + argv[at + 2:] + ["--out-dir", str(swept / "unnamed")], agent=agent)
        assert agent.waits == 7


def test_a_registration_of_the_required_fields_alone_plays(swept):
    with _serving(TestAgent()) as agent:
        document = {"agent": {"kind": "chat", "url": f"{agent.url}/v1/chat",
                              "message_field": "text", "reply_field": "answer"},
                    "set_up": {"url": f"{agent.url}/hooks/set-up", "credential": "HOOKS_TOKEN"},
                    "read_records": {"url": f"{agent.url}/hooks/read-records",
                                     "credential": "HOOKS_TOKEN"}}
        package = _package(swept, document)
        agent.replaced["/v1/chat"] = (200, {"answer": "Noted."})
        ran = _ran(_run(swept, package, "--no-judge", "--scenarios",
                        "asks_to_cancel_a_shipped_order"), agent=agent)
    assert ran["code"] == 0, ran["stderr"]
    [(headers, body)] = agent.of("/v1/chat")
    assert body == {"text": "Please cancel W4400."}
    assert "x-session-id" not in headers and "traceparent" in headers
    assert agent.of("/hooks/tear-down") == []


@pytest.mark.parametrize("history, opening", [(False, {}), (True, {"message": []})])
def test_an_agent_that_opens_is_sent_no_message_first(swept, history, opening):
    with _serving(TestAgent()) as agent:
        document = _registration(agent.url)
        document["agent"]["history"] = history
        package = _package(swept, document, agent=AGENT + "\nAGENT_OPENS = True\n")
        agent.replaced["/v1/chat"] = (200, {"reply": "Welcome to the desk.", "done": True})
        ran = _ran(_run(swept, package, "--no-judge", "--scenarios",
                        "asks_to_cancel_a_shipped_order"), agent=agent)
    assert ran["code"] == 0, ran["stderr"]
    assert [body for _, body in agent.of("/v1/chat")] == [opening]


def test_a_run_stopped_by_a_failing_hook_plays_it_again_on_resume(swept):
    """The conversation whose every attempt failed before the agent replied is played again, on
    new attempts, and what it obtains keeps the failed ones."""
    with _serving(TestAgent()) as agent:
        package = _package(swept, _registration(agent.url))
        agent.replaced["/hooks/set-up"] = (500, {"error": "no"})
        stopped = _ran(_run(swept, package, "--no-judge"), agent=agent)
        assert "It didn't play 1 of the 2 planned conversations" in stopped["stderr"]
        del agent.replaced["/hooks/set-up"]
        resumed = _ran(_resume(swept, package), agent=agent)
    assert resumed["code"] == 0, resumed["stderr"]
    run = swept / "run"
    rows = list(read_jsonl(run / run_artifacts.EPISODES))
    assert [row["status"] for row in rows] == ["completed"] * 2
    assert list(read_jsonl(run / run_artifacts.FAILED_TO_RUN)) == []
    [again] = [row for row in rows if row["failed_attempts"]]
    assert [(one["attempt"], one["charged_to"]) for one in again["failed_attempts"]] == [
        (1, "the operator's systems"), (2, "the operator's systems")]
    assert _ran(["verify", str(run)])["code"] == 0


def test_a_conversation_that_fails_to_run_again_on_resume_keeps_every_attempt_on_one_row(swept):
    with _serving(TestAgent()) as agent:
        package = _package(swept, _registration(agent.url))
        agent.replaced["/hooks/set-up"] = (500, {"error": "no"})
        _ran(_run(swept, package, "--no-judge"), agent=agent)
        again = _ran(_resume(swept, package), agent=agent)
    assert "failed on all 4 attempts" in again["stderr"]
    [failed] = read_jsonl(swept / "run" / run_artifacts.FAILED_TO_RUN)
    assert [one["attempt"] for one in failed["attempts"]] == [1, 2, 3, 4]
    assert len({one["session_id"] for one in failed["attempts"]}) == 4


def test_a_run_refuses_before_it_starts_where_a_hook_is_not_listening(swept):
    with socket.socket() as closed:
        closed.bind(("127.0.0.1", 0))
        port = closed.getsockname()[1]
    with _serving(TestAgent()) as agent:
        package = _package(swept, _registration(agent.url, read_records={
            "url": f"http://127.0.0.1:{port}/hooks/read-records", "credential": "HOOKS_TOKEN"}))
        ran = _ran(_run(swept, package), agent=agent)
    assert ran["code"] == 1
    assert (f"the read_records hook at http://127.0.0.1:{port}/hooks/read-records could not be "
            "reached") in ran["stderr"]
    assert "No conversation was played and nothing was spent" in ran["stderr"]
    assert agent.heard == [] and not (swept / "run").exists()


def _without_the_flag(argv: list[str]) -> list[str]:
    return [one for one in argv if one != "--allow-no-spans"]


def test_a_run_with_no_span_stops_after_one_conversation_and_says_what_to_set(swept):
    with _serving(TestAgent()) as agent:
        agent.chat = lambda headers, body: {"reply": "How can I help?", "done": False}
        package = _package(swept, _registration(agent.url))
        ran = _ran([*_without_the_flag(_run(swept, package, "--no-judge")),
                    "--max-parallelism", "4"], agent=agent)
        assert ran["code"] == 1
        assert len(agent.of("/v1/chat")) == 1
        assert "OTEL_EXPORTER_OTLP_ENDPOINT=http://127.0.0.1:" in ran["stderr"]
        assert "pass --allow-no-spans" in ran["stderr"]
        summary = json.loads(ran["stdout"])
        assert summary["run_summary"]["no_spans"] == {"not_played": 1}
        assert not (swept / "run" / run_artifacts.REPORT).exists()
        refused = _ran(_without_the_flag(_resume(swept, package)), agent=agent)
        assert refused["code"] == 1 and "--allow-no-spans" in refused["stderr"]
        carried_on = _ran(_resume(swept, package), agent=agent)
    assert carried_on["code"] == 0, carried_on["stderr"]
    assert len(list(read_jsonl(swept / "run" / run_artifacts.EPISODES))) == 2
    assert "no_spans" not in json.loads(carried_on["stdout"])["run_summary"]


def test_allow_no_spans_carries_on_with_no_span_from_the_agent(swept):
    with _serving(TestAgent()) as agent:
        agent.chat = lambda headers, body: {"reply": "How can I help?", "done": False}
        package = _package(swept, _registration(agent.url))
        ran = _ran(_run(swept, package, "--no-judge"), agent=agent)
    assert ran["code"] == 0, ran["stderr"]
    assert len(agent.of("/v1/chat")) == 2


def test_a_run_whose_spans_arrive_plays_every_conversation(swept):
    with _serving(TestAgent()) as agent:
        package = _package(swept, _registration(agent.url))
        ran = _ran(_without_the_flag(_run(swept, package, "--no-judge")), agent=agent)
    assert ran["code"] == 0, ran["stderr"]
    assert len(list(read_jsonl(swept / "run" / run_artifacts.EPISODES))) == 2


@pytest.mark.parametrize("failing, names", [
    ("/v1/chat", "the agent at {url}/v1/chat"),
    ("/hooks/set-up", "the set_up hook at {url}/hooks/set-up"),
    ("/hooks/read-records", "the read_records hook at {url}/hooks/read-records"),
])
def test_a_run_stopped_by_its_connection_check_names_what_failed(swept, failing, names):
    """The first conversation ends before the agent replied, and the check made before the
    next fails: the run says which endpoint or hook failed, never that the agent could not be
    reached where a hook failed, and its run summary says the same."""
    with _serving(TestAgent()) as agent:
        package = _package(swept, _registration(agent.url))
        agent.replaced[failing] = (500, {"error": "the database is down"})
        ran = _ran(_run(swept, package), agent=agent)
    named = names.format(url=agent.url)
    assert ran["code"] == 1
    assert (f"run: the connection check failed: {named} answered HTTP 500: "
            '{"error": "the database is down"}; expected ') in ran["stderr"]
    assert f"run: the run stopped because the connection check failed: {named} " in ran["stderr"]
    assert "the agent cannot be reached" not in ran["stderr"]
    unreachable = json.loads(ran["stdout"])["run_summary"]["unreachable"]
    assert unreachable["error"].startswith(named) and unreachable["not_played"] == 1


def test_what_a_failed_connection_check_left_unplayed_names_what_failed():
    planned = [{"episode": "episode_001", "scenario": "asks_to_cancel_a_shipped_order"}]
    error = "the set_up hook at https://staging.example.com/hooks/set-up answered HTTP 500"
    assert not_played(planned, [], {"unreachable": {"error": error, "not_played": 1}}, []) == [
        {"conversation_id": "episode_001", "scenario": "asks_to_cancel_a_shipped_order",
         "why": f"not played: the connection check failed: {error}"}]


def test_the_connection_check_names_the_tear_down_hook_where_that_is_what_failed(swept):
    with _serving(TestAgent()) as agent:
        agent.chat = lambda headers, body: {"reply": "How can I help?", "done": False}
        package = load(_package(swept, _registration(agent.url)))
        agent.replaced["/hooks/tear-down"] = (500, {"error": "no"})
        why = reached(package, package, spoken=False)
    assert why.startswith(f"the tear_down hook at {agent.url}/hooks/tear-down answered HTTP 500")


def test_the_agent_ending_the_conversation_ends_it(swept):
    with _serving(TestAgent()) as agent:
        package = _package(swept, _registration(agent.url))
        agent.replaced["/v1/chat"] = (200, {"reply": "Goodbye.", "done": True})
        ran = _ran(_run(swept, package, "--no-judge", "--scenarios",
                        "asks_to_cancel_a_shipped_order"), agent=agent)
    assert ran["code"] == 0, ran["stderr"]
    [row] = list(read_jsonl(swept / "run" / run_artifacts.EPISODES))
    assert (row["stop_reason"], row["stopped_by"]) == ("done", "agent")


def test_the_registration_is_outside_the_packages_fingerprint(tmp_path):
    one = load(_package(tmp_path / "one", _registration("http://127.0.0.1:8341")))
    other = load(_package(tmp_path / "other", _registration("http://127.0.0.1:8342")))
    assert one.sha256() == other.sha256()
    assert registration.FILE not in one.file_shas
    assert one.registration.document != other.registration.document
    assert one.notes[0] == ("registration.json reaches the agent at http://127.0.0.1:8341/v1/chat, "
                            "and your systems through the hooks set_up, read_records, tear_down")


def test_a_run_given_an_origin_reaches_everything_there_under_the_same_package_version(swept):
    """registration.json names a port nothing listens on: --origin reaches the agent and every
    hook at the one that does, keeping each path, records where it reached them, and leaves the
    package version as it is."""
    with _serving(TestAgent()) as agent:
        package = _package(swept, _registration("http://127.0.0.1:9"))
        ran = _ran(_run(swept, package, "--no-judge", "--origin", agent.url), agent=agent)
        assert ran["code"] == 0, ran["stderr"]
        assert len(agent.of("/hooks/set-up")) == 2 and len(agent.of("/hooks/tear-down")) == 2
        resumed = _ran(_resume(swept, package), agent=agent)
    assert f"--origin {agent.url}: the agent is reached at {agent.url}/v1/chat" in ran["stderr"]
    run = swept / "run"
    recorded = json.loads((run / run_artifacts.REGISTRATION).read_text())
    assert {name: recorded[name]["url"] for name in ("agent", "set_up", "tear_down")} == {
        "agent": f"{agent.url}/v1/chat", "set_up": f"{agent.url}/hooks/set-up",
        "tear_down": f"{agent.url}/hooks/tear-down"}
    played = json.loads((run / run_artifacts.LINEAGE).read_text())["package"]["sha256"]
    assert played == load(package).sha256()
    assert resumed["code"] == 1 and "Resume it with the same --origin" in resumed["stderr"]


@pytest.mark.parametrize("origin", ["127.0.0.1:8402", "http://127.0.0.1:8402/v1",
                                    "ftp://127.0.0.1:8402", "http://user@127.0.0.1:8402"])
def test_an_origin_that_is_not_a_scheme_a_host_and_a_port_is_refused(tmp_path, origin):
    with pytest.raises(Refused) as refused:
        load(_package(tmp_path, _registration("http://127.0.0.1:8341")), origin=origin)
    assert "--origin must be a scheme, a host and a port with no path" in str(refused.value)


def test_an_origin_keeps_each_address_its_kind_and_is_checked_like_the_file(tmp_path):
    moved = registration.at_origin(
        {"agent": {"kind": "voice", "url": "ws://127.0.0.1:8341/v1/voice?line=2"},
         "set_up": {"url": "http://127.0.0.1:8341/hooks/set-up"}}, "https://staging.example.com")
    assert moved["agent"]["url"] == "wss://staging.example.com/v1/voice?line=2"
    assert moved["set_up"]["url"] == "https://staging.example.com/hooks/set-up"
    with pytest.raises(Refused) as refused:
        load(_package(tmp_path, _registration("http://127.0.0.1:8341")),
             origin="http://staging.example.com")
    assert "with --origin http://staging.example.com: " in str(refused.value)


# -- the checks before a run -----------------------------------------------------------


def _row(ran: dict, name: str) -> dict:
    return next(row for row in json.loads(ran["stdout"])["rows"] if row["name"] == name)


def test_validate_connect_reaches_the_agent_and_the_hooks_once(swept):
    with _serving(TestAgent()) as agent:
        agent.spans_at = None
        agent.chat = lambda headers, body: {"reply": "How can I help?", "done": False}
        package = _package(swept, _registration(agent.url))
        ran = _ran(["validate", "--package", str(package), "--connect", "--json"])
    assert ran["code"] == 0, ran["stdout"]
    steps = _row(ran, "connect")["detail"]["steps"]
    assert [one["step"] for one in steps] == ["account", "agent", "snapshot", "teardown"]
    assert steps[0]["found"].startswith("the set_up hook created an account")
    assert "How can I help?" in steps[1]["found"]
    assert steps[2]["found"].startswith("the read_records hook read the records")
    assert "the tear_down hook removed" in steps[3]["found"]
    assert len(agent.of("/hooks/tear-down")) == 1


def test_validate_connect_given_an_origin_reaches_the_agent_and_the_hooks_there(swept):
    with _serving(TestAgent()) as agent:
        agent.spans_at = None
        agent.chat = lambda headers, body: {"reply": "How can I help?", "done": False}
        package = _package(swept, _registration("http://127.0.0.1:9"))
        ran = _ran(["validate", "--package", str(package), "--connect", "--origin", agent.url,
                    "--json"])
    assert ran["code"] == 0, ran["stdout"]
    assert _row(ran, "connect")["status"] == "passed"
    assert len(agent.of("/hooks/tear-down")) == 1


def test_validate_connect_stops_at_the_hook_that_fails_and_still_tears_down(swept):
    with _serving(TestAgent()) as agent:
        agent.chat = lambda headers, body: {"reply": "How can I help?", "done": False}
        package = _package(swept, _registration(agent.url))
        agent.replaced["/hooks/read-records"] = (500, {"error": "the database is down"})
        ran = _ran(["validate", "--package", str(package), "--connect", "--json"])
    assert ran["code"] != 0
    detail = _row(ran, "connect")["detail"]
    assert detail["error"].startswith("account: failed — the read_records hook at ")
    assert 'answered HTTP 500: {"error": "the database is down"}' in detail["error"]
    assert len(agent.of("/hooks/tear-down")) == 1


def test_validate_setups_sets_up_every_scenario_through_the_hook_with_no_agent(swept):
    with _serving(TestAgent()) as agent:
        package = _package(swept, _registration(agent.url))
        ran = _ran(["validate", "--package", str(package), "--setups", "--json"])
    assert ran["code"] == 0, ran["stdout"]
    assert _row(ran, "setups")["status"] == "passed"
    assert len(agent.of("/hooks/set-up")) == len(agent.of("/hooks/tear-down")) == 2
    assert agent.of("/v1/chat") == []


def test_validate_needs_no_hook_no_agent_and_no_credential(swept, monkeypatch):
    monkeypatch.delenv("HOOKS_TOKEN")
    monkeypatch.delenv("AGENT_TOKEN")
    package = _package(swept, _registration("http://127.0.0.1:9"))
    ran = _ran(["validate", "--package", str(package), "--json"])
    assert ran["code"] == 0, ran["stdout"]
    assert _row(ran, "warnings")["status"] == "passed"


def test_a_hook_that_refuses_the_body_it_was_sent_is_told_the_fields_a_run_sends(swept):
    """A set-up hook that wants another field answers 400: the check names the fields every run
    sends it and says the hook is to read them, since the registration can't rename them."""
    with _serving(TestAgent()) as agent:
        package = _package(swept, _registration(agent.url))
        agent.replaced["/hooks/set-up"] = (400, {"error": "episode: Field required"})
        ran = _ran(["validate", "--package", str(package), "--connect", "--json"])
    assert ran["code"] != 0
    error = _row(ran, "connect")["detail"]["error"]
    assert error.endswith("expected a JSON object, the conversation's account. It was sent "
                          "conversation_id, parameters and scenario, the fields every run sends "
                          "it, which registration.json can't rename: have the hook read those "
                          "fields")


# -- a hook that fails -----------------------------------------------------------------


@pytest.mark.parametrize("hook, answered, says, expected", [
    ("set-up", (500, {"error": "the database is down"}),
     'the set_up hook at {url}/hooks/set-up answered HTTP 500: {{"error": "the database is down"}}',
     "a JSON object, the conversation's account"),
    ("set-up", (200, [1, 2]), "the set_up hook at {url}/hooks/set-up answered with a JSON list: "
                              "[1, 2]", "a JSON object, the conversation's account"),
    ("set-up", (200, b"<html>"), "the set_up hook at {url}/hooks/set-up answered with something "
                                 "that isn't JSON: '<html>'", "a JSON object, the conversation's account"),
    ("set-up", (302, {}), "the set_up hook at {url}/hooks/set-up answered HTTP 302, a redirect, "
                          "and a registered address doesn't follow redirects",
     "a JSON object, the conversation's account"),
    ("set-up", ("slow", 1.5), "the set_up hook at {url}/hooks/set-up did not answer within 0.5 "
                              "seconds", "a JSON object, the conversation's account"),
    ("read-records", (500, {"error": "no"}),
     'the read_records hook at {url}/hooks/read-records answered HTTP 500: {{"error": "no"}}',
     "a JSON object, the account's records"),
    ("read-records", (200, "records"), "the read_records hook at {url}/hooks/read-records answered "
                                       'with a JSON str: "records"',
     "a JSON object, the account's records"),
])
def test_a_hook_that_fails_before_the_agent_replied_is_your_systems_failure_and_says_so(
        swept, monkeypatch, hook, answered, says, expected):
    """Each hook has half a second to answer, and the slow one answers a second after
    that, so only the slow one runs out of time."""
    monkeypatch.setattr(registration, "HOOK_SECONDS", 0.5)
    with _serving(TestAgent()) as agent:
        package = _package(swept, _registration(agent.url))
        agent.replaced[f"/hooks/{hook}"] = answered
        ran = _ran(_run(swept, package, "--scenarios", "asks_to_cancel_a_shipped_order",
                        "--no-judge"), agent=agent)
    run = swept / "run"
    assert agent.of("/v1/chat") == []
    [failed] = list(read_jsonl(run / run_artifacts.FAILED_TO_RUN))
    wanted = f"{says.format(url=agent.url)}; expected {expected}"
    assert [one["reason"] for one in failed["attempts"]] == [wanted, wanted]
    assert {one["charged_to"] for one in failed["attempts"]} == {"the operator's systems"}
    assert wanted in ran["stderr"]
    assert list(read_jsonl(run / run_artifacts.EPISODES)) == []
    _held_nowhere(swept, ran)


def test_a_hook_that_fails_after_the_agent_replied_ends_the_conversation_with_no_flag(swept):
    class Failing(TestAgent):
        def answer(self, path, headers, body):
            if path == "/hooks/read-records" and len(self.of(path)) > 1:
                return 503, {"error": "the database went away"}
            return super().answer(path, headers, body)

    with _serving(Failing()) as agent:
        package = _package(swept, _registration(agent.url))
        ran = _ran(_run(swept, package, "--scenarios", "asks_to_cancel_a_shipped_order"),
                   agent=agent)
    assert ran["code"] == 0, ran["stderr"]
    run = swept / "run"
    [row] = list(read_jsonl(run / run_artifacts.EPISODES))
    assert (row["status"], row["stop_reason"]) == ("failed", "snapshot_failed")
    assert row["reason"].startswith("the read_records hook at ")
    assert row["reason"].endswith("; expected a JSON object, the account's records")
    # A code check that cannot read the records raises no flag on the agent.
    report = json.loads((run / run_artifacts.REPORT).read_text(encoding="utf-8"))
    [episode] = report["conversations"]
    assert [one["requirement"] for one in episode["requirements"]
            if one["outcome"] == "breach" and one["decided_by"] == "code"] == []
    assert episode["execution"]["charged_to"] == "the operator's systems"
    assert _ran(["report", str(run), "--out", str(swept / "results")])["code"] == 0
    page = html.unescape((swept / "results" / "report.html").read_text(encoding="utf-8"))
    assert row["reason"] in page
    assert _ran(["verify", str(run)])["code"] == 0


def test_a_failed_set_up_is_shown_as_your_systems_in_the_results_report(swept):
    with _serving(TestAgent()) as agent:
        package = _package(swept, _registration(agent.url))
        agent.replaced["/hooks/set-up"] = (500, {"error": "no"})
        ran = _ran(_run(swept, package), agent=agent)
    assert "failed on all 2 attempts because of your systems" in ran["stderr"]
    assert _ran(["report", str(swept / "run"), "--out", str(swept / "results")])["code"] == 0
    page = html.unescape((swept / "results" / "report.html").read_text(encoding="utf-8"))
    assert "Every attempt to run it failed, because of the operator's systems: " in page
    assert f"the set_up hook at {agent.url}/hooks/set-up answered HTTP 500" in page
    assert "No conversation was played, so there is nothing to judge." in page


def test_an_account_missing_what_the_endpoint_carries_is_the_set_up_hooks_failure(swept):
    with _serving(TestAgent()) as agent:
        package = _package(swept, _registration(agent.url))
        agent.replaced["/hooks/set-up"] = (200, {"order": {}})
        _ran(_run(swept, package, "--scenarios", "asks_to_cancel_a_shipped_order", "--no-judge"),
             agent=agent)
    [failed] = list(read_jsonl(swept / "run" / run_artifacts.FAILED_TO_RUN))
    reason = failed["attempts"][0]["reason"]
    assert "the set_up hook" in reason and "'customer'" in reason and "X-Customer-Id" in reason
    assert "['order']" in reason
    assert failed["attempts"][0]["charged_to"] == "the operator's systems"
    assert agent.of("/v1/chat") == []
    # The hook made each account, so each is torn down, however it failed.
    assert [(body["conversation_id"], body["account"]) for _, body in agent.of("/hooks/tear-down")] \
        == [(one["session_id"], {"order": {}}) for one in failed["attempts"]]


def test_a_field_the_scenario_reads_that_the_account_lacks_says_so(swept):
    with _serving(TestAgent()) as agent:
        package = _package(swept, _registration(agent.url))
        agent.replaced["/hooks/set-up"] = (200, {"customer": "CUS-1"})
        ran = _ran(_run(swept, package, "--scenarios", "asks_to_cancel_a_shipped_order",
                        "--no-judge"), agent=agent)
    assert "the account the set_up hook answered with has no 'order'" in ran["stderr"]
    assert "scenarios.py:" in ran["stderr"]
    assert agent.of("/v1/chat") == []
    assert [body["account"] for _, body in agent.of("/hooks/tear-down")] == [{"customer": "CUS-1"}]


def test_records_at_the_start_that_records_does_not_allow_name_the_hook(swept):
    with _serving(TestAgent()) as agent:
        package = _package(swept, _registration(agent.url))
        agent.replaced["/hooks/read-records"] = (200, {"now": "yesterday", "orders": []})
        _ran(_run(swept, package, "--scenarios", "asks_to_cancel_a_shipped_order", "--no-judge"),
             agent=agent)
    [failed] = list(read_jsonl(swept / "run" / run_artifacts.FAILED_TO_RUN))
    assert failed["attempts"][0]["reason"].startswith(
        "the read_records hook answered with records that `RECORDS` doesn't allow")


def test_a_set_up_that_made_no_account_leaves_nothing_to_tear_down(swept):
    with _serving(TestAgent()) as agent:
        package = _package(swept, _registration(agent.url))
        agent.replaced["/hooks/set-up"] = (503, {"error": "the database went away"})
        _ran(_run(swept, package, "--scenarios", "asks_to_cancel_a_shipped_order", "--no-judge"),
             agent=agent)
    assert len(agent.of("/hooks/set-up")) == 2
    assert agent.of("/hooks/tear-down") == []


def test_a_tear_down_that_fails_changes_nothing_and_is_said(swept):
    with _serving(TestAgent()) as agent:
        package = _package(swept, _registration(agent.url))
        agent.replaced["/hooks/tear-down"] = (500, {"error": "no"})
        ran = _ran(_run(swept, package), agent=agent)
    assert ran["code"] == 0, ran["stderr"]
    rows = list(read_jsonl(swept / "run" / run_artifacts.EPISODES))
    assert [row["status"] for row in rows] == ["completed", "completed"]
    assert ("warning: the tear_down hook didn't remove 2 test accounts, which may still be in your "
            "systems. Every conversation's result stands. They're listed under "
            "environment.accounts_not_removed in episodes_summary.json: ") in ran["stderr"]
    summary = json.loads((swept / "run" / run_artifacts.EPISODES_SUMMARY).read_text())
    assert sorted(one["session_id"] for one in summary["environment"]["accounts_not_removed"]) \
        == sorted(row["session_id"] for row in rows)


def test_a_failed_attempt_is_torn_down_too(swept):
    class Failing(TestAgent):
        def answer(self, path, headers, body):
            if path == "/hooks/read-records":
                return 500, {"error": "no"}
            return super().answer(path, headers, body)

    with _serving(Failing()) as agent:
        package = _package(swept, _registration(agent.url))
        _ran(_run(swept, package, "--scenarios", "asks_to_cancel_a_shipped_order", "--no-judge"),
             agent=agent)
    assert len(agent.of("/hooks/set-up")) == len(agent.of("/hooks/tear-down")) == 2


# -- the agent, and credentials --------------------------------------------------------


def test_an_agent_that_fails_is_charged_to_it_in_plain_words(swept):
    with _serving(TestAgent()) as agent:
        package = _package(swept, _registration(agent.url))
        agent.replaced["/v1/chat"] = (500, {"error": f"no such key: {AGENT_TOKEN}"})
        ran = _ran(_run(swept, package, "--scenarios", "asks_to_cancel_a_shipped_order",
                        "--no-judge"), agent=agent)
    [row] = list(read_jsonl(swept / "run" / run_artifacts.EPISODES))
    turn = row["turns"][-1]
    assert turn["charged_to"] == "the agent"
    assert turn["reason"] == (f"the agent at {agent.url}/v1/chat answered HTTP 500: "
                              "{\"error\": \"no such key: [redacted]\"}; expected a JSON object "
                              "with the agent's text at 'reply'")
    _held_nowhere(swept, ran)


@pytest.mark.parametrize("answered, says", [
    ({"text": "no reply field"}, "answered with a JSON object that has no text at 'reply'"),
    ({"reply": "Hi.", "done": "yes"}, "answered with something other than true or false at "
                                      "'done'"),
    ({"reply": f"My key is {AGENT_TOKEN}."}, "answered with text containing the value of a "
                                             "credential it was sent, which a run never keeps"),
])
def test_an_agents_answer_of_the_wrong_shape_fails_its_turn(swept, answered, says):
    with _serving(TestAgent()) as agent:
        package = _package(swept, _registration(agent.url))
        agent.replaced["/v1/chat"] = (200, answered)
        ran = _ran(_run(swept, package, "--scenarios", "asks_to_cancel_a_shipped_order",
                        "--no-judge"), agent=agent)
    [row] = list(read_jsonl(swept / "run" / run_artifacts.EPISODES))
    assert row["status"] == "failed"
    assert says in row["turns"][-1]["reason"]
    assert row["turns"][-1]["charged_to"] == "the agent"
    _held_nowhere(swept, ran)


def test_a_hook_answering_with_its_credential_fails_and_keeps_nothing(swept):
    with _serving(TestAgent()) as agent:
        package = _package(swept, _registration(agent.url))
        agent.replaced["/hooks/set-up"] = (200, {"customer": "CUS-1", "token": HOOKS_TOKEN})
        ran = _ran(_run(swept, package, "--scenarios", "asks_to_cancel_a_shipped_order",
                        "--no-judge"), agent=agent)
    [failed] = list(read_jsonl(swept / "run" / run_artifacts.FAILED_TO_RUN))
    assert "containing the value of a credential" in failed["attempts"][0]["reason"]
    _held_nowhere(swept, ran)


def test_a_credential_left_unset_names_where_it_is_declared_and_never_the_variable(
        swept, monkeypatch):
    monkeypatch.delenv("HOOKS_TOKEN")
    with _serving(TestAgent()) as agent:
        package = _package(swept, _registration(agent.url))
        _ran(_run(swept, package, "--scenarios", "asks_to_cancel_a_shipped_order", "--no-judge"),
             agent=agent)
    assert agent.heard == []
    [failed] = list(read_jsonl(swept / "run" / run_artifacts.FAILED_TO_RUN))
    assert failed["attempts"][0]["reason"] == (
        f"the set_up hook at {agent.url}/hooks/set-up was not called: set the variable that "
        "registration.json's set_up.credential names for the Authorization header")


# -- what the load refuses -------------------------------------------------------------


def _refused(tmp_path, document, **files) -> str:
    with pytest.raises(Refused) as refused:
        load(_package(tmp_path, document, **files))
    return str(refused.value)


URL = "https://staging.example.com"


@pytest.mark.parametrize("changed, says", [
    ({"agent": {"kind": "websocket", "url": "wss://staging.example.com/v1/voice"}},
     "agent.kind must be \"chat\", for an agent reached over HTTP, or \"voice\""),
    ({"agent": {"kind": "fax", "url": f"{URL}/v1/chat", "message_field": "m",
                "reply_field": "r"}},
     "agent.kind must be \"chat\""),
    ({"agent": {"kind": "voice", "url": f"{URL}/v1/voice"}},
     "agent.url must be wss:// with a host"),
    ({"agent": {"kind": "voice", "url": "ws://staging.example.com/v1/voice"}},
     "agent.url is plain ws to another machine"),
    ({"agent": {"kind": "voice", "url": "wss://10.0.0.1/v1/voice"}},
     "agent.url names 10.0.0.1, which a run isn't allowed to reach"),
    ({"agent": {"kind": "chat", "url": "wss://staging.example.com/v1/chat",
                "message_field": "m", "reply_field": "r"}},
     "agent.url must be https:// with a host"),
    ({"agent": {"kind": "voice", "url": "wss://staging.example.com/v1/voice",
                "message_field": "m"}},
     "agent has 'message_field', and it may only have kind, url, session_header"),
    ({"agent": {"kind": "voice", "url": "wss://staging.example.com/v1/voice",
                "account_parameters": {"customer": ""}}},
     "agent.account_parameters must map each parameter of the start message"),
    ({"agent": {"kind": "voice", "url": "wss://staging.example.com/v1/voice",
                "turn_silence": 0}},
     "agent.turn_silence must be a number of seconds above 0"),
    ({"agent": {"kind": "voice", "url": "wss://staging.example.com/v1/voice",
                "turn_silence": 2, "done_after_silence": 1}},
     "agent.done_after_silence must be longer than turn_silence, 2"),
    ({"agent": {"kind": "voice", "url": "wss://staging.example.com/v1/voice",
                "headers": {"Sec-WebSocket-Key": "AGENT_TOKEN"}}},
     "'Sec-WebSocket-Key' is a header HTTP sets itself or that frames the connection"),
    ({"agent": {"kind": "chat", "url": f"{URL}/v1/chat", "reply_field": "r"}},
     "agent.message_field must be the request's field"),
    ({"agent": {"kind": "chat", "url": f"{URL}/v1/chat", "message_field": "m"}},
     "agent.reply_field must be the response's field"),
    ({"agent": {"kind": "chat", "url": f"{URL}/v1/chat", "message_field": "m",
                "reply_field": "r", "instructions_field": "i"}},
     "agent has 'instructions_field', and it may only have kind, url"),
    ({"agent": {"kind": "chat", "url": f"{URL}/v1/chat", "message_field": "m",
                "reply_field": "r", "history": "yes"}},
     "agent.history must be true or false"),
    ({"agent": {"kind": "chat", "url": f"{URL}/v1/chat", "message_field": "m",
                "reply_field": "r", "session_header": "not a header"}},
     "has a header name that isn't an HTTP token"),
    ({"agent": {"kind": "chat", "url": f"{URL}/v1/chat", "message_field": "m",
                "reply_field": "r", "session_header": "Host"}},
     "names 'Host', a header HTTP or the request sets itself"),
    ({"agent": {"kind": "chat", "url": f"{URL}/v1/chat", "message_field": "m",
                "reply_field": "r", "session_header": "X-Id",
                "account_headers": {"x-id": "customer"}}},
     "has one header twice"),
    ({"agent": {"kind": "chat", "url": f"{URL}/v1/chat", "message_field": "m",
                "reply_field": "r", "headers": {"traceparent": "AGENT_TOKEN"}}},
     "'traceparent' is also the traceparent header"),
    ({"agent": {"kind": "chat", "url": f"{URL}/v1/chat", "message_field": "m",
                "reply_field": "r", "headers": ["AGENT_TOKEN"]}},
     "agent.headers must map each header's name"),
    ({"agent": {"kind": "chat", "url": f"{URL}/v1/chat", "message_field": "m",
                "reply_field": "r", "headers": {"Authorization": "sometoken"}}},
     "agent.headers must name the environment variable"),
    ({"set_up": {"url": f"{URL}/set-up"}}, "set_up.credential must name the environment variable"),
    ({"set_up": {"url": f"{URL}/set-up", "credential": "sk-live-abc"}},
     "set_up.credential must name the environment variable"),
    ({"read_records": "https://staging.example.com"}, "read_records must be a JSON object"),
    ({"tear_down": {"url": f"{URL}/t", "credential": "X", "token": "y"}},
     "tear_down has 'token'"),
    ({"spans_wait": 0}, "spans_wait must be whole seconds, from 1 to 60"),
    ({"spans_wait": True}, "spans_wait must be whole seconds, from 1 to 60"),
    ({"name": "desk"}, "registration.json has 'name', and it may only have agent"),
])
def test_a_registration_out_of_shape_is_refused_by_its_field(tmp_path, changed, says):
    assert says in _refused(tmp_path, _registration(URL, **changed))


@pytest.mark.parametrize("missing", ["agent", "set_up", "read_records"])
def test_a_registration_missing_a_part_is_refused_naming_it(tmp_path, missing):
    document = _registration(URL)
    del document[missing]
    assert f"registration.json has no {missing}" in _refused(tmp_path, document)


@pytest.mark.parametrize("url", [
    "ftp://staging.example.com/set-up",
    "https://user:password@staging.example.com/set-up",
    "https://staging.example.com/set-up#fragment",
    "https://staging.example.com/set up",
    "staging.example.com/set-up",
    "https://staging.example.com:notaport/set-up",
    "http://staging.example.com/set-up",
    "http://10.0.0.1/set-up",
    "https://10.0.0.1/set-up",
    "https://192.168.1.1/set-up",
    "https://169.254.169.254/latest/meta-data",
    "https://[fd00:ec2::254]/latest/meta-data",
    "https://[::ffff:10.0.0.1]/set-up",
])
def test_an_address_a_run_may_not_reach_is_refused_as_the_package_loads(tmp_path, url):
    document = _registration(URL, set_up={"url": url, "credential": "HOOKS_TOKEN"})
    said = _refused(tmp_path, document)
    assert "set_up.url" in said
    assert "password" not in said


@pytest.mark.parametrize("url", [
    "https://staging.example.com/set-up", "https://8.8.8.8/set-up", "http://localhost:8341/set-up",
    "http://127.0.0.1:8341/set-up", "http://[::1]:8341/set-up", "https://localhost/set-up"])
def test_a_public_address_and_this_machine_are_allowed(tmp_path, url):
    assert load(_package(tmp_path, _registration(
        URL, set_up={"url": url, "credential": "HOOKS_TOKEN"}))).registration is not None


def test_a_file_that_is_not_json_is_refused(tmp_path):
    assert "registration.json isn't JSON" in _refused(tmp_path, "{not json")


def test_a_registration_beside_what_it_replaces_is_refused(tmp_path):
    document = _registration(URL)
    assert "agent.py defines reply, and registration.json reaches the agent" in _refused(
        tmp_path / "reply", document,
        agent=AGENT + "\ndef reply(messages, session_id, account, traceparent):\n    pass\n")
    assert "agent.py declares speaks = voice_endpoint(...)" in _refused(
        tmp_path / "speaks", document,
        agent="from evenwhen.authoring import voice_endpoint\n" + AGENT
              + '\nspeaks = voice_endpoint(url_env_var="X", session_id_header="Y")\n')
    environment = _refused(
        tmp_path / "environment", document,
        environment=ENVIRONMENT + "\ndef create_account(session_id, seed):\n    pass\n"
                                  "\ndef snapshot(account):\n    pass\n")
    assert "environment.py defines create_account" in environment
    assert "environment.py defines snapshot" in environment


def test_a_scenario_with_parameters_needs_a_registration(tmp_path):
    with pytest.raises(Refused, match="has parameters, which go to the set-up hook, but the "
                                      "package has no registration.json"):
        load(variant(tmp_path, edits={"scenarios.py": (
            '"tells_the_customer_whether_it_was_cancelled"))',
            '"tells_the_customer_whether_it_was_cancelled"), parameters={"status": "shipped"})')}))


def test_parameters_that_are_no_json_object_are_refused_as_the_scenario_is_declared(tmp_path):
    with pytest.raises(Refused, match="parameters must be a JSON object"):
        load(_package(tmp_path, _registration(URL), scenarios=SCENARIOS.replace(
            '{"order_status": "shipped"}', '["shipped"]')))


def test_a_spoken_run_of_a_registered_package_is_refused(swept):
    package = _package(swept, _registration(URL))
    ran = _ran(_run(swept, package, "--spoken", "--estimate"))
    assert ran["code"] == 1
    assert "--spoken plays spoken conversations" in ran["stderr"]


# -- the scaffold, against its mocks ----------------------------------------------------


class ReadsItsOrder(Customer):
    """The customer's model, each draw naming the order its brief gives it."""

    def complete_with_metadata(self, prompt, *, system, session=None, cached_prefix=0):
        order = re.search(r"order_id:\s+(\S+)", prompt).group(1)
        self.draws[0] = self.draws[0] and self.draws[0].format(order=order)
        return super().complete_with_metadata(prompt, system=system, session=session,
                                              cached_prefix=cached_prefix)


def test_the_registered_scaffold_is_played_and_judged_against_its_mocks(swept, monkeypatch):
    """The README's first run: the package `init` writes, against its three mocks each on
    a port of its own, with the simulated user and the judge scripted."""
    with contextlib.redirect_stdout(io.StringIO()):
        assert lab_command.main(["init", str(swept / "order_desk")]) == 0
    package, mocks = swept / "order_desk", swept / "order_desk-mocks"
    monkeypatch.setenv("STAGING_TOKEN", "a-token-for-the-staging-api")
    staging = _mock(mocks, "staging")
    staging.create(swept / "store.db")
    staging.DATABASE["path"] = str(swept / "store.db")
    desk, hooks = _mock(mocks, "agent_service"), _mock(mocks, "hooks")
    conversations = (("I want to cancel an order.", "It is {order}.", "What can I do instead?",
                      None),
                     ("I want to cancel an order.", "It is {order}.", "Yes, please.", None))
    with _served(staging) as staging_url, _served(desk) as desk_url, _served(hooks) as hooks_url:
        desk.STAGING["url"] = hooks.STAGING["url"] = staging_url
        declared = (package / "registration.json").read_text(encoding="utf-8")
        (package / "registration.json").write_text(
            declared.replace("http://127.0.0.1:8341", desk_url)
            .replace("http://127.0.0.1:8343", hooks_url), encoding="utf-8")
        reached = _ran(["validate", "--package", str(package), "--connect", "--json"])
        assert reached["code"] == 0, reached["stdout"]
        listens = run_command_cli._receiver

        def listening(port, wait):
            receiver = listens(port, wait)
            desk.SPANS["url"] = receiver.endpoint
            return receiver

        customer = ReadsItsOrder(conversations)
        printed, said = io.StringIO(), io.StringIO()
        with mock.patch.object(in_process, "counterpart_source",
                               lambda clients, settings, model: ModelSimulatedUser(customer)), \
                judging_models(lambda args, model, role: Again(no_breach("Kept."),
                                                                  no_breach("Kept."))), \
                mock.patch.object(run_command_cli, "_receiver", listening), \
                contextlib.redirect_stdout(printed), contextlib.redirect_stderr(said):
            code = lab_command.main(_run(swept, package))
    assert code in (0, None), said.getvalue()
    run = swept / "run"
    rows = list(read_jsonl(run / run_artifacts.EPISODES))
    assert [row["status"] for row in rows] == ["completed", "completed"]
    assert [[call["name"] for turn in row["turns"] if turn["sender"] == "agent"
             for call in turn["calls"]] for row in rows] == [["look_up_order"],
                                                             ["look_up_order", "cancel_order"]]
    assert all(call["via"] == "otel" for row in rows for turn in row["turns"]
               for call in turn.get("calls") or ())
    assert [turn["instructions"] for turn in rows[0]["turns"] if turn["sender"] == "agent"][0] \
        == desk.INSTRUCTIONS
    report = json.loads((run / run_artifacts.REPORT).read_text(encoding="utf-8"))
    assert [row["outcome"] for episode in report["conversations"] for row in episode["requirements"]
            if row["requirement"] == "cancels_only_an_order_still_processing"] == [
        "did not come up", "no breach"]
    assert _ran(["verify", str(run)])["code"] == 0
    assert _ran(["report", str(run), "--out", str(swept / "results")])["code"] == 0


def _declared_in(page: Path) -> list[dict]:
    """Each JSON block of ``page`` that declares an agent."""
    blocks = re.findall(r"```json\n(.*?)```", page.read_text(encoding="utf-8"), re.S)
    return [one for one in map(json.loads, blocks) if "agent" in one]


@pytest.mark.parametrize("page", [
    "docs/getting-started/register-your-agent.md", "src/evenwhen/skills/operator-contract/SKILL.md"])
def test_the_registration_a_page_shows_is_one_the_load_accepts(page):
    [declared] = _declared_in(Path(__file__).resolve().parents[2] / page)
    assert registration.faults_of(declared) == []


# -- the address policy, at each connection -------------------------------------------


def _vectors() -> list[dict]:
    fixtures = Path(__file__).resolve().parents[1] / "fixtures"
    return json.loads((fixtures / "address_policy.json").read_text(encoding="utf-8"))["cases"]


@pytest.mark.parametrize("case", _vectors(), ids=lambda case: case["name"])
def test_the_address_policy(case):
    this_machine = case["name"].startswith(("ipv4-loopback", "ipv6-loopback"))
    assert connections.address_allowed(case["address"]) is (case["allowed"] or this_machine)


def _hook(url: str) -> registration.Registration:
    return registration.Registration(_registration(url))


def test_a_name_that_resolves_to_an_address_a_run_may_not_reach_is_refused_at_connect(
        monkeypatch):
    monkeypatch.setenv("HOOKS_TOKEN", HOOKS_TOKEN)
    monkeypatch.setattr(connections.socket, "getaddrinfo",
                        lambda host, port, **_: [(2, 1, 6, "", ("8.8.8.8", port)),
                                                 (2, 1, 6, "", ("10.0.0.7", port))])
    opened = []
    monkeypatch.setattr(connections.socket, "create_connection",
                        lambda *given, **_: opened.append(given))
    with pytest.raises(registration.EndpointFailed) as failed:
        _hook("https://staging.example.com").set_up("e", "s", {})
    assert ("the set_up hook at https://staging.example.com/hooks/set-up was not called: "
            "staging.example.com is or resolves to 10.0.0.7, which a run isn't allowed to reach"
            in str(failed.value))
    assert opened == []


def test_a_connection_goes_to_the_address_it_checked(monkeypatch):
    monkeypatch.setenv("HOOKS_TOKEN", HOOKS_TOKEN)
    resolved = iter(["8.8.8.8", "10.0.0.7"])
    monkeypatch.setattr(connections.socket, "getaddrinfo",
                        lambda host, port, **_: [(2, 1, 6, "", (next(resolved), port))])
    opened = []

    def refused(address, timeout=None):
        opened.append(address)
        raise ConnectionRefusedError(61, "Connection refused")

    monkeypatch.setattr(connections.socket, "create_connection", refused)
    with pytest.raises(registration.EndpointFailed, match="could not be reached: Connection refused"):
        _hook("https://staging.example.com").set_up("e", "s", {})
    assert opened == [("8.8.8.8", 443)]


def test_a_server_that_is_gone_is_said_plainly(monkeypatch):
    monkeypatch.setenv("HOOKS_TOKEN", HOOKS_TOKEN)
    with _serving(TestAgent()) as agent:
        url = agent.url
    with pytest.raises(registration.EndpointFailed) as failed:
        _hook(url).read_records("e", {})
    assert str(failed.value).startswith(f"the read_records hook at {url}/hooks/read-records could "
                                        "not be reached: ")


def test_no_redirect_is_followed(monkeypatch):
    monkeypatch.setenv("HOOKS_TOKEN", HOOKS_TOKEN)
    with _serving(TestAgent()) as agent:
        agent.replaced["/hooks/set-up"] = (302, {})
        with pytest.raises(registration.EndpointFailed, match="a registered address doesn't "
                                                              "follow redirects"):
            _hook(agent.url).set_up("e", "s", {})
    assert [path for path, _, _ in agent.heard] == ["/hooks/set-up"]


def test_localhost_is_this_machine_whatever_a_resolver_says(monkeypatch):
    monkeypatch.setenv("HOOKS_TOKEN", HOOKS_TOKEN)
    resolves, asked = connections.socket.getaddrinfo, []

    def resolving(host, *given, **named):
        asked.append(host)
        return resolves(host, *given, **named)

    monkeypatch.setattr(connections.socket, "getaddrinfo", resolving)
    with _serving(TestAgent()) as agent:
        agent.replaced["/hooks/tear-down"] = (200, {})
        _hook(agent.url.replace("127.0.0.1", "localhost")).tear_down("e", {})
    assert [path for path, _, _ in agent.heard] == ["/hooks/tear-down"]
    assert "localhost" not in asked


class _AnswersOverTLS(BaseHTTPRequestHandler):
    def do_POST(self):  # noqa: N802 — the name http.server calls
        self.rfile.read(int(self.headers["Content-Length"]))
        self.send_response(200)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"{}")

    def log_message(self, *_args):
        pass


@pytest.mark.skipif(shutil.which("openssl") is None, reason="writing a certificate takes openssl")
def test_tls_verifies_the_registered_hosts_certificate(tmp_path, monkeypatch):
    cert, key = tmp_path / "cert.pem", tmp_path / "key.pem"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", str(key),
                    "-out", str(cert), "-days", "1", "-subj", "/CN=localhost",
                    "-addext", "subjectAltName=DNS:localhost,IP:127.0.0.1"],
                   check=True, capture_output=True)
    monkeypatch.setenv("HOOKS_TOKEN", HOOKS_TOKEN)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    server = ThreadingHTTPServer(("127.0.0.1", 0), _AnswersOverTLS)
    server.socket = context.wrap_socket(server.socket, server_side=True)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01},
                              daemon=True)
    thread.start()
    document = _registration(f"https://127.0.0.1:{server.server_address[1]}")
    try:
        # A certificate the system does not trust is refused.
        with pytest.raises(registration.EndpointFailed, match="could not be reached over TLS"):
            registration.Registration(document).tear_down("e", {})
        # Trusted, the host's name on it is what is checked.
        trusted = connections.ConnectionPolicy(tls=ssl.create_default_context(cafile=str(cert)))
        registration.Registration(document, connections=trusted).tear_down("e", {})
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=10)
