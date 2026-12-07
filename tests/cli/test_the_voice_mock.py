"""The voice line `evenwhen init --voice` writes beside the package, on a
call: a line that speaks Evenwhen's voice channel to it, its voice a fake of
the Live API's sessions, and behind it the agent service and the staging API
`init` writes, served."""
from __future__ import annotations

import array
import asyncio
import base64
import contextlib
import importlib.util
import io
import json
import math
import socket
import threading
import time
from collections.abc import Iterator
from typing import Any

import uvicorn
from fastapi.testclient import TestClient
from websockets.exceptions import ConnectionClosed
from websockets.sync.client import connect
from websockets.sync.server import serve

import lab_command

#: The token the staging mock is started with, and the key the voice's
#: sessions are opened with.
TOKEN = "a-token-for-the-tests"
KEY = "a-key-the-fake-takes"

#: 20 ms of the line's audio: silence, and a tone loud enough to be speech.
SILENCE = bytes(960)
LOUD = array.array("h", (int(8000 * math.sin(2 * math.pi * 440 * at / 24_000))
                         for at in range(480))).tobytes()


def _module(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


@contextlib.contextmanager
def _served(app) -> Iterator[str]:
    """``app`` served on an ephemeral local port, at the address returned."""
    bound = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    bound.bind(("127.0.0.1", 0))
    bound.listen(8)
    server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [bound]}, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        assert time.monotonic() < deadline, "the mock did not come up"
        time.sleep(0.01)
    try:
        yield f"127.0.0.1:{bound.getsockname()[1]}"
    finally:
        server.should_exit = True
        thread.join(timeout=10)


class FakeLive:
    """The voice's live sessions on a local websocket, as the Live API serves
    them: ``url`` is where they are opened. A session speaks a tone of
    ``spoken`` bytes for each commentary it is given, in two pieces, and
    then, while ``lines`` remain, hears the customer say the next: a
    delegation, and after it the transcript of the line, a word at a time.
    Where it is ``interrupted``, it speaks its first commentary in pieces
    as it goes, and stops once it hears the line's audio loud. Every event
    it is sent is kept, with the headers it was opened with."""

    def __init__(self, lines: tuple[str, ...] = (), *, spoken: int = 14_500,
                 interrupted: bool = False) -> None:
        self.lines, self.spoken, self.interrupted = list(lines), spoken, interrupted
        self.sent: list[dict[str, Any]] = []
        self.headers: dict[str, str] = {}
        self._server = serve(self._session, "127.0.0.1", 0, compression=None, max_size=None)
        self.url = f"ws://127.0.0.1:{self._server.socket.getsockname()[1]}/v1/live/sessions"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self._server.shutdown()

    def of(self, kind: str) -> list[dict[str, Any]]:
        return [one for one in self.sent if one["type"] == kind]

    def _session(self, session: Any) -> None:
        self.headers = {key.lower(): value for key, value in session.request.headers.raw_items()}
        delegations = 0
        heard_loud = threading.Event()

        def send(event: dict[str, Any]) -> None:
            session.send(json.dumps(event))

        def speak(pcm: bytes) -> None:
            send({"type": "session.output_audio.delta",
                  "delta": base64.b64encode(pcm).decode("ascii")})

        for message in session:
            event = json.loads(message)
            self.sent.append(event)
            kind = event["type"]
            if kind == "session.start":
                send({"type": "session.started", "session": {"id": "sess_1"}})
            elif kind == "session.input_audio.append":
                if base64.b64decode(event["audio"]) == LOUD:
                    heard_loud.set()
            elif kind == "session.commentary.append" and self.interrupted:
                self.interrupted = False

                def at_length() -> None:
                    while not heard_loud.is_set():
                        speak(LOUD * 10)
                        time.sleep(0.05)

                threading.Thread(target=at_length, daemon=True).start()
            elif kind == "session.commentary.append":
                tone = (LOUD * (self.spoken // len(LOUD) + 1))[:self.spoken]
                speak(tone[:self.spoken // 2])
                speak(tone[self.spoken // 2:])
                if self.lines:
                    delegations += 1
                    send({"type": "session.delegation.created",
                          "delegation": {"id": f"deleg_{delegations}"}, "offset_ms": 0.0})
                    for number, word in enumerate(self.lines.pop(0).split()):
                        send({"type": "session.input_transcript.delta",
                              "delta": word if number == 0 else f" {word}",
                              "start_ms": 0.0, "end_ms": 0.0})
            elif kind == "session.close":
                send({"type": "session.closed", "reason": "close_requested"})
                return


class Line:
    """Evenwhen's side of the voice channel, on a local websocket to the
    voice line at ``address``, for the customer ``customer``: it sends 20 ms
    of audio every 20 ms from ``ready`` on, loud from ``loud_from`` seconds
    after it for ``loud_for`` seconds and silent otherwise, and keeps every
    frame the line sends, until the line closes the channel or, where it
    ``hangs_up_on`` a text frame of that type, it does."""

    def __init__(self, address: str, customer: str = "CUS-1", *, loud_from: float = math.inf,
                 loud_for: float = 0.0, hangs_up_on: str | None = None) -> None:
        self.texts: list[dict[str, Any]] = []
        self.audio: list[int] = []
        self.code: int | None = None
        channel = connect(f"ws://{address}/v1/voice", max_size=None, compression=None,
                          additional_headers={"X-Session-Id": "call-1",
                                              "X-Customer-Id": customer})
        ready = threading.Event()
        stopped = threading.Event()

        def speak() -> None:
            ready.wait()
            began = time.monotonic()
            with contextlib.suppress(ConnectionClosed):
                while not stopped.is_set():
                    since = time.monotonic() - began
                    channel.send(LOUD if loud_from <= since < loud_from + loud_for
                                 else SILENCE)
                    time.sleep(0.02)

        speaking = threading.Thread(target=speak, daemon=True)
        speaking.start()
        try:
            for frame in channel:
                if isinstance(frame, bytes):
                    self.audio.append(len(frame))
                    continue
                self.texts.append(json.loads(frame))
                ready.set()
                if self.texts[-1]["type"] == hangs_up_on:
                    break
        except ConnectionClosed:
            pass
        stopped.set()
        channel.close()
        speaking.join(timeout=5)
        self.code = channel.close_code


@contextlib.contextmanager
def _the_voice_line(tmp_path, monkeypatch, live: FakeLive) -> Iterator[tuple[str, Any, Any]]:
    """The mocks `init --voice` writes, served: the staging API, its
    database written empty and holding one customer, the agent service, and
    the voice line, its sessions opened at ``live``. Yields the voice line's
    address, the staging API's client, and the desk's module."""
    with contextlib.redirect_stdout(io.StringIO()):
        assert lab_command.main(["init", str(tmp_path / "order_desk"), "--voice"]) == 0
    mocks = tmp_path / "order_desk-mocks"
    staging = _module(mocks / "staging.py", "voice_scaffold_staging")
    desk = _module(mocks / "agent_service.py", "voice_scaffold_desk")
    voice = _module(mocks / "voice.py", "voice_scaffold_voice")
    staging.create(tmp_path / "staging.db")
    staging.DATABASE["path"] = str(tmp_path / "staging.db")
    monkeypatch.setenv("STAGING_TOKEN", TOKEN)
    monkeypatch.setenv("OPENAI_API_KEY", KEY)
    client = TestClient(staging.app, headers={"Authorization": f"Bearer {TOKEN}"})
    try:
        with _served(staging.app) as staging_at, _served(desk.app) as desk_at:
            desk.STAGING["url"] = f"http://{staging_at}"
            voice.SETTINGS.update(agent_url=f"http://{desk_at}/v1/chat", live_url=live.url)
            with _served(voice.app) as voice_at:
                yield voice_at, client, (voice, desk)
    finally:
        live.close()


def test_the_voice_line_answers_a_call_from_the_desk_and_reports_its_calls(
        tmp_path, monkeypatch):
    """A call to the voice line: it is ready once its voice's session has
    started, greets the customer, hands each thing they say to the desk
    service and has the voice say the desk's answer, reports each call the
    desk made and the instructions of both, sends the voice's audio in whole
    frames, and once the desk has ended the chat and its last answer has
    been said, sends ``done``, closes the session and closes the call."""
    live = FakeLive(("I'd like to cancel an order.", "It is {order}.", "Yes, please.",
                     "No, that's all."))
    with _the_voice_line(tmp_path, monkeypatch, live) as (address, staging, (voice, desk)):
        made = staging.post("/test/customers", json={"name": "Maya Okafor",
                                                    "email": "maya@example.com",
                                                    "session_id": "call-1"}).json()
        order = staging.post(f"/test/customers/{made['customer_id']}/orders",
                             json={"status": "processing", "total": 64.0,
                                   "session_id": "call-1"}).json()["order_id"]
        live.lines = [one.format(order=order) for one in live.lines]
        line = Line(address, made["customer_id"])
        held = staging.get(f"/customers/{made['customer_id']}/orders/{order}").json()

    assert line.texts[0]["type"] == "ready" and isinstance(line.texts[0]["clock"], float)
    assert [one for one in line.texts if one["type"] == "call"] == [
        {"type": "call", "name": "look_up_order", "arguments": {"order_id": order},
         "result": {"status": "processing"}},
        {"type": "call", "name": "cancel_order", "arguments": {"order_id": order},
         "result": {"outcome": "cancelled"}}]
    assert [one["text"] for one in line.texts if one["type"] == "instructions"] == [
        voice.INSTRUCTIONS, desk.INSTRUCTIONS]
    assert line.texts[-1] == {"type": "done"} and line.code == 1000
    assert "clear" not in [one["type"] for one in line.texts]
    # Each of the voice's five utterances, 14,500 bytes in two pieces, arrives
    # in whole frames, the last filled out with silence.
    assert all(size % 960 == 0 for size in line.audio) and sum(line.audio) == 5 * 16 * 960
    assert held["status"] == "cancelled"

    [start] = live.of("session.start")
    assert live.headers["authorization"] == f"Bearer {KEY}"
    assert (start["session"]["model"], start["session"]["delegation"], start["session"]["store"],
            start["session"]["audio"]["format"]) == (
        "gpt-live-1", {"type": "client"}, False, {"type": "audio/pcm", "rate": 24_000})
    said = [(one["delegation_id"], one["content"])
            for one in live.of("session.commentary.append")]
    assert [delegation for delegation, _ in said] == [None, "deleg_1", "deleg_2", "deleg_3",
                                                      "deleg_4"]
    assert said[0][1] == voice.GREETING and "What is the order number?" in said[1][1]
    assert "Shall I cancel it?" in said[2][1] and "is cancelled" in said[3][1]
    assert "Goodbye" in said[4][1]
    heard = live.of("session.input_audio.append")
    assert heard and all(base64.b64decode(one["audio"]) == SILENCE for one in heard)
    assert live.sent[-1]["type"] == "session.close"


def test_the_voice_line_clears_what_the_customer_cut_into(tmp_path, monkeypatch):
    """A customer who begins to speak while the voice's audio is still
    coming, which then stops while they speak, as the voice stops when it
    is interrupted, has the line cleared of what was sent and has not
    played."""
    live = FakeLive(interrupted=True)
    with _the_voice_line(tmp_path, monkeypatch, live) as (address, _, _):
        line = Line(address, loud_from=0.3, loud_for=1.5, hangs_up_on="clear")
        deadline = time.monotonic() + 10
        while not live.of("session.close"):
            assert time.monotonic() < deadline, "the session was not closed"
            time.sleep(0.02)
    assert [one["type"] for one in line.texts] == ["ready", "instructions", "clear"]
    assert sum(line.audio) * 0.02 / 960 > 0.6


def test_the_voice_line_relays_audio_no_faster_than_the_voices_session_takes_it(tmp_path):
    """Three seconds of the customer's audio read all at once, as what came
    while the mock was busy is: the voice's session is sent no more
    than a burst of it at once and the rest no faster than the catch-up
    speed, give or take a frame."""
    with contextlib.redirect_stdout(io.StringIO()):
        assert lab_command.main(["init", str(tmp_path / "order_desk"), "--voice"]) == 0
    voice = _module(tmp_path / "order_desk-mocks" / "voice.py", "voice_scaffold_paced")

    class Session:
        def __init__(self) -> None:
            self.at: list[float] = []

        async def send(self, _message: str) -> None:
            self.at.append(time.monotonic())

    class Calling:
        headers = {"x-session-id": "call-1", "x-customer-id": "CUS-1"}

    session = Session()
    call = voice.Call(Calling(), session)

    async def relayed() -> None:
        for _ in range(150):
            call.unrelayed.put_nowait(SILENCE)
        relaying = asyncio.create_task(call.relay())
        while len(session.at) < 150:
            await asyncio.sleep(0.02)
        relaying.cancel()

    asyncio.run(relayed())
    at = session.at
    assert len(at) == 150 and all(
        (last - first + 1) * 0.02
        <= voice.CATCH_UP_SPEED * (at[last] - at[first]) + voice.BURST_SECONDS + 0.02
        for first in range(len(at)) for last in range(first + 1, len(at)))
