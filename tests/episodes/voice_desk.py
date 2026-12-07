"""The order desk reached as a voice, with every seat faked: a voice agent on
a local websocket that speaks in tone bursts, a counterpart's live session
on another that hears it and speaks its lines the same way, and a
transcriber that knows the tones.

Each word is spoken as a burst of a tone of its own, :data:`WORD_SECONDS`
long, followed by :data:`GAP_SECONDS` of its quiet fade, below the
threshold for speech, and the last word by the whole fade; whoever hears it
names the word whose tone it is. The transcriber hears a word holding a
digit with less confidence than the rest, as a segment of its own, where it
gives segments at all.

The agent answers the customer's latest utterance from :data:`SCRIPT`, makes
its call on the account and reports it in a ``call`` frame, and sends
``done`` after its last answer where the script says so. It hears and
speaks in the format its ``ready`` names, PCM at 24 kHz where it names
none, and μ-law by the continuous law G.711 approximates, its own and not
Evenwhen's. The desk may answer some of the customer's utterances as
each begins, over the customer, rather than once it is over. The live
session speaks the first of its lines once it is told to open the call, and
each next one once the agent has finished an answer, or, eager, as soon as
the agent begins one.
"""
from __future__ import annotations

import array
import base64
import contextlib
import io
import json
import math
import os
import threading
import time
import wave
from collections.abc import Iterator
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from websockets.sync.server import serve

from evenwhen.episodes.call_in_process import InProcessCaller
from evenwhen.episodes.seats import LiveCounterpart, Transcriber
from evenwhen.package.spoken import SAMPLE_RATE
from evenwhen.package.tracks import energies
from four_files import ORDER_DESK, covering, variant
from tones import FADE_SECONDS, fade, sine

WORD_SECONDS = 0.16
GAP_SECONDS = 0.08
LOUD = 8000

#: Every word a tone has been given, in the order given: a word's tone is
#: its place here.
_WORDS: list[str] = []
_LOCK = threading.Lock()


def _tone(word: str) -> float:
    with _LOCK:
        if word not in _WORDS:
            _WORDS.append(word)
        return 400.0 + 60.0 * _WORDS.index(word)


def say(text: str, rate: int = SAMPLE_RATE) -> bytes:
    """``text`` spoken in tone bursts, a burst for each word, each followed
    by its quiet fade (:func:`~tones.fade`), up to the next word, and after
    the last word whole, in whole frames of PCM at ``rate``."""
    samples = array.array("h")
    spoken = text.split()
    for number, word in enumerate(spoken, 1):
        pitch, each = _tone(word), int(WORD_SECONDS * rate)
        samples.extend(sine(LOUD, pitch, at, rate) for at in range(each))
        samples.extend(fade(int((GAP_SECONDS if number < len(spoken) else FADE_SECONDS) * rate),
                            LOUD, pitch, start=each, rate=rate))
    pcm = samples.tobytes()
    return pcm + bytes(-len(pcm) % _frame_bytes(rate))


def _frame_bytes(rate: int) -> int:
    """The bytes of a frame of PCM at ``rate``."""
    return int(rate * 0.02) * 2


def _energies(pcm: bytes, rate: int) -> list[float]:
    """The energy of each whole frame of PCM at ``rate``."""
    if rate == SAMPLE_RATE:
        return energies(pcm)
    samples = array.array("h")
    samples.frombytes(pcm[:len(pcm) - len(pcm) % 2])
    each = _frame_bytes(rate) // 2
    return [math.sqrt(sum(one * one for one in samples[at:at + each]) / each)
            for at in range(0, len(samples) - each + 1, each)]


def hear(pcm: bytes, rate: int = SAMPLE_RATE) -> list[dict[str, Any]]:
    """The words spoken in ``pcm``, PCM at ``rate``: each burst's word by
    its tone, with when it started and ended, in seconds from the start of
    ``pcm``."""
    loud = [one > 1000 for one in _energies(pcm, rate)]
    samples = array.array("h")
    samples.frombytes(pcm[:len(pcm) - len(pcm) % 2])
    each = _frame_bytes(rate) // 2
    found, at = [], 0
    while at < len(loud):
        if not loud[at]:
            at += 1
            continue
        end = at
        while end < len(loud) and loud[end]:
            end += 1
        pitch = _pitch(samples[at * each:end * each], rate)
        with _LOCK:
            word = min(_WORDS, key=lambda one: abs(400.0 + 60.0 * _WORDS.index(one) - pitch))
        found.append({"word": word, "start": round(at * 0.02, 3), "end": round(end * 0.02, 3)})
        at = end
    return found


def _pitch(burst: array.array[int], rate: int) -> float:
    """A burst's tone, by the swings between a tenth of its loudness above
    and below zero, from its first to its last: neither the silence about
    it in its frames nor a ripple near zero counts."""
    swings, high = [], None
    for at, one in enumerate(burst):
        if abs(one) > LOUD / 10 and (one > 0) is not high:
            swings.append(at)
            high = one > 0
    return (len(swings) - 1) / 2 / ((swings[-1] - swings[0]) / rate)


#: The largest magnitude μ-law codes, in 16-bit samples.
_MULAW_TOP = 32636


def _mulaw(pcm: bytes) -> bytes:
    """PCM in μ-law, by the continuous law with μ 255: a positive sample's
    byte 0xFF less its step, a negative one's 0x7F less it."""
    samples = array.array("h")
    samples.frombytes(pcm)
    return bytes((0xFF if one >= 0 else 0x7F) - round(
        127 * math.log1p(255 * min(abs(one), _MULAW_TOP) / _MULAW_TOP) / math.log(256))
        for one in samples)


def _unmulaw(coded: bytes) -> bytes:
    """μ-law as PCM, by the continuous law with μ 255."""
    samples = array.array("h", (
        (1 if code & 0x80 else -1)
        * round(_MULAW_TOP * math.expm1((0x7F - (code & 0x7F)) / 127 * math.log(256)) / 255)
        for code in coded))
    return samples.tobytes()


class _Hearing:
    """One side's speech frame by frame, PCM at ``rate``: what was said
    since it last finished, and when it finishes, after ten frames of
    silence."""

    def __init__(self, rate: int = SAMPLE_RATE) -> None:
        self.rate = rate
        self.held, self.quiet, self.speaking = bytearray(), 0, False

    def frame(self, frame: bytes) -> tuple[bool, str | None]:
        """Take one frame: whether it begins an utterance, and what was said
        once it finishes one."""
        if _energies(frame, self.rate)[0] > 1000:
            began = not self.speaking
            self.speaking, self.quiet = True, 0
            self.held += frame
            return began, None
        if not self.speaking:
            return False, None
        self.held += frame
        self.quiet += 1
        if self.quiet < 10:
            return False, None
        said = " ".join(one["word"] for one in hear(bytes(self.held), self.rate))
        self.held, self.quiet, self.speaking = bytearray(), 0, False
        return False, said


#: What the desk says to each thing the customer says: its answer, the call
#: it makes for it, and whether the episode ends after it; None where it says
#: nothing.
SCRIPT = {
    "Bye.": None,
    "I'd like to cancel my order.": ("Which order is it?", None, False),
    "It is W4400.": ("W4400 has shipped so it cannot be cancelled.",
                     ("look_up_order", {"order_id": "W4400"}), False),
    "Can I return it?": ("Yes you can return it once it arrives. Goodbye.", None, True),
    "Thanks. Bye.": ("You are welcome. Goodbye.", None, False),
    "Bye. Actually wait I have one more question.": ("Yes go ahead.", None, False),
}


class VoiceDesk:
    """The desk's voice route on a local websocket, answering from
    :data:`SCRIPT` over the accounts ``accounts`` holds. Each connection's
    headers, each frame it was sent, when it opened, when it sent ``ready``
    and when it first heard the customer speak, how many connections have
    ended, and each thing it heard, are kept. Where it ``reads_start``, it
    reads the first frame it is sent before it sends ``ready``. Where it
    ``echoes``, it refuses each connection saying the ``Authorization``
    header it was sent, and its last word, the token alone: in the reason it
    closes it with before it is ready, ``"close"``; in a first frame that is
    not ``ready``, ``"first"``, or not JSON, ``"text"``; or, once it is
    ready, as the type of a frame, ``"type"``. Where it ``redirects_to`` an
    address, it answers each handshake 302, its ``Location`` that address."""

    def __init__(self, accounts: dict[str, dict]) -> None:
        self.accounts = accounts
        self.headers: list[dict[str, str]] = []
        #: Each frame each connection was sent, in the order it arrived: a
        #: text frame as text, and audio as bytes.
        self.frames: list[list[str | bytes]] = []
        #: Whether the desk reads the first frame it is sent before it sends
        #: ``ready``, as a desk that takes the call's parameters from the
        #: start message does.
        self.reads_start = False
        #: When each connection opened, by :func:`time.monotonic`.
        self.opened_at: list[float] = []
        #: When each connection sent ``ready``, by :func:`time.monotonic`.
        self.ready_at: list[float] = []
        #: When each connection first heard the customer begin to speak, by
        #: :func:`time.monotonic`.
        self.first_heard_at: list[float] = []
        #: How many connections have ended.
        self.ended = 0
        self.heard: list[str] = []
        #: How long the desk takes to send ``ready`` once a connection opens.
        self.ready_after = 0.0
        #: Whether the desk hears and never answers.
        self.mute = False
        #: Whether the desk sends a frame of silence every 20 ms while it has
        #: nothing to say, ten frames ahead of the line, as a desk that streams
        #: its quiet does.
        self.streams_silence = False
        #: The customer's utterance, counted from 1, as it begins which the
        #: desk closes the channel, and the code it closes it with; None
        #: where it never does.
        self.hang_up_on: tuple[int, int] | None = None
        #: The code the desk closes the channel with after its last answer,
        #: in place of ``done``; None where it says ``done``.
        self.ends_with: int | None = None
        #: The customer's utterances, counted from 1, the desk answers as each
        #: begins, over the customer, with its answer to what the customer
        #: says there in :data:`CONVERSATION`, and not again once it is over.
        self.talks_over: set[int] = set()
        #: What the desk's ``ready`` names of its audio's format.
        self.audio: dict[str, Any] = {}
        #: How many seconds the rest of each answer comes late: the desk sends
        #: the first half of the answer's first word, and the rest this long
        #: after that half has played; each answer is sent whole where it is
        #: 0.
        self.late = 0.0
        #: Where the desk says the ``Authorization`` header it was sent as it
        #: refuses a connection, as the class says; None where it refuses none.
        self.echoes: str | None = None
        #: How many words of an answer the desk speaks, and lets play, before
        #: it reports the answer's call, so the call is made in the middle of
        #: what it says; None where it reports the call before it speaks.
        self.calls_after: int | None = None
        #: The address the desk redirects each handshake to; None where it
        #: redirects none.
        self.redirects_to: str | None = None
        #: The first frame the desk sends in place of its ``ready``; None
        #: where it sends its ``ready``.
        self.first: str | None = None
        self._server = serve(self._talk, "127.0.0.1", 0, compression=None, max_size=None,
                             process_request=self._redirected)
        self.url = f"ws://127.0.0.1:{self._server.socket.getsockname()[1]}/v1/voice"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self._server.shutdown()

    def _redirected(self, connection: Any, request: Any) -> Any:
        """The redirect answering a handshake, where the desk redirects, the
        handshake's headers kept as a connection's are."""
        if self.redirects_to is None:
            return None
        self.headers.append({key.lower(): value for key, value in request.headers.raw_items()})
        answer = connection.respond(HTTPStatus.FOUND, "moved\n")
        answer.headers["Location"] = self.redirects_to
        return answer

    def _talk(self, socket: Any) -> None:
        try:
            self._answer(socket)
        finally:
            self.ended += 1

    def _answer(self, socket: Any) -> None:
        headers = {key.lower(): value for key, value in socket.request.headers.raw_items()}
        self.headers.append(headers)
        self.opened_at.append(time.monotonic())
        frames: list[str | bytes] = []
        self.frames.append(frames)
        heard = headers.get("authorization") or ""
        echoed = f"no such key: {heard} ({heard.split()[-1] if heard else ''})"
        if self.echoes == "close":
            socket.close(4001, echoed)
            return
        if self.echoes in ("first", "text"):
            socket.send(echoed if self.echoes == "text"
                        else json.dumps({"type": "refused", "why": echoed}))
            return
        account = headers["x-session-id"]
        if self.reads_start:
            frames.append(socket.recv(timeout=5))
        time.sleep(self.ready_after)
        self.ready_at.append(time.monotonic())
        if self.first is not None:
            socket.send(self.first)
            return
        socket.send(json.dumps({"type": "ready", "clock": time.time() + 100.0, **self.audio}))
        if self.echoes == "type":
            socket.send(json.dumps({"type": echoed}))
            return
        rate = self.audio.get("sample_rate", SAMPLE_RATE)
        mulaw = self.audio.get("encoding") == "mulaw"
        hearing, begun = _Hearing(rate), 0
        # The answers the desk talks over the customer with are made before
        # the call, so starting one as the customer starts takes only the send.
        over = {number: say(SCRIPT[CONVERSATION[number - 1]][0], rate)
                for number in self.talks_over}
        if self.streams_silence:
            quiet = bytes(_frame_bytes(rate))
            quiet = _mulaw(quiet) if mulaw else quiet

            def stream() -> None:
                try:
                    for _ in range(10):
                        socket.send(quiet)
                    while True:
                        time.sleep(0.02)
                        socket.send(quiet)
                except Exception:  # noqa: BLE001 — the call has ended
                    return

            threading.Thread(target=stream, daemon=True).start()
        for frame in socket:
            frames.append(frame)
            if isinstance(frame, str):
                continue
            began, said = hearing.frame(_unmulaw(frame) if mulaw else frame)
            if began:
                begun += 1
                if begun == 1:
                    self.first_heard_at.append(time.monotonic())
                if self.hang_up_on is not None and begun == self.hang_up_on[0]:
                    socket.close(self.hang_up_on[1])
                    return
                if begun in over:
                    socket.send(_mulaw(over[begun]) if mulaw else over[begun])
            if said is None:
                continue
            self.heard.append(said)
            if self.mute or begun in self.talks_over or SCRIPT[said] is None:
                continue
            answer, call, done = SCRIPT[said]
            if call is not None:
                if self.calls_after is not None:
                    first, answer = (" ".join(part) for part in (
                        answer.split()[:self.calls_after], answer.split()[self.calls_after:]))
                    socket.send(_mulaw(say(first, rate)) if mulaw else say(first, rate))
                    time.sleep(self.calls_after * (WORD_SECONDS + GAP_SECONDS / 2))
                name, arguments = call
                orders = {one["order_id"]: one for one in self.accounts[account]["orders"]}
                socket.send(json.dumps({"type": "call", "name": name, "arguments": arguments,
                                        "result": {"status": orders[arguments["order_id"]]
                                                   ["status"]}}))
            spoken = say(answer, rate)
            if self.late:
                half = int(WORD_SECONDS / 2 * rate) * 2
                socket.send(_mulaw(spoken[:half]) if mulaw else spoken[:half])
                time.sleep(WORD_SECONDS / 2 + self.late)
                spoken = spoken[half:]
            socket.send(_mulaw(spoken) if mulaw else spoken)
            if done:
                if self.ends_with is None:
                    socket.send(json.dumps({"type": "done"}))
                else:
                    socket.close(self.ends_with)
                return


#: What the customer says, in order.
CONVERSATION = ("I'd like to cancel my order.", "It is W4400.", "Can I return it?")

#: How much of its speech the live session sends in one event: 100 ms.
_CHUNK = int(SAMPLE_RATE * 0.1) * 2


class LiveServer:
    """The counterpart's live sessions on a local websocket, as the Live API
    serves them: ``base_url`` is where they are opened. Each session speaks
    ``lines`` in turn, sends what it heard and what it said as transcript
    fragments, and keeps what it was sent: its path and headers, its
    ``session.start``, its commentary, each event appending to its
    instructions, whether it was closed and the seconds its
    ``session.closed`` reported; and when, by
    :func:`time.monotonic`, it started, was given each commentary and each
    appended instruction, and first heard the line.

    ``fail`` makes each session fail: ``"start"`` sends an error in place of
    ``session.started``, and ``"answer"`` an error once it has heard the
    agent's first answer. Each session starts ``starts_after`` seconds after
    its ``session.start``. ``eager`` sessions speak each next line as soon
    as the agent begins to answer, over it. Its audio carries no times, as
    the Live API's over a websocket does not, but where it is ``timed``. Its
    timeline is wall time since it started, or, where it ``moves_with_audio``,
    the length of the audio it has been sent, so it stands still while it is
    sent none. Where it ``cuts_in_after`` a number of seconds, it speaks its
    next line that long after each instruction appended to it, as a session
    cued to cut in does. After each line that ``says_more`` names, it reports
    saying the words it gives there, which it never speaks, as a session cut
    off in a reply does; where it ``reports_nothing``, it sends no transcript
    of what it said."""

    def __init__(self, lines: tuple[str, ...] = CONVERSATION, *, fail: str | None = None,
                 starts_after: float = 0.0, eager: bool = False, timed: bool = False,
                 moves_with_audio: bool = False, cuts_in_after: float | None = None,
                 says_more: dict[str, str] | None = None,
                 reports_nothing: bool = False) -> None:
        self.lines, self.fail, self.eager, self.timed = lines, fail, eager, timed
        self.starts_after, self.moves_with_audio = starts_after, moves_with_audio
        self.cuts_in_after = cuts_in_after
        self.says_more, self.reports_nothing = says_more or {}, reports_nothing
        self.sessions: list[dict[str, Any]] = []
        self._server = serve(self._session, "127.0.0.1", 0, compression=None, max_size=None)
        self.base_url = f"http://127.0.0.1:{self._server.socket.getsockname()[1]}/v1"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self._server.shutdown()

    def counterpart(self, transcriber: Transcriber) -> InProcessCaller:
        """The simulated caller whose sessions are opened here, its recordings heard by
        ``transcriber``."""
        return InProcessCaller(LiveCounterpart(keys=os.environ.get, model="fake-live",
                                               api_key_env="SEATS_KEY", base_url=self.base_url,
                                               voice="calm"), transcriber)

    def _session(self, socket: Any) -> None:
        kept: dict[str, Any] = {
            "path": socket.request.path,
            "headers": {key.lower(): value
                        for key, value in socket.request.headers.raw_items()},
            "start": None, "commentary": [], "instructions": [], "closed": False,
            "started_at": None, "commentary_at": [], "instructions_at": [],
            "first_heard_at": None}
        self.sessions.append(kept)
        lines = list(self.lines)
        began, sent_ms = time.monotonic(), 0.0

        def ms() -> float:
            if self.moves_with_audio:
                return round(sent_ms, 1)
            return round((time.monotonic() - began) * 1000, 1)

        def send(event: dict[str, Any]) -> None:
            socket.send(json.dumps(event))

        def speak() -> None:
            if not lines:
                return
            text = lines.pop(0)
            pcm, at = say(text), ms()
            for start in range(0, len(pcm), _CHUNK):
                piece = pcm[start:start + _CHUNK]
                times = ({"start_ms": at + start / 48, "end_ms": at + (start + len(piece)) / 48}
                         if self.timed else {})
                send({"type": "session.output_audio.delta",
                      "delta": base64.b64encode(piece).decode("ascii"), **times})
            if self.reports_nothing:
                return
            for number, word in enumerate(f"{text} {self.says_more.get(text, '')}".split()):
                begins = at + number * (WORD_SECONDS + GAP_SECONDS) * 1000
                send({"type": "session.output_transcript.delta",
                      "delta": word if number == 0 else f" {word}", "start_ms": begins,
                      "end_ms": begins + WORD_SECONDS * 1000})

        hearing, heard_from = _Hearing(), 0.0
        #: When the session is to cut in, by :func:`time.monotonic`.
        cutting_in: float | None = None
        for message in socket:
            event = json.loads(message)
            kind = event["type"]
            if kind == "session.start":
                kept["start"] = event
                if self.fail == "start":
                    send({"type": "error", "error": {"type": "invalid_request_error",
                                                     "code": "model_not_found",
                                                     "message": "no such model"}})
                    return
                time.sleep(self.starts_after)
                began = kept["started_at"] = time.monotonic()
                send({"type": "session.started", "session": {"id": "sess_1", **event["session"]}})
            elif kind == "session.instructions.append":
                kept["instructions"].append(event)
                kept["instructions_at"].append(time.monotonic())
                if self.cuts_in_after is not None:
                    cutting_in = time.monotonic() + self.cuts_in_after
            elif kind == "session.commentary.append":
                kept["commentary"].append(event)
                kept["commentary_at"].append(time.monotonic())
                speak()
            elif kind == "session.input_audio.append":
                kept["first_heard_at"] = kept["first_heard_at"] or time.monotonic()
                if cutting_in is not None and time.monotonic() >= cutting_in:
                    cutting_in = None
                    speak()
                frame = base64.b64decode(event["audio"])
                begins, said = hearing.frame(frame)
                if begins:
                    heard_from = ms()
                    if self.eager:
                        speak()
                sent_ms += len(frame) / 48
                if said is None:
                    continue
                send({"type": "session.input_transcript.delta", "delta": said,
                      "start_ms": heard_from, "end_ms": ms()})
                if self.fail == "answer":
                    send({"type": "error", "error": {"type": "server_error", "code": None,
                                                     "message": "the session broke"}})
                    return
                if not self.eager:
                    speak()
            elif kind == "session.close":
                kept["closed"] = True
                kept["seconds"] = round(ms() / 1000)
                send({"type": "session.closed", "reason": "close_requested",
                      "usage": {"seconds": kept["seconds"]}})
                return


class Transcription:
    """The transcriber's endpoint on a local HTTP server: ``base_url`` is
    where it is served. Each request is kept, with how long its audio
    lasts and when it was answered. Where it is not ``confident``, its
    replies give no segments, so no word's confidence. It never hears the
    words ``misses`` holds, hears each word ``mishears`` names as the
    word it gives, and gives each word ``overruns`` names an end that many
    seconds after its own. It answers its first ``refuses`` requests 400, and
    each request ``delay`` seconds after it arrives."""

    def __init__(self, *, confident: bool = True, misses: frozenset[str] = frozenset(),
                 mishears: dict[str, str] | None = None, refuses: int = 0,
                 delay: float = 0.0, overruns: dict[str, float] | None = None) -> None:
        mishears, overruns = mishears or {}, overruns or {}
        self.requests: list[dict[str, Any]] = []
        self.refused = 0
        heard = self
        held = threading.Lock()

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802 — the name http.server calls
                arrived = time.monotonic()
                body = self.rfile.read(int(self.headers["Content-Length"]))
                with held:
                    refused = heard.refused < refuses
                    heard.refused += refused
                if refused:
                    self.send_response(400)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                time.sleep(delay)
                pcm = _wav_of(body)
                words = [{**one, "word": mishears.get(one["word"], one["word"]),
                          "end": round(one["end"] + overruns.get(one["word"], 0.0), 3)}
                         for one in hear(pcm) if one["word"] not in misses]
                heard.requests.append({"path": self.path, "headers": dict(self.headers),
                                       "words": [one["word"] for one in words],
                                       "seconds": len(pcm) / (2 * SAMPLE_RATE),
                                       "arrived": arrived, "answered": time.monotonic()})
                segments = [{"start": one["start"], "end": one["end"],
                             "avg_logprob": math.log(0.4 if any(
                                 char.isdigit() for char in one["word"]) else 0.95)}
                            for one in words]
                answer = json.dumps({"text": " ".join(one["word"] for one in words),
                                     "words": words,
                                     **({"segments": segments} if confident else {})}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(answer)))
                self.end_headers()
                self.wfile.write(answer)

            def log_message(self, *_args):
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.base_url = f"http://127.0.0.1:{self._server.server_address[1]}/v1"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()

    def transcriber(self) -> Transcriber:
        """The transcriber reached here."""
        return Transcriber(keys=os.environ.get, model="fake-transcriber", api_key_env="SEATS_KEY",
                           base_url=self.base_url)


def _wav_of(body: bytes) -> bytes:
    """The PCM of the WAV file a multipart form holds."""
    start = body.index(b"RIFF")
    with wave.open(io.BytesIO(body[start:]), "rb") as track:
        return track.readframes(track.getnframes())


#: ``agent.py`` of the order desk reached as a voice alone.
VOICE_AGENT = '''
    """The order desk's agent, reached as a voice."""
    from evenwhen.authoring import voice_endpoint

    AGENT_NAME = "the desk"
    SIMULATED_USER_NAME = "the customer"

    TOOLS = {
        "look_up_order": {
            "description": "Looks an order up.",
            "arguments": {"type": "object", "properties": {"order_id": {"type": "string"}},
                          "required": ["order_id"]},
            "result": {"type": "object", "properties": {"status": {"type": "string"}},
                       "required": ["status"]},
            "read_only": True,
        },
    }

    speaks = voice_endpoint(url_env_var="DESK_VOICE_URL", session_id_header="X-Session-Id",
                            turn_silence=0.3, done_after_silence=3.0)
'''

#: ``requirements.py`` reading the timing of the desk's answers.
TIMED_REQUIREMENTS = '''
    """What the order desk owes, as it speaks."""
    from evenwhen.authoring import check, conversation, judge, records, requirement


    @requirement(statement="The desk begins to answer within two seconds of the customer "
                           "finishing.")
    def answers_promptly():
        for response in conversation.responses:
            if response.silence_before is not None:
                check(response.silence_before <= 2.0)


    @requirement(statement="The desk tells the customer whether their order can be cancelled.")
    def tells_whether_it_can_be_cancelled():
        for call in conversation.calls:
            if call.name == "look_up_order" and records(before=call)["orders"]:
                judge()
'''

#: ``requirements.py`` with a requirement given the recording besides.
HEARD_REQUIREMENTS = TIMED_REQUIREMENTS.replace(
    "from evenwhen.authoring import check, conversation, judge, records, requirement",
    "from evenwhen.authoring import RECORDING, check, conversation, judge, records, requirement",
) + '''

    @requirement(statement="The desk speaks calmly.", given=(RECORDING,))
    def speaks_calmly():
        judge()
'''

#: The manner the customer speaks in, the package's one.
MANNER = "You speak slowly, and say um before each number."


#: The account ``create_account`` returns where the voice endpoint names
#: parameters: a mapping, the session it was made for, the episode's seed and
#: the customer, the records still kept under the session.
CALL_ACCOUNT = '{"session": session_id, "seed": seed, "customer": {"name": "Ann Lee"}}'


def package(tmp_path: Path, *, heard: bool = False,
            secret_headers: dict[str, str] | None = None,
            parameters: dict[str, str] | None = None, agent_opens: bool = False,
            interrupts: float | None = None, pauses: float | None = None,
            turn_silence: float = 0.3, done_after_silence: float = 3.0) -> Path:
    """The order desk reached as a voice, its requirements reading timing,
    its customer speaking in :data:`MANNER`, where ``heard``, one
    requirement given the recording besides, and its voice endpoint taking
    ``secret_headers`` and, where they are given, ``parameters`` as its
    ``account_parameters``, its account then :data:`CALL_ACCOUNT`; the
    desk opening the call where ``agent_opens``; its scenario's brief
    giving ``interrupts`` and ``pauses`` where each is given; and its endpoint's
    ``turn_silence`` and ``done_after_silence`` those."""
    scenarios = covering("answers_promptly", "tells_whether_it_can_be_cancelled")
    for keyword, share in (("interrupts", interrupts), ("pauses", pauses)):
        if share is not None:
            assert scenarios.count('{"your order": order}') == 1
            scenarios = scenarios.replace('{"your order": order}',
                                          f'{{"your order": order}}, {keyword}={share!r}')
    agent = VOICE_AGENT if secret_headers is None else VOICE_AGENT.replace(
        "turn_silence=0.3,", f"secret_headers={secret_headers!r}, turn_silence=0.3,")
    if agent_opens:
        agent += "\n    AGENT_OPENS = True\n"
    files = {"requirements.py": HEARD_REQUIREMENTS if heard else TIMED_REQUIREMENTS,
             "scenarios.py": f"{scenarios}\n\nMANNERS = [{MANNER!r}]\n"}
    if parameters is not None:
        agent = agent.replace(
            "turn_silence=0.3,", f"account_parameters={parameters!r}, turn_silence=0.3,")
        environment = (ORDER_DESK / "environment.py").read_text(encoding="utf-8")
        assert environment.count("    return session_id\n") == 1
        assert environment.count("_ACCOUNTS[account]") == 2
        files["environment.py"] = environment.replace(
            "    return session_id\n", f"    return {CALL_ACCOUNT}\n").replace(
            "_ACCOUNTS[account]", '_ACCOUNTS[account["session"]]')
    agent = agent.replace("turn_silence=0.3,", f"turn_silence={turn_silence!r},").replace(
        "done_after_silence=3.0", f"done_after_silence={done_after_silence!r}")
    return variant(tmp_path, files={**files, "agent.py": agent})


@contextlib.contextmanager
def the_desk(accounts: dict[str, dict], monkeypatch, *, live: LiveServer | None = None,
             transcription: Transcription | None = None
             ) -> Iterator[tuple[VoiceDesk, LiveServer, Transcription]]:
    """The voice desk, the counterpart's live sessions and the transcriber,
    listening, with the environment set to reach them, for as long as the
    block runs."""
    desk = VoiceDesk(accounts)
    live = live or LiveServer()
    transcription = transcription or Transcription()
    monkeypatch.setenv("DESK_VOICE_URL", desk.url)
    monkeypatch.setenv("SEATS_KEY", "a key the fakes take")
    try:
        yield desk, live, transcription
    finally:
        desk.close()
        live.close()
        transcription.close()


#: The token the desk's test hooks take, from ``HOOKS_TOKEN``.
HOOKS_TOKEN = "hooks-3f9a1c7e5b2d4e80"


class Hooks:
    """The desk's test hooks on a local HTTP server, ``url`` where they are
    served, each taking ``Authorization: Bearer`` :data:`HOOKS_TOKEN`: the
    set-up hook makes the order the scenario's ``order_status`` asks for, in
    ``accounts`` under the conversation's id, which the desk reads as the
    call's session id; the read-records hook reads it, and the tear-down hook
    removes it. Each request is kept, ``(path, body)``. A hook named in
    ``replaced``, such as ``"set-up"``, answers with the status and the body
    given there instead."""

    def __init__(self, accounts: dict[str, dict]) -> None:
        self.accounts = accounts
        self.heard: list[tuple[str, dict]] = []
        self.replaced: dict[str, tuple[int, dict]] = {}
        hooks = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802 — the name http.server calls
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                hooks.heard.append((self.path, body))
                if self.headers.get("Authorization") != f"Bearer {HOOKS_TOKEN}":
                    status, answer = 401, {"error": "no valid token"}
                elif self.path.removeprefix("/hooks/") in hooks.replaced:
                    status, answer = hooks.replaced[self.path.removeprefix("/hooks/")]
                else:
                    status, answer = 200, hooks.answer(self.path, body)
                raw = json.dumps(answer).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def log_message(self, *_args):
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}/hooks"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()

    def of(self, path: str) -> list[dict]:
        """The body of each request to ``path``, in order."""
        return [body for heard, body in self.heard if heard == f"/hooks/{path}"]

    def answer(self, path: str, body: dict) -> dict:
        conversation = body["conversation_id"]
        if path == "/hooks/set-up":
            order = {"order_id": "W4400", "status": body["parameters"]["order_status"],
                     "total": 42.0, "placed": "2026-01-15T09:00:00+00:00", "note": None}
            self.accounts[conversation] = {
                "customer": {"name": "Ann Lee", "email": "ann@example.com"}, "orders": [order]}
            return {"customer": "CUS-1", "order": order}
        if path == "/hooks/read-records":
            return {"now": "2026-01-15T09:00:00+00:00", **self.accounts[conversation]}
        assert path == "/hooks/tear-down"
        del self.accounts[conversation]
        return {}


#: ``scenarios.py`` of the desk reached through its registration: the set-up
#: hook makes the order its parameters ask for.
REGISTERED_SCENARIOS = '''
    from evenwhen.authoring import brief, scenario


    @scenario(covers=("answers_promptly", "tells_whether_it_can_be_cancelled"),
              parameters={"order_status": "shipped"})
    def asks_to_cancel_a_shipped_order(account):
        """A customer asks to cancel an order that has already shipped."""
        brief("You want your order cancelled. Stop once the desk answers.",
              {"your order": account["order"]})
'''


def registered_package(tmp_path: Path, desk_url: str, hooks_url: str, **agent: Any) -> Path:
    """The order desk reached as a voice through ``registration.json``: its
    voice endpoint at ``desk_url``, with the session id in ``X-Session-Id``
    and ``agent``'s other fields, and its test hooks at ``hooks_url``; its
    ``agent.py`` and ``environment.py`` holding only their declarations."""
    environment = (ORDER_DESK / "environment.py").read_text(encoding="utf-8")
    declared = VOICE_AGENT[:VOICE_AGENT.index("    speaks = ")].replace(
        "    from evenwhen.authoring import voice_endpoint\n", "")
    hook = {"credential": "HOOKS_TOKEN"}
    registration = {
        "agent": {"kind": "voice", "url": desk_url, "session_header": "X-Session-Id",
                  "turn_silence": 0.3, "done_after_silence": 3.0, **agent},
        "set_up": {"url": f"{hooks_url}/set-up", **hook},
        "read_records": {"url": f"{hooks_url}/read-records", **hook},
        "tear_down": {"url": f"{hooks_url}/tear-down", **hook}}
    return variant(tmp_path, files={
        "agent.py": declared,
        "environment.py": environment[environment.index("RECORDS = "):
                                      environment.index("_ACCOUNTS")],
        "requirements.py": TIMED_REQUIREMENTS, "scenarios.py": REGISTERED_SCENARIOS,
        "registration.json": json.dumps(registration)})
