"""Where an agent's exported spans arrive during a run: what a run uses of it,
:class:`SpanReceiver`, and :class:`Receiver`, an OTLP/HTTP receiver on this machine.
Another receiver can feed spans it obtained elsewhere, each request in OTLP's JSON
form read by :func:`~evenwhen.episodes.traces.read_json`.

The operator points the staging agent's OTLP exporter at it (or adds it as
one more exporter of their OpenTelemetry Collector). It listens on
``127.0.0.1`` only and takes ``POST /v1/traces`` in protobuf or JSON, gzipped
or not, by length or chunked. Each turn of the agent's is sent under a
``traceparent`` of its own, and the runner names each trace id as it issues
it: the receiver keeps a span only where its trace id is one a turn issued
and not yet read, and counts, then discards, every other. A request it
cannot read is answered 400, and one larger than it takes 413. It runs for
the length of the run and is stopped at its end.

Exporters send in batches, some seconds after a span ends, so the spans of a
turn arrive after the turn: :meth:`Receiver.spans_for` waits for them.
Nothing an exporter sends says that it holds no more of a trace's spans, so
the wait is the one bound the run is given, never a pause in arrivals: a
turn's spans may come in two batches, the second up to a batch delay after
the first.
"""
from __future__ import annotations

import threading
import time
from collections.abc import Iterable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Protocol

from evenwhen.core.refusal import RefusedValue
from evenwhen.episodes.traces import Span, TooLarge, read_request

#: The path OTLP/HTTP exporters send traces to.
TRACES_PATH = "/v1/traces"

#: The port the receiver listens on where none is given: one above 4318, the
#: OTLP/HTTP port a Collector on the same machine listens on and fans out
#: from, so the two do not collide.
DEFAULT_PORT = 4319

#: How long the spans of an episode are waited for once it ends. An
#: OpenTelemetry SDK's batch exporter sends every five seconds by default.
DEFAULT_WAIT_SECONDS = 6.0

#: How often the receiver's loop looks whether it has been stopped, so a run
#: that stops it waits no longer than this.
_STOP_POLL_SECONDS = 0.05

#: The largest request body taken, and the largest it may inflate to: an
#: exporter's batch is far smaller, and a body past either is refused 413.
MAX_BODY_BYTES = 16 * 1024 * 1024
MAX_INFLATED_BYTES = 64 * 1024 * 1024


class SpanReceiver(Protocol):
    """What a run uses of where the agent's spans arrive. It keeps a span only where its trace
    id is one :meth:`expect` named and not yet read, and counts every other."""

    @property
    def heard(self) -> threading.Event:
        """Set once a span of a trace a turn issued has arrived."""

    @property
    def outside_any_turn(self) -> int:
        """How many spans came under a trace id no turn issued."""

    @property
    def after_their_episode(self) -> int:
        """How many spans came for a trace whose spans were already read or forgotten."""

    @property
    def endpoint(self) -> str:
        """Where the agent's exporter sends its spans, as a run says it."""

    def expect(self, trace_id: str) -> None:
        """Names a trace id a turn was sent under, whose spans are kept."""

    def spans_for(self, trace_ids: Iterable[str]) -> dict[str, list[Span]]:
        """The spans of each trace id named, taken out of the receiver once they had the time
        they are waited for; a span of one of them that arrives later is counted, not kept."""

    def forget(self, trace_ids: Iterable[str]) -> None:
        """Drops the spans of trace ids whose turns are not kept, and counts any that arrive
        later as after their episode."""

    def stop(self) -> None:
        """Stops receiving, when the run ends."""


class Receiver:
    """An OTLP/HTTP trace receiver on ``127.0.0.1``: :meth:`start` it, and
    :meth:`stop` it when the run ends. ``port`` 0 takes any free port;
    :attr:`port` is the one it listens on."""

    def __init__(self, port: int = DEFAULT_PORT,
                 wait_seconds: float = DEFAULT_WAIT_SECONDS) -> None:
        self._asked = port
        self.wait_seconds = wait_seconds
        self._issued: set[str] = set()
        self._read: set[str] = set()
        self._spans: dict[str, list[Span]] = {}
        #: Spans under a trace id no turn issued, and spans of a turn whose
        #: spans were already read: counted, never kept.
        self.outside_any_turn = 0
        self.after_their_episode = 0
        self._lock = threading.Lock()
        # Whether a span of a turn has ever arrived, and whether one full wait
        # has passed with none: an agent that exports nothing is waited for once.
        self.heard = threading.Event()
        self._waited_in_vain = False
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def port(self) -> int:
        if self._server is None:
            raise RuntimeError("the receiver is not listening")
        return int(self._server.server_address[1])

    @property
    def endpoint(self) -> str:
        """The address an exporter sends traces to."""
        return f"http://127.0.0.1:{self.port}{TRACES_PATH}"

    def start(self) -> Receiver:
        try:
            self._server = ThreadingHTTPServer(("127.0.0.1", self._asked), self._handler())
        except OSError as exc:
            raise RefusedValue(f"cannot listen for spans on 127.0.0.1:{self._asked}: "
                               f"{exc.strerror or exc}",
                               " — set otlp_port under [tracing] in the profile to a free port"
                               ) from exc
        self._server.daemon_threads = True
        self._thread = threading.Thread(target=self._server.serve_forever,
                                        kwargs={"poll_interval": _STOP_POLL_SECONDS},
                                        name="otlp-receiver", daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
        if self._thread is not None:
            self._thread.join()
            self._thread = None

    def expect(self, trace_id: str) -> None:
        """Names a trace id a turn was sent under, whose spans are kept."""
        with self._lock:
            self._issued.add(trace_id)

    def keep(self, spans: Iterable[Span]) -> None:
        """Keeps each span of a trace a turn issued and not yet read, as it
        arrives; counts every other."""
        with self._lock:
            for span in spans:
                if span.trace_id in self._read:
                    self.after_their_episode += 1
                elif span.trace_id not in self._issued:
                    self.outside_any_turn += 1
                else:
                    self._spans.setdefault(span.trace_id, []).append(span)
                    self.heard.set()

    def spans_for(self, trace_ids: Iterable[str]) -> dict[str, list[Span]]:
        """The spans of each trace id named, taken out of the receiver once
        :attr:`wait_seconds` have passed; a span of one of them that arrives
        later is counted, not kept. Where no span of any turn has ever
        arrived and one full wait has already passed, takes what is there
        without waiting."""
        wanted = set(trace_ids)
        with self._lock:
            silent = self._waited_in_vain and not self.heard.is_set()
        if not silent:
            time.sleep(self.wait_seconds)
            with self._lock:
                self._waited_in_vain = self._waited_in_vain or not self.heard.is_set()
        with self._lock:
            taken = {one: self._spans.pop(one, []) for one in wanted}
            for one in wanted:
                self._issued.discard(one)
                self._read.add(one)
        return taken

    def forget(self, trace_ids: Iterable[str]) -> None:
        """Drops the spans of trace ids whose turns are not kept, and counts
        any that arrive later as after their episode."""
        with self._lock:
            for one in trace_ids:
                self._spans.pop(one, None)
                self._issued.discard(one)
                self._read.add(one)

    def _handler(self) -> type[BaseHTTPRequestHandler]:
        receiver = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802 — the name http.server calls
                if self.path.split("?")[0] != TRACES_PATH:
                    self._answer(404, b"")
                    return
                kind = self.headers.get("Content-Type") or ""
                try:
                    spans = read_request(
                        self._body(), content_type=kind,
                        content_encoding=self.headers.get("Content-Encoding") or "",
                        max_inflated=MAX_INFLATED_BYTES)
                except TooLarge as exc:
                    self._answer(413, str(exc).encode(), close=True)
                    return
                except Exception as exc:  # noqa: BLE001 — any unreadable request is the sender's
                    self._answer(400, f"{type(exc).__name__}: {exc}".encode(), close=True)
                    return
                receiver.keep(spans)
                # An empty ExportTraceServiceResponse, in the request's own form.
                json_form = "json" in kind
                self._answer(200, b"{}" if json_form else b"",
                             "application/json" if json_form else "application/x-protobuf")

            def _body(self) -> bytes:
                """The request's body, by its length or in chunks, refused
                past :data:`MAX_BODY_BYTES`."""
                if "chunked" in (self.headers.get("Transfer-Encoding") or "").lower():
                    body = bytearray()
                    while True:
                        size = int(self.rfile.readline().split(b";")[0].strip(), 16)
                        if size == 0:
                            while self.rfile.readline().strip():
                                pass
                            return bytes(body)
                        if len(body) + size > MAX_BODY_BYTES:
                            raise TooLarge(f"the body is over {MAX_BODY_BYTES} bytes")
                        body += self.rfile.read(size)
                        self.rfile.readline()
                length = int(self.headers.get("Content-Length") or 0)
                if length < 0:
                    raise ValueError("Content-Length is negative")
                if length > MAX_BODY_BYTES:
                    raise TooLarge(f"the body is {length} bytes, over {MAX_BODY_BYTES}")
                return self.rfile.read(length)

            def _answer(self, code: int, body: bytes, kind: str = "text/plain",
                        close: bool = False) -> None:
                self.send_response(code)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(body)))
                if close:
                    # What is left of a refused body is not read, so the
                    # connection is not kept for another request.
                    self.send_header("Connection", "close")
                    self.close_connection = True
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_args: object) -> None:
                # Every export is a request; a line per batch would drown the
                # run's own output.
                return

        return Handler
