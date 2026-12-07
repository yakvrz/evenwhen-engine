"""The agent's line carried as messages, for a call conducted on one side and an agent reached
only from the other, so whatever carries the call's texts carries the line too.

The side that conducts the call holds :class:`CarriedLine`, an
:class:`~evenwhen.episodes.agent_line.AgentLine` whose far end is reached by messages. The side
that reaches the agent runs :class:`LineCarrier`, which holds the line itself, such as a
:class:`~evenwhen.episodes.voice_channel.ChannelLine`, and answers those messages.

Messages to the side that reaches the agent are the texts :data:`CONNECT` and :data:`CLOSE`,
and binary frames, audio to send the agent. Messages back are texts, each one of::

    {"line": {"connected": {"offset", "audio": {"encoding", "sample_rate"}, "opened"}}}
    {"line": {"unconnected": <why>}}
    {"line": {"text": {"frame": <a text frame the agent sent>, "at": <when it was taken>}}}
    {"line": {"sent": <when a frame of audio was sent to the agent>}}
    {"line": {"closed": {"normal": <bool>}}}

and binary frames, audio the agent sent: when it was taken, a big-endian 8-byte float, then the
audio. ``audio`` is the format of the agent's audio
(:class:`~evenwhen.episodes.agent_audio.AgentAudio`), as its ``ready`` names it. Every time is
Unix time on the clock of the side that reaches the agent, as the line takes it there
(:class:`~evenwhen.episodes.agent_line.Received`, :class:`~evenwhen.episodes.agent_line.Sent`), so
the side that conducts the call places the call's audio by when it reached and left the agent,
whatever the messages take to cross.
"""
from __future__ import annotations

import json
import struct
import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from evenwhen.core.json_contracts import parse_json_object, require_exact_fields
from evenwhen.episodes.agent_audio import AgentAudio
from evenwhen.episodes.agent_line import AgentLine, Closed, Connected, Received, Sent
from evenwhen.episodes.voice_channel import CHANNEL_WAIT_SECONDS, OPEN_SECONDS
from evenwhen.package.spoken import FRAME_SECONDS

#: Connect the agent's line, and answer whether it connected.
CONNECT = '{"line": "connect"}'
#: Close the agent's line.
CLOSE = '{"line": "close"}'

#: How long the conducting side waits for the answer to :data:`CONNECT`: as long as the far side
#: waits for the channel and its ``ready``, and an opening's wait more for the messages to cross.
CONNECT_SECONDS = CHANNEL_WAIT_SECONDS + OPEN_SECONDS

#: A message of the line: a text, or a binary frame of audio.
Message = str | bytes


@dataclass(frozen=True)
class Unconnected:
    """The line did not connect, and why."""

    reason: str


#: What comes back to the side that conducts the call as text.
Answer = Connected | Unconnected | Received | Sent | Closed

#: How the moment a frame of the agent's audio was taken is written before it.
_STAMP = struct.Struct(">d")


def _text(held: Any) -> str:
    return json.dumps({"line": held}, ensure_ascii=False, allow_nan=False)


def is_line_message(text: str) -> bool:
    """Whether the text ``text`` is one of the line's messages, either way."""
    try:
        held = json.loads(text)
    except ValueError:
        return False
    return isinstance(held, dict) and list(held) == ["line"]


def request_from_json(text: str) -> str:
    """What a message to the side that reaches the agent asks: ``"connect"`` or ``"close"``."""
    held = parse_json_object(text, "a message of the agent's line")
    require_exact_fields(held, {"line"}, "a message of the agent's line")
    if held["line"] not in ("connect", "close"):
        raise ValueError(f"the agent's line is asked to connect or close, not {held['line']!r}")
    return str(held["line"])


def answer_as_json(answer: Answer) -> str:
    """What comes back of the line, as JSON text."""
    if isinstance(answer, Connected):
        return _text({"connected": {"offset": answer.offset, "audio": answer.audio.recorded(),
                                    "opened": answer.opened}})
    if isinstance(answer, Unconnected):
        return _text({"unconnected": answer.reason})
    if isinstance(answer, Closed):
        return _text({"closed": {"normal": answer.normal}})
    if isinstance(answer, Sent):
        return _text({"sent": answer.at})
    if not isinstance(answer.message, str):
        raise TypeError("the agent's audio crosses as a binary frame (audio_as_frame)")
    return _text({"text": {"frame": answer.message, "at": answer.at}})


def audio_as_frame(received: Received) -> bytes:
    """Audio the agent sent, as the binary frame that carries it: when it was taken, then the
    audio."""
    assert isinstance(received.message, bytes)
    return _STAMP.pack(received.at) + received.message


def audio_from_frame(frame: bytes) -> Received:
    """Audio the agent sent, from the binary frame that carries it."""
    if len(frame) <= _STAMP.size:
        raise ValueError(f"a frame of the agent's audio holds {len(frame)} bytes, and its time "
                         f"alone takes {_STAMP.size}")
    return Received(frame[_STAMP.size:], _STAMP.unpack_from(frame)[0])


def answer_from_json(text: str) -> Answer:
    """What came back of the line, from its JSON text."""
    held = parse_json_object(text, "a message of the agent's line")
    require_exact_fields(held, {"line"}, "a message of the agent's line")
    value = held["line"]
    if not isinstance(value, dict) or len(value) != 1:
        raise ValueError(f"a message back from the agent's line holds exactly one thing, not "
                         f"{value!r}")
    [(kind, given)] = value.items()
    if kind == "connected":
        require_exact_fields(given, {"offset", "audio", "opened"}, "the line's connection")
        require_exact_fields(given["audio"], {"encoding", "sample_rate"},
                             "the agent's audio format")
        return Connected(float(given["offset"]), AgentAudio.named_in(given["audio"]),
                         float(given["opened"]))
    if kind == "unconnected":
        return Unconnected(str(given))
    if kind == "text":
        require_exact_fields(given, {"frame", "at"}, "a text frame of the agent's")
        return Received(str(given["frame"]), float(given["at"]))
    if kind == "sent":
        return Sent(float(given))
    if kind == "closed":
        require_exact_fields(given, {"normal"}, "the line's close")
        return Closed(bool(given["normal"]))
    raise ValueError(f"the agent's line sends back no {kind!r}")


class CarriedLine:
    """The agent's line whose far end is reached by messages: each sent with ``send``, and each
    that comes back taken with ``receive``, which waits up to the seconds it is given and gives
    None where nothing came."""

    def __init__(self, send: Callable[[Message], None],
                 receive: Callable[[float], Message | None]) -> None:
        self._send, self._receive = send, receive
        self._closed = False
        self._asked_to_close = False

    def connect(self) -> Connected | str:
        self._send(CONNECT)
        got = self._receive(CONNECT_SECONDS)
        if got is None:
            return ("the agent's line gave no answer to connecting within "
                    f"{CONNECT_SECONDS:g} seconds")
        answer = answer_from_json(got) if isinstance(got, str) else got
        if isinstance(answer, Unconnected):
            return answer.reason
        if not isinstance(answer, Connected):
            raise ValueError(f"the agent's line answered connecting with {answer!r}")
        return answer

    def send(self, frame: bytes) -> bool:
        if self._closed:
            return False
        self._send(frame)
        return True

    def take(self, timeout: float) -> Received | Sent | Closed | None:
        got = self._receive(timeout)
        if got is None:
            return None
        if isinstance(got, bytes):
            return audio_from_frame(got)
        answer = answer_from_json(got)
        if isinstance(answer, Closed):
            self._closed = True
        elif not isinstance(answer, (Received, Sent)):
            raise ValueError(f"the agent's line sent {answer!r} once it was connected")
        return answer

    def close(self) -> None:
        if not self._asked_to_close:
            self._asked_to_close = True
            self._send(CLOSE)


class LineCarrier:
    """The far end of a :class:`CarriedLine`: ``line``, the line to the agent, answering the
    messages it is handed (:meth:`handle`) and sending back, with ``send``, whether it connected
    and then what the agent sends, taken on a thread of its own."""

    def __init__(self, line: AgentLine, send: Callable[[Message], None]) -> None:
        self.line, self._send = line, send
        self._taking: threading.Thread | None = None
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._closed = False

    def handle(self, message: Message) -> bool:
        """Take one message of the line from the side that conducts the call: audio is sent to
        the agent, :data:`CONNECT` connects the line and :data:`CLOSE` closes it. False for a
        text that is not one of the line's messages."""
        if isinstance(message, bytes):
            if self._taking is None:
                raise ValueError("audio came for the agent before its line was connected")
            if not self._stop.is_set():
                self.line.send(message)
            return True
        if not is_line_message(message):
            return False
        if request_from_json(message) == "close":
            self.close()
        else:
            self._connect()
        return True

    def _connect(self) -> None:
        if self._taking is not None:
            raise ValueError("the agent's line was asked to connect twice")
        opened = self.line.connect()
        if isinstance(opened, str):
            self._send(answer_as_json(Unconnected(opened)))
            return
        self._send(answer_as_json(opened))
        self._taking = threading.Thread(target=self._taken, name="line-carrier", daemon=True)
        self._taking.start()

    def _taken(self) -> None:
        """Send back what the agent sends until the line is closed either way."""
        while not self._stop.is_set():
            got = self.line.take(FRAME_SECONDS)
            if got is None or self._stop.is_set():
                continue
            self._send(audio_as_frame(got)
                       if isinstance(got, Received) and isinstance(got.message, bytes)
                       else answer_as_json(got))
            if isinstance(got, Closed):
                return

    def close(self) -> None:
        """Stop taking from the line and close it."""
        with self._lock:
            if self._closed:
                return
            self._closed = True
        self._stop.set()
        if self._taking is not None and self._taking is not threading.current_thread():
            self._taking.join()
        self.line.close()
