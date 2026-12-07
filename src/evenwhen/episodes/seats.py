"""The two seats a spoken episode is played with: the counterpart, which
speaks for itself on a live session of its own, and the transcriber, which
hears each track once the episode has ended.

- **The counterpart** is a full-duplex speech model (:class:`LiveCounterpart`)
  reached as OpenAI's Live API is: a websocket at ``{base}/live/sessions``,
  ``wss`` for an ``https`` base, opened with the key its environment
  variable holds. Each episode opens a session of its own
  (:class:`LiveSession`), started with ``session.start``: the model, its
  instructions, the line's format both ways (PCM, signed 16-bit
  little-endian, mono, at 24,000 samples a second) and the voice it speaks
  in. Where the counterpart opens the call, the opening is a developer
  message of the session's input and is appended as commentary once the
  call has connected, as the Live API has a model speak first. Where the
  counterpart is cued to cut in, the cue is appended to its instructions,
  ``session.instructions.append``, once the response it is cued for has
  gone on for 2 seconds.
  The player sends it audio, ``session.input_audio.append``, the line's
  silence until the call has connected and the agent's track as it plays
  from then, and takes from it its audio and its two transcripts, what it
  heard and what it said, each fragment with its interval on the session's
  timeline, in milliseconds from the session's start, and audio with its
  interval where the session gives one. ``session.close`` ends it, and the player
  reads on until ``session.closed``. The session is one call in the
  counterpart's stage: its prompt the instructions, its output what it
  said, and its ``audio_seconds`` the seconds the usage of its
  ``session.closed`` reports, which the Live API bills and the rate table
  prices by the second, or, where it reports none, how long it was open,
  from its start to its close; one closed before the call connected has the
  ``finish_reason`` ``unused``.
- **The transcriber** is ``POST {base}/audio/transcriptions``, multipart: the
  track as a WAV file, ``model``, ``response_format=verbose_json`` and
  ``timestamp_granularities[]=word``. Its words and their times are read
  from the reply, but a word the reply gives twice: one whose text, its case
  folded and its punctuation stripped, is the word before it, the two
  overlapping by more than half of the shorter, or the shorter, of no
  length, within the other. A word's confidence is its segment's
  ``avg_logprob`` turned into a probability, where the reply gives segments,
  and None otherwise.
  A call that times out, cannot be reached, or is answered with a status a
  model's call is retried on (a rate limit or a server's failure, but not
  an exhausted quota) is made again, as a model's call is, up to its
  network attempts, after the same backoff, so a track already played is
  not lost to a transient failure.
  Each call is recorded in its stage's call log as a model's call is, with
  the seconds of audio it heard and the network attempts it made, and
  billed by the charge its reply states, else by the rate table's figure
  for a second of audio.

A seat that cannot be reached, answers outside 2xx, reports an error or
answers what cannot be read fails its call, and the episode it was called
for is Evenwhen's failure.
"""
from __future__ import annotations

import base64
import binascii
import contextlib
import hashlib
import json
import math
import random
import secrets
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from websockets.exceptions import ConnectionClosed, WebSocketException
from websockets.sync.client import connect

from evenwhen.core.call_log import CallLog, CallRequest, call_record, call_record_error
from evenwhen.core.completion import ProviderCompletion
from evenwhen.core.contracts import (
    COUNTERPART_STAGE,
    STATUS_ACCEPTED,
    TRANSCRIBER_STAGE,
    UNUSED_SESSION,
)
from evenwhen.core.json_contracts import canonical_json
from evenwhen.core.model_clients import DEFAULT_VOICE
from evenwhen.core.model_provider import no_keys
from evenwhen.core.provider_errors import network_attempts_of
from evenwhen.core.provider_transport import (
    PROVIDER_RETRY_BASE_BACKOFF_SECONDS,
    PROVIDER_RETRYABLE_HTTP_STATUS,
    default_network_attempts,
)
from evenwhen.core.refusal import RefusedValue
from evenwhen.package.spoken import SAMPLE_RATE, SAMPLE_WIDTH
from evenwhen.package.tracks import seconds_of, wav

#: What the transcriber is asked for, as a spoken episode's row keeps it.
TRANSCRIBER_SETTINGS = {"response_format": "verbose_json", "timestamp_granularities": ["word"]}

#: What a session gives the player, by its kind: audio it spoke, or a
#: fragment of its transcript of what it heard or of what it said.
AUDIO, HEARD, SAID = "audio", "heard", "said"


class SeatFailed(RuntimeError):
    """A call of a seat that gave nothing to use, with the network attempts
    it made and how many of them timed out."""

    network_attempts = 1
    network_timeout_attempts = 0


class _Transient(SeatFailed):
    """A call of a seat that failed in a way that may not last: it timed
    out, ``timed_out``, could not be reached, or was answered with a status
    a model's call is retried on."""

    def __init__(self, reason: str, *, timed_out: bool = False) -> None:
        super().__init__(reason)
        self.timed_out = timed_out


@dataclass(frozen=True)
class _Seat:
    """An OpenAI-compatible endpoint: the model, its base URL, the name of
    its key, how long a call waits, and the key a call is sent with by that
    name."""

    model: str
    api_key_env: str
    base_url: str
    timeout_seconds: float = 120
    keys: Callable[[str], str | None] = field(default=no_keys, compare=False, repr=False)
    #: How many times a call is sent before a transient failure fails it, asked as each call
    #: is sent.
    network_attempts: Callable[[], int] = field(default=default_network_attempts,
                                                compare=False, repr=False)

    def describe(self) -> dict[str, Any]:
        """What the run records of the seat."""
        return {"model": self.model, "base_url": self.base_url,
                "api_key_env": self.api_key_env, "timeout_seconds": self.timeout_seconds}

    def _post(self, path: str, body: bytes, content_type: str) -> tuple[bytes, float]:
        """Post ``body`` to the seat's ``path``: what came back, and how long
        it took, in milliseconds."""
        key = self.keys(self.api_key_env)
        if not key:
            raise SeatFailed(f"missing API key environment variable {self.api_key_env}")
        request = urllib.request.Request(
            self.base_url.rstrip("/") + path, data=body, method="POST",
            headers={"Authorization": f"Bearer {key}", "Content-Type": content_type,
                     "User-Agent": "evenwhen/0.1"})
        began = time.perf_counter()
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_seconds) as answered:
                return answered.read(), (time.perf_counter() - began) * 1000
        except urllib.error.HTTPError as refused:
            said = refused.read().decode("utf-8", "replace")[:300]
            reason = f"{self.model} answered {refused.code}: {said}"
            if refused.code in PROVIDER_RETRYABLE_HTTP_STATUS \
                    and "insufficient_quota" not in said.lower():
                raise _Transient(reason, timed_out=refused.code in (408, 504)) from refused
            raise SeatFailed(reason) from refused
        except OSError as unreached:
            timed_out = isinstance(unreached, TimeoutError) or isinstance(
                getattr(unreached, "reason", None), TimeoutError)
            raise _Transient(f"{self.model} could not be reached: {unreached}",
                           timed_out=timed_out) from unreached

    def _posted(self, path: str, body: bytes, content_type: str) -> tuple[bytes, float, int, int]:
        """:meth:`_post`, made again after a transient failure, up to the
        network attempts a model's call makes, each after a backoff that
        doubles from the one a model's call waits: what came back, how long
        its attempt took, how many attempts were made and how many of them
        timed out. A failure carries the attempts it made."""
        most, attempt, timeouts = self.network_attempts(), 1, 0
        while True:
            try:
                raw, latency = self._post(path, body, content_type)
                return raw, latency, attempt, timeouts
            except SeatFailed as failed:
                if isinstance(failed, _Transient) and failed.timed_out:
                    timeouts += 1
                failed.network_attempts, failed.network_timeout_attempts = attempt, timeouts
                if not isinstance(failed, _Transient) or attempt >= most:
                    raise
            time.sleep(PROVIDER_RETRY_BASE_BACKOFF_SECONDS * 2 ** (attempt - 1)
                       * (0.75 + random.random() * 0.5))
            attempt += 1


@dataclass(frozen=True)
class Transcriber(_Seat):
    """The seat that hears: a track of a spoken episode to its words."""

    def transcribe(self, pcm: bytes, *, log: CallLog, unit: str) -> list[dict[str, Any]]:
        """The words heard in ``pcm``, a track, each ``{"text", "started",
        "ended", "confidence"}``, in seconds from the track's start, in
        order."""
        seconds = seconds_of(pcm)
        prompt = canonical_json({"model": self.model, **TRANSCRIBER_SETTINGS,
                                 "audio_sha256": hashlib.sha256(pcm).hexdigest(),
                                 "seconds": seconds})
        boundary = secrets.token_hex(16)
        body = _multipart(boundary, {"model": self.model, "response_format": "verbose_json",
                                     "timestamp_granularities[]": "word"}, wav(pcm))
        try:
            raw, latency, attempts, timeouts = self._posted(
                "/audio/transcriptions", body, f"multipart/form-data; boundary={boundary}")
        except SeatFailed as failed:
            log.record(call_record_error(stage=TRANSCRIBER_STAGE, unit_id=unit, attempt=1,
                                         max_attempts=1, model=self.model,
                                         request=CallRequest(prompt), reason=str(failed),
                                         **network_attempts_of(failed)))
            raise
        text = raw.decode("utf-8", "replace")
        try:
            reply = json.loads(text)
            words = _words(reply)
        except (ValueError, TypeError, KeyError) as unreadable:
            reason = f"the transcriber's reply cannot be read: {unreadable}"
            log.record(call_record_error(stage=TRANSCRIBER_STAGE, unit_id=unit, attempt=1,
                                         max_attempts=1, model=self.model,
                                         request=CallRequest(prompt), reason=reason,
                                         network_attempts=attempts,
                                         network_timeout_attempts=timeouts))
            raise SeatFailed(reason) from unreadable
        log.record(call_record(stage=TRANSCRIBER_STAGE, unit_id=unit, attempt=1, max_attempts=1,
                               status=STATUS_ACCEPTED,
                               request=CallRequest(prompt, audio_seconds=seconds),
                               completion=ProviderCompletion(
                                   output=text, model=self.model, latency_ms=latency,
                                   charge_usd=_charge(reply), network_attempts=attempts,
                                   network_timeout_attempts=timeouts)))
        return words


@dataclass(frozen=True)
class LiveCounterpart:
    """The counterpart of a spoken episode: ``model`` on a live session of
    its own for each episode, reached at ``base_url`` with the key ``keys``
    gives by the name ``api_key_env``, speaking in ``voice``."""

    model: str
    api_key_env: str
    base_url: str
    voice: str = DEFAULT_VOICE
    keys: Callable[[str], str | None] = field(default=no_keys, compare=False, repr=False)

    def __post_init__(self) -> None:
        _live_url(self.base_url)

    @property
    def stage(self) -> str:
        return COUNTERPART_STAGE

    def describe(self) -> dict[str, Any]:
        """What the run records of the counterpart: its model, and where and
        in what voice its sessions are opened."""
        return {"model": self.model, "provider": {"base_url": self.base_url,
                                                  "api_key_env": self.api_key_env,
                                                  "voice": self.voice}}

    def open(self, instructions: str, *, opening: str | None, template_version: str,
             log: CallLog, unit: str, wait: float) -> LiveSession:
        """A session of the counterpart's, started with ``instructions``, the
        version of their text ``template_version``, and, where the
        counterpart opens the call, ``opening``: open once
        ``session.started`` has come, within ``wait`` seconds. A session that
        does not start is recorded as an error in ``log`` under ``unit``, and
        raises :class:`SeatFailed`."""
        session = LiveSession(self, instructions, log, unit, template_version)
        key = self.keys(self.api_key_env)
        url = _live_url(self.base_url)
        try:
            if not key:
                raise SeatFailed(f"missing API key environment variable {self.api_key_env}")
            try:
                session.socket = session.held.enter_context(connect(url, additional_headers={
                    "Authorization": f"Bearer {key}", "User-Agent": "evenwhen/0.1"},
                    open_timeout=wait, max_size=None, compression=None))
            except (OSError, TimeoutError, WebSocketException) as unopened:
                raise SeatFailed(f"{self.model}'s session at {url} did not open: "
                                 f"{unopened}") from unopened
            session.start(opening, wait)
        except SeatFailed as failed:
            session._let_go()
            session.recorded(str(failed))
            raise
        return session


@dataclass(frozen=True)
class Taken:
    """What a session gave: ``audio``, the PCM it spoke, or a fragment,
    ``text``, of its transcript of what it ``heard`` or of what it
    ``said``; with its interval on the session's timeline, in milliseconds
    from the session's start, which a fragment always gives and audio may
    not."""

    kind: str
    start_ms: float | None = None
    end_ms: float | None = None
    text: str = ""
    pcm: bytes = b""


class LiveSession:
    """One live session of the counterpart's. :meth:`send` and :meth:`take`
    are called from a thread each while it is open, :meth:`close` once
    neither is; ``started`` is when it started, by :func:`time.monotonic`."""

    def __init__(self, seat: LiveCounterpart, instructions: str, log: CallLog,
                 unit: str, template_version: str) -> None:
        self.seat, self.instructions, self.log, self.unit = seat, instructions, log, unit
        #: The version of the instructions' text, as every call log names it.
        self.template_version = template_version
        #: The websocket, held open until the session is closed.
        self.held = contextlib.ExitStack()
        self.socket: Any = None
        self.opening: str | None = None
        self.started: float | None = None
        #: Whether the call has connected: a session closed before it did
        #: was not used.
        self.used = False
        #: The seconds the session's ``session.closed`` reports it used, where
        #: it reports them.
        self.billed: float | None = None
        self._said: list[str] = []

    def start(self, opening: str | None, wait: float) -> None:
        """Send ``session.start``, with ``opening`` in its input where the
        counterpart opens the call, and wait, up to ``wait`` seconds, for
        ``session.started``."""
        seat = self.seat
        self.opening = opening
        session: dict[str, Any] = {
            "model": seat.model, "instructions": self.instructions,
            "audio": {"format": {"type": "audio/pcm", "rate": SAMPLE_RATE},
                      "output": {"voice": seat.voice}}}
        if opening is not None:
            session["input"] = [{"type": "message", "role": "developer",
                                 "content": [{"type": "input_text", "text": opening}]}]
        self._sent({"type": "session.start", "event_id": _event_id(), "session": session})
        deadline = time.monotonic() + wait
        while True:
            event = self._next(deadline, until="start")
            if event.get("type") == "session.started":
                break
            self._taken(event)
        self.started = time.monotonic()

    def connected(self) -> None:
        """Where the counterpart opens the call, append its opening as
        commentary, so it speaks first: called once the call has
        connected."""
        self.used = True
        if self.opening is not None:
            self._sent({"type": "session.commentary.append", "event_id": _event_id(),
                        "delegation_id": None, "content": self.opening})

    def instruct(self, text: str) -> None:
        """Append ``text`` to the session's instructions, which it takes up
        at once."""
        self._sent({"type": "session.instructions.append", "event_id": _event_id(),
                    "delegation_id": None, "content": text})

    def send(self, pcm: bytes) -> None:
        """Send ``pcm``, the agent's track as it plays, to the session."""
        self._sent({"type": "session.input_audio.append",
                    "audio": base64.b64encode(pcm).decode("ascii")})

    def take(self, timeout: float) -> Taken | None:
        """What the session gives next, waiting up to ``timeout`` seconds:
        None where it gives nothing the player uses. An error, a session
        that closes and one that cannot be read raise :class:`SeatFailed`."""
        try:
            held = self.socket.recv(timeout=timeout)
        except TimeoutError:
            return None
        except (ConnectionClosed, WebSocketException, OSError) as lost:
            raise SeatFailed(f"{self.seat.model}'s session was lost: {lost}") from lost
        return self._taken(_event(held))

    def close(self, wait: float, failed: str | None = None) -> tuple[list[Taken], str | None]:
        """Close the session, reading what it gives until ``session.closed``,
        up to ``wait`` seconds, unless it has ``failed`` already, and record
        its call. Returns the fragments of its transcripts it gave as it
        closed, and why it failed, where it did, before or as it closed."""
        late: list[Taken] = []
        if failed is None:
            try:
                self._sent({"type": "session.close"})
                deadline = time.monotonic() + wait
                while (event := self._next(deadline, until="close")).get(
                        "type") != "session.closed":
                    taken = self._taken(event)
                    if taken is not None and taken.kind != AUDIO:
                        late.append(taken)
                self.billed = _used_seconds(event)
            except SeatFailed as why:
                failed = str(why)
        self._let_go()
        self.recorded(failed)
        return late, failed

    def recorded(self, failed: str | None) -> None:
        """Record the session's call: accepted, its output what it said, or
        an error, ``failed`` saying why; with the seconds its
        ``session.closed`` reports it used, or, where it reports none, how
        long it was open, where it started. One closed before the call
        connected is accepted with the ``finish_reason``
        :data:`~evenwhen.core.contracts.UNUSED_SESSION`."""
        seconds = (round(time.monotonic() - self.started, 3) if self.started is not None
                   else None)
        billed = self.billed if self.billed is not None else seconds
        seat = self.seat
        if failed is not None:
            self.log.record(call_record_error(
                stage=COUNTERPART_STAGE, unit_id=self.unit, attempt=1, max_attempts=1,
                model=seat.model,
                request=CallRequest(self.instructions, template_version=self.template_version,
                                    audio_seconds=billed),
                reason=failed))
            return
        self.log.record(call_record(
            stage=COUNTERPART_STAGE, unit_id=self.unit, attempt=1, max_attempts=1,
            status=STATUS_ACCEPTED,
            request=CallRequest(self.instructions, template_version=self.template_version,
                                audio_seconds=billed),
            completion=ProviderCompletion(output="".join(self._said), model=seat.model,
                                          latency_ms=(seconds or 0.0) * 1000,
                                          finish_reason=None if self.used else UNUSED_SESSION)))

    def _let_go(self) -> None:
        """Close the websocket, whatever state it is in."""
        try:
            self.held.close()
        except (ConnectionClosed, WebSocketException, OSError):
            pass

    def _sent(self, event: Mapping[str, Any]) -> None:
        try:
            self.socket.send(json.dumps(event))
        except (ConnectionClosed, WebSocketException, OSError) as lost:
            raise SeatFailed(f"{self.seat.model}'s session was lost: {lost}") from lost

    def _next(self, deadline: float, *, until: str) -> Mapping[str, Any]:
        """The session's next event, before ``deadline``, as the player
        waits for it to ``until``, start or close."""
        remaining = deadline - time.monotonic()
        try:
            if remaining <= 0:
                raise TimeoutError
            return _event(self.socket.recv(timeout=remaining))
        except TimeoutError as late:
            raise SeatFailed(f"{self.seat.model}'s session did not {until} in time") from late
        except (ConnectionClosed, WebSocketException, OSError) as lost:
            raise SeatFailed(f"{self.seat.model}'s session was lost before it would {until}: "
                             f"{lost}") from lost

    def _taken(self, event: Mapping[str, Any]) -> Taken | None:
        """What one event of the session's gives the player."""
        kind = event.get("type")
        model = self.seat.model
        if kind == "error":
            error = event.get("error") if isinstance(event.get("error"), Mapping) else {}
            raise SeatFailed(f"{model}'s session reported an error: {error.get('code')}: "
                             f"{error.get('message')}")
        if kind == "session.closed":
            self.billed = _used_seconds(event)
            raise SeatFailed(f"{model}'s session closed before the conversation ended: "
                             f"{event.get('reason')}")
        given = {"session.output_audio.delta": AUDIO, "session.input_transcript.delta": HEARD,
                 "session.output_transcript.delta": SAID}.get(str(kind))
        if given is None:
            return None
        start, end, delta = event.get("start_ms"), event.get("end_ms"), event.get("delta")
        timed = all(isinstance(one, (int, float)) and not isinstance(one, bool)
                    and math.isfinite(one) for one in (start, end))
        if not isinstance(delta, str) or not (timed or given == AUDIO):
            lacks = "its delta" if given == AUDIO else "its delta and its times"
            raise SeatFailed(f"{model}'s session sent a {kind} without {lacks}: "
                             f"{str(event)[:200]}")
        if given != AUDIO:
            if given == SAID:
                self._said.append(delta)
            return Taken(given, float(start), float(end), text=delta)
        try:
            pcm = base64.b64decode(delta, validate=True)
        except (binascii.Error, ValueError) as unreadable:
            raise SeatFailed(f"{model}'s session sent audio that is not base64") from unreadable
        if len(pcm) % SAMPLE_WIDTH:
            raise SeatFailed(f"{model}'s session sent {len(pcm)} bytes of audio, and its samples "
                             f"are {SAMPLE_WIDTH} bytes each")
        if not timed:
            return Taken(AUDIO, pcm=pcm)
        return Taken(AUDIO, float(start), float(end), pcm=pcm)


def _live_url(base_url: str) -> str:
    """The Live API's websocket at ``base_url``: ``{base}/live/sessions``,
    ``wss`` for an ``https`` base and ``ws`` for an ``http`` one."""
    scheme, sep, rest = base_url.partition("://")
    socket_scheme = {"https": "wss", "http": "ws"}.get(scheme.lower()) if sep else None
    if socket_scheme is None:
        raise RefusedValue(f"the simulated user's base URL {base_url!r} isn't an http or https "
                           "URL. Its live sessions are opened at {base}/live/sessions")
    return f"{socket_scheme}://{rest.rstrip('/')}/live/sessions"


def _event(held: str | bytes) -> Mapping[str, Any]:
    """One event of a session's, as JSON holds it."""
    try:
        event = json.loads(held)
    except ValueError as unreadable:
        raise SeatFailed("the simulated user's session sent something that isn't JSON: "
                         f"{str(held)[:200]!r}") from unreadable
    if not isinstance(event, dict):
        raise SeatFailed("the simulated user's session sent an event that isn't an object: "
                         f"{str(held)[:200]!r}")
    return event


def _used_seconds(closed: Mapping[str, Any]) -> float | None:
    """The seconds a session used, as the usage of its ``session.closed``
    reports them, where it reports a number that is not negative."""
    usage = closed.get("usage")
    seconds = usage.get("seconds") if isinstance(usage, Mapping) else None
    return (float(seconds) if isinstance(seconds, (int, float)) and not isinstance(seconds, bool)
            and math.isfinite(seconds) and seconds >= 0 else None)


def _event_id() -> str:
    return f"evenwhen_{secrets.token_hex(8)}"


def _multipart(boundary: str, fields: Mapping[str, str], audio: bytes) -> bytes:
    """A multipart form of ``fields`` and the WAV file ``audio``."""
    parts = [f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n'
             f"{value}\r\n".encode() for name, value in fields.items()]
    parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="file"; '
                 'filename="audio.wav"\r\nContent-Type: audio/wav\r\n\r\n'.encode()
                 + audio + b"\r\n")
    return b"".join(parts) + f"--{boundary}--\r\n".encode()


def _words(reply: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The words of a ``verbose_json`` reply, each with its times and the
    confidence its segment gives, None where no segment gives one; a word
    the reply gives twice once (:func:`_again`)."""
    segments = [one for one in reply.get("segments") or ()
                if isinstance(one.get("avg_logprob"), (int, float))]
    heard = reply.get("words")
    if not isinstance(heard, list):
        raise ValueError("it has no words with their times. Use a transcription model that "
                         "returns them, as verbose_json with timestamp_granularities[]=word")
    words = []
    for word in heard:
        started, ended = float(word["start"]), float(word["end"])
        middle = (started + ended) / 2
        held = next((one for one in segments if one["start"] <= middle <= one["end"]), None)
        words.append({"text": str(word["word"]).strip(), "started": round(started, 3),
                      "ended": round(ended, 3),
                      "confidence": (round(math.exp(held["avg_logprob"]), 3)
                                     if held is not None else None)})
    kept: list[dict[str, Any]] = []
    for word in words:
        if word["text"] and not (kept and _again(kept[-1], word)):
            kept.append(word)
    return kept


def _again(before: Mapping[str, Any], word: Mapping[str, Any]) -> bool:
    """Whether ``word`` is ``before`` given again: its text, its case folded
    and its punctuation stripped, is the same, and the two overlap by more
    than half of the shorter, or the shorter, of no length, is within the
    other."""
    if _bare(before["text"]) != _bare(word["text"]):
        return False
    overlap = min(before["ended"], word["ended"]) - max(before["started"], word["started"])
    shorter = min(before["ended"] - before["started"], word["ended"] - word["started"])
    return overlap > shorter / 2 or (shorter == 0 and overlap >= 0)


def _bare(text: str) -> str:
    """A word's text with its case folded and its punctuation stripped."""
    return "".join(char for char in text.casefold() if char.isalnum())


def _charge(reply: Mapping[str, Any]) -> float | None:
    """What the provider says it charged for the call, where its reply's
    usage states a cost."""
    usage = reply.get("usage")
    cost = usage.get("cost") if isinstance(usage, Mapping) else None
    return float(cost) if isinstance(cost, (int, float)) and not isinstance(cost, bool) \
        and cost >= 0 else None
