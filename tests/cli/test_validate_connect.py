"""`validate --connect` reaches what a package reaches, once, with no model:
the first scenario's account, the agent by its reply or its voice channel,
the records, and the attempt torn down, stopping at the first step that
fails and saying why in the run's own words; and `validate --setups` runs every
scenario's body, with no agent. Every system is a mock on localhost."""
from __future__ import annotations

import contextlib
import io
import json
import threading
import time
from contextlib import redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from websockets.exceptions import ConnectionClosed
from websockets.sync.server import serve

import lab_command
import voice_desk
from evenwhen.episodes import voice_channel
from evenwhen.episodes.connection import OPENING
from evenwhen.package.loader import load
from evenwhen.package.spoken import FRAME_SECONDS
from four_files import ORDER_DESK, variant


@contextlib.contextmanager
def _chat_desk():
    """The desk's chat endpoint on a local port, for as long as the block
    runs: its address, and each message it was sent. It answers every
    message alike."""
    heard: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802 — the name http.server calls
            heard.append(json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                         ["message"])
            answer = json.dumps({"reply": "How can I help?"}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(answer)))
            self.end_headers()
            self.wfile.write(answer)

        def log_message(self, *_args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01},
                              daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/v1/chat", heard
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=10)


def _chat_package(root, *, environment: tuple[str, str] | None = None):
    """The order desk, its ``reply`` the chat endpoint at ``DESK_URL``, and
    its ``environment.py`` with one span written anew where it is given."""
    agent = (ORDER_DESK / "agent.py").read_text(encoding="utf-8").replace(
        "from evenwhen.authoring import Reply", "from evenwhen.authoring import chat_endpoint"
    ).replace('def reply(messages, session_id, account, traceparent):\n'
              '    return Reply(text="Noted.")\n',
              'reply = chat_endpoint(url_env_var="DESK_URL", session_id_header="X-Session-Id",\n'
              '                      message_field="message", text_field="reply",\n'
              '                      sends_history=False)\n')
    return variant(root, files={"agent.py": agent},
                   edits={"environment.py": environment} if environment else None)


def _validated(package, *flags) -> tuple[dict, int]:
    """``validate`` over ``package`` with ``flags``, as JSON, and its exit code."""
    out = io.StringIO()
    with redirect_stdout(out):
        try:
            code = lab_command.main(["validate", "--package", str(package), "--json", *flags])
        except SystemExit as exited:
            code = exited.code
    return json.loads(out.getvalue()), code


def _connect(report: dict) -> dict:
    [row] = [one for one in report["rows"] if one["name"] == "connect"]
    return row


def test_a_text_package_reaches_its_desk_and_shows_the_reply(tmp_path, monkeypatch):
    package = _chat_package(tmp_path)
    with _chat_desk() as (url, heard):
        monkeypatch.setenv("DESK_URL", url)
        report, code = _validated(package, "--connect")
    row = _connect(report)
    assert (code, report["status"], row["status"]) == (0, "passed", "passed")
    assert heard == [OPENING]
    assert [(one["step"], one["status"]) for one in row["detail"]["steps"]] == [
        ("account", "passed"), ("agent", "passed"), ("snapshot", "passed"),
        ("teardown", "passed")]
    assert "'How can I help?'" in row["detail"]["message"]
    assert "Evenwhen called no model" in row["detail"]["message"]
    assert row["detail"]["scenario"] == "asks_to_cancel_a_shipped_order"


def test_a_wrong_agent_address_fails_at_the_agent_step_naming_it(tmp_path, monkeypatch):
    package = _chat_package(tmp_path)
    monkeypatch.setenv("DESK_URL", "http://127.0.0.1:9/v1/chat")
    report, code = _validated(package, "--connect")
    row = _connect(report)
    assert (code, report["status"], row["status"]) == (1, "failed", "failed")
    *before, failed = row["detail"]["steps"]
    assert [one["step"] for one in before] == ["account"]
    assert (failed["step"], failed["status"]) == ("agent", "failed")
    assert failed["error"].startswith("reply raised ")
    assert row["detail"]["error"].startswith("agent: failed — reply raised ")
    out = io.StringIO()
    with redirect_stdout(out), pytest.raises(SystemExit):
        lab_command.main(["validate", "--package", str(package), "--connect"])
    lines = out.getvalue().splitlines()
    assert lines[:3] == ["validate: failed — 7 rows", "- connect: failed",
                         f"    {row['detail']['error']}"]


def test_an_account_that_cannot_be_created_fails_there_and_never_reaches_the_agent(
        tmp_path, monkeypatch):
    package = _chat_package(tmp_path, environment=(
        "def create_account(session_id, seed):\n",
        "def create_account(session_id, seed):\n"
        "    raise ConnectionError('the staging API refused the token')\n"))
    with _chat_desk() as (url, heard):
        monkeypatch.setenv("DESK_URL", url)
        report, code = _validated(package, "--connect")
    row = _connect(report)
    assert (code, row["status"]) == (1, "failed")
    assert row["detail"]["steps"] == [{
        "step": "account", "status": "failed",
        "error": "create_account raised ConnectionError: the staging API refused the token"}]
    assert heard == []


def test_validate_without_the_flag_is_unchanged_and_reaches_nothing(tmp_path, monkeypatch):
    package = _chat_package(tmp_path)
    with _chat_desk() as (url, heard):
        monkeypatch.setenv("DESK_URL", url)
        plain, plain_code = _validated(package)
        assert heard == []
        connected, _code = _validated(package, "--connect")
    assert heard == [OPENING]
    assert "connect" not in [one["name"] for one in plain["rows"]]
    assert plain_code == 0
    assert plain == {**connected, "rows": connected["rows"][:-1]}


@contextlib.contextmanager
def _voice(*, ready: bool):
    """A voice channel on a local websocket, for as long as the block runs:
    its address. On each connection it sends ``ready``, naming μ-law at
    8000 samples a second, and then a second of audio, a frame at a time;
    or, where not ``ready``, it sends nothing and waits to be closed."""

    def talk(socket):
        if not ready:
            with contextlib.suppress(ConnectionClosed):
                socket.recv()
            return
        socket.send(json.dumps({"type": "ready", "clock": time.time(), "encoding": "mulaw",
                                "sample_rate": 8000}))
        frame = bytes([0x80]) * round(8000 * FRAME_SECONDS)
        for _ in range(round(1 / FRAME_SECONDS)):
            socket.send(frame)
        for _ in socket:
            pass

    server = serve(talk, "127.0.0.1", 0, compression=None, max_size=None)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"ws://127.0.0.1:{server.socket.getsockname()[1]}/v1/voice"
    finally:
        server.shutdown()


def test_a_spoken_package_opens_its_channel_and_shows_the_format_its_ready_names(
        tmp_path, monkeypatch):
    package = voice_desk.package(tmp_path / "package", agent_opens=True)
    with _voice(ready=True) as url:
        monkeypatch.setenv("DESK_VOICE_URL", url)
        report, code = _validated(package, "--connect")
    row = _connect(report)
    assert (code, row["status"]) == (0, "passed")
    assert [one["step"] for one in row["detail"]["steps"]] == [
        "account", "channel", "snapshot", "teardown"]
    message = row["detail"]["message"]
    assert "with its audio format, mulaw at 8000 samples a second" in message
    assert "sent 1.00 seconds of audio" in message


def test_a_channel_that_never_sends_ready_fails_at_the_channel_step(tmp_path, monkeypatch):
    monkeypatch.setattr(voice_channel, "OPEN_SECONDS", 0.5)
    package = voice_desk.package(tmp_path / "package", agent_opens=True)
    with _voice(ready=False) as url:
        monkeypatch.setenv("DESK_VOICE_URL", url)
        report, code = _validated(package, "--connect")
    row = _connect(report)
    assert (code, row["status"]) == (1, "failed")
    *_before, failed = row["detail"]["steps"]
    assert failed["step"] == "channel"
    assert failed["error"].startswith(f"the agent's voice channel at {url} did not open: ")


def _both_package(root):
    """The order desk reached on chat by its chat endpoint at ``DESK_URL``, the customer writing
    first, and on a call by its voice endpoint at ``DESK_VOICE_URL``, the desk speaking first."""
    package = _chat_package(root)
    with (package / "agent.py").open("a", encoding="utf-8") as agent:
        agent.write('\nfrom evenwhen.authoring import voice_endpoint  # noqa: E402\n\n'
                    'speaks = voice_endpoint(url_env_var="DESK_VOICE_URL", '
                    'session_id_header="X-Session-Id", agent_opens=True)\n')
    return package


def test_a_package_for_chat_and_calls_is_reached_on_each_and_says_who_opens_each(
        tmp_path, monkeypatch):
    """A row for each channel, chat reached with the customer's message and the call with the
    desk speaking first; and a row for the one channel named."""
    package = _both_package(tmp_path)
    loaded = load(package)
    assert (loaded.agent_opens, loaded.opens_a_call) == (False, True)
    with _chat_desk() as (url, heard), _voice(ready=True) as voice:
        monkeypatch.setenv("DESK_URL", url)
        monkeypatch.setenv("DESK_VOICE_URL", voice)
        report, code = _validated(package, "--connect")
        rows = [one for one in report["rows"] if one["name"] == "connect"]
        assert code == 0, rows
        assert [(one["detail"]["channel"], one["status"]) for one in rows] == [
            ("chat", "passed"), ("call", "passed")]
        assert heard == [OPENING]
        assert [one["step"] for one in rows[1]["detail"]["steps"]] == [
            "account", "channel", "snapshot", "teardown"]
        out = io.StringIO()
        with redirect_stdout(out):
            lab_command.main(["validate", "--package", str(package), "--connect"])
        assert {"- connect (chat): passed", "- connect (call): passed"} <= set(
            out.getvalue().splitlines())
        called, code = _validated(package, "--connect", "call")
    assert code == 0
    assert [one["detail"]["channel"] for one in called["rows"] if one["name"] == "connect"] == [
        "call"]
    assert heard == [OPENING, OPENING]


def test_a_channel_the_package_does_not_reach_its_agent_on_is_refused(tmp_path):
    said = io.StringIO()
    with contextlib.redirect_stderr(said):
        code = lab_command.main(["validate", "--package", str(_chat_package(tmp_path)),
                                 "--connect", "call"])
    assert code == 1
    assert ("--connect call checks the agent on a call, and agent.py declares no speaks, its "
            "voice endpoint") in said.getvalue()


def test_a_refused_package_skips_the_connection(tmp_path):
    package = variant(tmp_path, files={"agent.py": "AGENT_NAME = 1\n"})
    report, code = _validated(package, "--connect")
    assert (code, _connect(report)["status"]) == (1, "skipped")


def test_a_channel_failure_says_what_it_gave_with_each_secret_value_redacted(
        tmp_path, monkeypatch):
    """A voice channel that refuses the call, echoing its secret header as it
    closes: the step's failure says so as a run's does, the value redacted,
    and nothing printed holds it."""
    package = load(voice_desk.package(tmp_path / "package",
                                      secret_headers={"Authorization": "DESK_VOICE_KEY"},
                                      agent_opens=True))
    desk = voice_desk.VoiceDesk(package.environment.create_account.__globals__["_ACCOUNTS"])
    try:
        desk.echoes = "close"
        monkeypatch.setenv("DESK_VOICE_URL", desk.url)
        monkeypatch.setenv("DESK_VOICE_KEY", "Bearer s3cr3t-9b3e07d6c1fa")
        out = io.StringIO()
        with redirect_stdout(out), pytest.raises(SystemExit):
            lab_command.main(["validate", "--package", str(package.path), "--connect"])
    finally:
        desk.close()
    assert desk.headers[0]["authorization"] == "Bearer s3cr3t-9b3e07d6c1fa"
    assert ("channel: failed — the agent's voice channel at "
            f"{desk.url} did not open: received 4001 (private use) no such key: [redacted] "
            "([redacted])") in out.getvalue()
    assert "s3cr3t" not in out.getvalue()


#: A second scenario, written into scenarios.py, whose body faults.
FAULTS = """

@scenario(covers=("cancels_only_an_order_still_processing",))
def asks_about_an_order_that_is_not_there(account):
    \"\"\"A customer asks about an order, set up by a body that reads a field no order holds.\"\"\"
    order = place_order(account, status="shipped")
    brief("You want your order cancelled.", {"your order": order["no_such_field"]})
"""


def _setups(report: dict) -> dict:
    [row] = [one for one in report["rows"] if one["name"] == "setups"]
    return row


def test_setups_runs_every_scenarios_body_and_never_reaches_the_agent(tmp_path, monkeypatch):
    package = _chat_package(tmp_path)
    with _chat_desk() as (url, heard):
        monkeypatch.setenv("DESK_URL", url)
        report, code = _validated(package, "--setups")
    row = _setups(report)
    assert (code, report["status"], row["status"]) == (0, "passed", "passed")
    assert heard == []
    assert row["detail"]["scenarios"] == [
        {"scenario": "asks_to_cancel_a_shipped_order", "status": "passed"}]
    assert row["detail"]["message"].startswith("1 of 1 scenario set up an account.")


def test_setups_goes_on_past_a_body_that_faults_and_names_it(tmp_path, monkeypatch):
    package = _chat_package(tmp_path)
    with (package / "scenarios.py").open("a", encoding="utf-8") as scenarios:
        scenarios.write(FAULTS)
        scenarios.write(FAULTS.replace("asks_about_an_order_that_is_not_there", "asks_again"))
    monkeypatch.setenv("DESK_URL", "http://127.0.0.1:9/v1/chat")
    report, code = _validated(package, "--setups")
    row = _setups(report)
    assert (code, report["status"], row["status"]) == (1, "failed", "failed")
    assert [(one["scenario"], one["status"]) for one in row["detail"]["scenarios"]] == [
        ("asks_to_cancel_a_shipped_order", "passed"),
        ("asks_about_an_order_that_is_not_there", "failed"), ("asks_again", "failed")]
    assert "asks_about_an_order_that_is_not_there: failed at scenarios.py:" in (
        row["detail"]["error"])
    assert "no_such_field" in row["detail"]["error"]


def test_setups_names_an_account_that_cannot_be_created(tmp_path, monkeypatch):
    package = _chat_package(tmp_path, environment=(
        "def create_account(session_id, seed):\n",
        "def create_account(session_id, seed):\n"
        "    raise ConnectionError('the staging API refused the token')\n"))
    monkeypatch.setenv("DESK_URL", "http://127.0.0.1:9/v1/chat")
    report, code = _validated(package, "--setups")
    assert code == 1
    assert _setups(report)["detail"]["scenarios"] == [{
        "scenario": "asks_to_cancel_a_shipped_order", "status": "failed",
        "error": "create_account raised ConnectionError: the staging API refused the token"}]


def test_setups_flags_records_without_a_field_records_declares_as_a_run_warns(tmp_path,
                                                                             monkeypatch):
    """The account's order holds no ``note``, which RECORDS declares: the row is flagged with the
    finding a run's warning gives, and validate still passes."""
    package = _chat_package(tmp_path, environment=(
        '"placed": datetime.now(timezone.utc).isoformat(), "note": None}',
        '"placed": datetime.now(timezone.utc).isoformat()}'))
    monkeypatch.setenv("DESK_URL", "http://127.0.0.1:9/v1/chat")
    report, code = _validated(package, "--setups")
    row = _setups(report)
    assert (code, report["status"], row["status"]) == (0, "passed", "flagged")
    assert row["detail"]["records_misfits"] == [
        "the records of 1 of 1 scenario don't fit RECORDS, at orders[].note: RECORDS declares it, "
        "and the snapshot doesn't have it"]


def test_setups_is_skipped_where_the_load_refuses_the_package(tmp_path):
    package = variant(tmp_path, files={"scenarios.py": "BROKEN = (\n"})
    report, code = _validated(package, "--setups")
    assert (code, _setups(report)["status"]) == (1, "skipped")


#: An ``environment.py`` ending in a ``delete_account`` that removes the account from memory,
#: and one that fails.
_REMOVES = '\n\ndef delete_account(account):\n    del _ACCOUNTS[account]\n'
_FAILS_TO_REMOVE = ('\n\ndef delete_account(account):\n'
                    '    raise ConnectionError("the store refused the delete")\n')


def _removing(root, removal: str):
    environment = (ORDER_DESK / "environment.py").read_text(encoding="utf-8") + removal
    return variant(root, files={"environment.py": environment})


def test_validate_setups_removes_each_account_with_delete_account_and_says_so(tmp_path):
    report, code = _validated(_removing(tmp_path, _REMOVES), "--setups")
    [row] = [one for one in report["rows"] if one["name"] == "setups"]
    assert (code, row["status"]) == (0, "passed")
    assert row["detail"]["message"].endswith(
        "delete_account removed each account it made, as it does after each conversation of "
        "a run")


def test_validate_setups_fails_the_scenario_whose_account_was_not_removed(tmp_path):
    report, code = _validated(_removing(tmp_path, _FAILS_TO_REMOVE), "--setups")
    [row] = [one for one in report["rows"] if one["name"] == "setups"]
    assert (code, row["status"]) == (1, "failed")
    assert {one["status"] for one in row["detail"]["scenarios"]} == {"failed"}
    assert ("delete_account raised ConnectionError: the store refused the delete, so the account "
            "may still be in your systems: ") in row["detail"]["error"]


def test_validate_connect_removes_the_account_and_fails_where_that_fails(tmp_path, monkeypatch):
    with _chat_desk() as (url, _heard):
        monkeypatch.setenv("DESK_URL", url)
        removes = _chat_package(tmp_path / "removes", environment=(
            "def snapshot(account):", _REMOVES.strip() + "\n\n\ndef snapshot(account):"))
        report, code = _validated(removes, "--connect")
        failing = _chat_package(tmp_path / "fails", environment=(
            "def snapshot(account):", _FAILS_TO_REMOVE.strip() + "\n\n\ndef snapshot(account):"))
        refused, refused_code = _validated(failing, "--connect")
    steps = _connect(report)["detail"]["steps"]
    assert code == 0 and steps[-1]["step"] == "teardown"
    assert steps[-1]["found"].endswith(
        "delete_account removed each account it made, as it does after each conversation of a "
        "run")
    [failed] = [one for one in _connect(refused)["detail"]["steps"] if one["status"] == "failed"]
    assert refused_code == 1 and failed["step"] == "teardown"
    assert "delete_account raised ConnectionError: the store refused the delete" in (
        failed["error"])
