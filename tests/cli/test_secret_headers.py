"""A secret header's value is written nowhere. A chat run and a spoken run,
each of one episode, are played and judged with every seat faked, the
agent reached with a credential in a secret header, and every command that
reads a run is run over them; then each again with the agent failing the
episode as it echoes the header back. No file under the directory the
commands ran in, which is also their home and holds their temporary
directory, and nothing they printed or logged, holds the credential."""
from __future__ import annotations

import contextlib
import json
import logging
import socket
import tempfile
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

import pytest

import voice_desk
from evenwhen.core.data import read_jsonl
from evenwhen.jobs import play as play_job
from evenwhen.package.loader import load
from four_files import ORDER_DESK, variant
from order_desk import Again, no_breach
from scripted_models import judging_models
from test_a_registered_agent import TestAgent
from test_a_spoken_run import RATES, SCRIPTED_JUDGING, _ran, _run, _same_load, _seats

#: The credential the secret header carries, and the part of it no other
#: text a run or a command writes holds.
TOKEN = "s3cr3t-9b3e07d6c1fa"
CREDENTIAL = f"Bearer {TOKEN}"

#: The endpoints' secret header, by the variable holding its value.
SECRET = {"Authorization": "DESK_AUTHORIZATION"}

#: The loggers of the fakes' own servers, which hear the credential as the
#: agent does: what they log is not Evenwhen's.
FAKES_LOGGERS = ("websockets.server",)

#: What the chat desk answers to each of the customer's messages.
ANSWERS = {"I'd like to cancel my order.": "Which order is it?",
           "It is W4400.": "W4400 has shipped, so it cannot be cancelled."}


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def _export_a_look_up(spans_at: str, traceparent: str) -> None:
    """A span of the desk looking order W4400 up, in the trace ``traceparent`` names, sent to
    the run listening at ``spans_at``."""
    request = urllib.request.Request(
        spans_at, method="POST", headers={"Content-Type": "application/json"},
        data=json.dumps(TestAgent.request(traceparent, "look_up_order", {"order_id": "W4400"},
                                          {"found": True})).encode())
    with urllib.request.urlopen(request, timeout=10) as answered:
        answered.read()


@contextlib.contextmanager
def _chat_desk(*, refuses: bool, spans_at: str):
    """The desk's chat endpoint on a local port, for as long as the block
    runs: its address, and the ``Authorization`` header of each request it
    is sent. It answers each message from :data:`ANSWERS`, a span of an order
    looked up sent to ``spans_at`` first, or, where it refuses, answers 401,
    saying the header it was sent and its token alone."""
    heard: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802 — the name http.server calls
            asked = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            heard.append(self.headers["Authorization"])
            if not refuses:
                _export_a_look_up(spans_at, self.headers["traceparent"])
            status, answer = ((401, {"error": f"no such key: {heard[-1]}",
                                     "token": heard[-1].split()[-1]}) if refuses
                              else (200, {"reply": ANSWERS[asked["message"]]}))
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(answer).encode())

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


def _chat_package(root):
    """The order desk, its ``reply`` the chat endpoint at ``DESK_URL`` with
    :data:`SECRET`."""
    agent = (ORDER_DESK / "agent.py").read_text(encoding="utf-8").replace(
        "from evenwhen.authoring import Reply", "from evenwhen.authoring import chat_endpoint"
    ).replace('def reply(messages, session_id, account, traceparent):\n'
              '    return Reply(text="Noted.")\n',
              'reply = chat_endpoint(url_env_var="DESK_URL", session_id_header="X-Session-Id",\n'
              '                      message_field="message", text_field="reply",\n'
              f'                      sends_history=False, secret_headers={SECRET!r})\n')
    return variant(root, files={"agent.py": agent})


@pytest.fixture
def swept(tmp_path, monkeypatch, caplog):
    """Where the commands run: ``tmp_path``, their working directory and
    their home, holding their temporary directory, the credential set, and
    every log caught from debug up."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / "tmp").mkdir()
    monkeypatch.setenv("TMPDIR", str(tmp_path / "tmp"))
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "tmp"))
    monkeypatch.setenv("DESK_AUTHORIZATION", CREDENTIAL)
    monkeypatch.setenv("EVENWHEN_MODEL_RATES",
                       f"{RATES};scripted-judge=1,0,1;scripted-customer=1,0,1")
    caplog.set_level(logging.DEBUG)
    return tmp_path


def _judging(where, package_dir, *extra):
    """``run`` of ``package_dir`` into ``where``, judged by the scripted judge alone and held
    to $50, ``extra`` its other flags and the profile's sections."""
    return _run(where, package_dir, *extra, "--judge-model", "scripted-judge", SCRIPTED_JUDGING,
                "--max-cost", "50", judged=True)


def _judged(argv, package_dir):
    """``argv`` run with the counterpart and the judge scripted, the judge
    holding every requirement, and then every command that reads the run
    over it: what each printed, the first the run's."""
    judge = Again(no_breach("The desk kept it."), no_breach("The desk kept it."))
    with judging_models(lambda args, model, role: judge):
        ran = [_ran(argv)]
    out = argv[argv.index("--out-dir") + 1]
    [row] = read_jsonl(f"{out}/episodes.jsonl")
    for command in (["show", out], ["show", out, "--conversation", row["episode"]],
                    ["verify", out], ["recheck", out, "--package", str(package_dir)],
                    ["show", out, "--cost"], ["show"],
                    ["validate", "--package", str(package_dir)]):
        ran.append(_ran(command))
    return ran, row


def _held_nowhere(root, ran, capfd, caplog):
    """Every command of ``ran`` but the run exited 0, and no file under
    ``root``, nothing any of them printed, nothing printed past them, and no
    log but the fakes' holds the credential."""
    assert [one["code"] for one in ran[1:]] == [0] * len(ran[1:]), ran
    assert [path for path in root.rglob("*")
            if path.is_file() and TOKEN.encode() in path.read_bytes()] == []
    printed = capfd.readouterr()
    assert [text for one in ran for text in (one["stdout"], one["stderr"]) if TOKEN in text] == []
    assert TOKEN not in printed.out and TOKEN not in printed.err
    logged = [logging.Formatter().format(record) for record in caplog.records
              if record.name not in FAKES_LOGGERS]
    assert [line for line in logged if TOKEN in line] == []


@pytest.mark.parametrize("refuses", [False, True])
def test_a_chat_run_writes_a_secret_headers_value_nowhere(swept, monkeypatch, capfd, caplog,
                                                         refuses):
    package_dir = _chat_package(swept / "package")
    port = _free_port()
    with _chat_desk(refuses=refuses, spans_at=f"http://127.0.0.1:{port}/v1/traces") as (
            url, heard):
        monkeypatch.setenv("DESK_URL", url)
        ran, row = _judged(_judging(swept / "chat", package_dir,
                                    {"tracing": {"otlp_port": port}}), package_dir)
    assert heard and set(heard) == {CREDENTIAL}
    assert ran[0]["code"] == 0, ran[0]["stderr"]
    if refuses:
        # The agent failed its one episode, so nothing was decided.
        assert ('the agent answered 401: {"error": "no such key: [redacted]", "token": '
                '"[redacted]"}' in row["turns"][-1]["reason"])
    else:
        assert row["status"] == "completed"
    _held_nowhere(swept, ran, capfd, caplog)


def test_a_chat_endpoint_with_nothing_listening_refuses_the_run(swept, monkeypatch):
    package_dir = _chat_package(swept / "package")
    port = _free_port()
    monkeypatch.setenv("DESK_URL", f"http://127.0.0.1:{port}/chat")
    ran = _ran(_judging(swept / "chat", package_dir))
    assert ran["code"] == 1
    assert (f"the agent at http://127.0.0.1:{port}/chat, from DESK_URL, could not be reached"
            in ran["stderr"])
    assert not (swept / "chat" / "run").exists()


@pytest.mark.parametrize("refuses", [False, True])
def test_a_spoken_run_writes_a_secret_headers_value_nowhere(swept, monkeypatch, capfd, caplog,
                                                           refuses):
    package_dir = voice_desk.package(swept / "package", secret_headers=SECRET)
    accounts = load(package_dir).environment.create_account.__globals__["_ACCOUNTS"]
    with voice_desk.the_desk(accounts, monkeypatch) as (desk, live, transcription), \
            mock.patch.object(play_job, "load_package", lambda path, *_, **__: _same_load(path, accounts)):
        desk.echoes = "close" if refuses else None
        ran, row = _judged(_judging(swept / "spoken", package_dir, *_seats(live, transcription)),
                           package_dir)
    assert [one["authorization"] for one in desk.headers] == [CREDENTIAL]
    assert ran[0]["code"] == 0, ran[0]["stderr"]
    if refuses:
        # The agent failed its one episode, so nothing was decided.
        assert ("did not open: received 4001 (private use) no such key: [redacted] "
                "([redacted])" in row["turns"][-1]["reason"])
    else:
        assert ran[0]["code"] == 0, ran[0]["stderr"]
        assert row["status"] == "completed"
    _held_nowhere(swept, ran, capfd, caplog)
