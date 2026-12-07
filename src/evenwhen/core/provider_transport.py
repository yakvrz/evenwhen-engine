"""How a model call is sent over HTTP: a pooled connection per endpoint, a
hard deadline on each request, and retries with backoff on what is transient.

The pipeline runs requests in parallel via ``ThreadPoolExecutor``. We stay
synchronous (rather than asyncio) because each stage has a fixed work list,
waits for all of it, then moves on. ``async`` would
let us pack more concurrent requests per process, but it would also make every
provider Protocol and call site a coroutine — large blast radius for
modest wall-clock improvement on workloads that are already I/O-parallel.

What we *do* fix is the per-request overhead. ``urllib.request.urlopen`` opens
a fresh TCP+TLS connection on every call; at parallelism 12 across hundreds of
judge calls that's significant. ``_ChatTransport`` below pools connections per
(scheme, host, port) — check-out / check-in, keyed by endpoint rather than by
thread — so reuse survives the per-call watchdog thread that ``_post_once``
spawns for its hard deadline. Stale connections fail loudly and bubble up as
``TransientProviderError`` so the retry-with-backoff layer kicks in
and reopens.
"""

from __future__ import annotations

import http.client
import json
import queue
import random
import re
import select
import threading
import time
from collections.abc import Mapping
from dataclasses import dataclass
from urllib.parse import urlparse

from evenwhen.core.provider_errors import (
    ProviderStatusError,
    ProviderTimeoutError,
    ProviderUnreachableError,
    RetryableStatusError,
    TransientProviderError,
    counted,
)
from evenwhen.core.refusal import RefusedValue

#: How many times a model's call is sent before a transient failure fails it, where its
#: client is given no other number.
DEFAULT_NETWORK_ATTEMPTS = 3


def default_network_attempts() -> int:
    """:data:`DEFAULT_NETWORK_ATTEMPTS`, for a client given no other number."""
    return DEFAULT_NETWORK_ATTEMPTS


PROVIDER_RETRY_BASE_BACKOFF_SECONDS = 1.0

#: The statuses retried: a timeout, a rate limit, a server's failure, and
#: Anthropic's 529, its API overloaded.
PROVIDER_RETRYABLE_HTTP_STATUS = frozenset({408, 425, 429, 500, 502, 503, 504, 529})

#: The statuses that say the request timed out, whether a response carries
#: one as its HTTP status or as the error code of its body: each is a
#: :class:`ProviderTimeoutError`, billed like one.
_TIMEOUT_STATUSES = frozenset({408, 504})


class _ChatTransport:
    """Connection-pooled POST client for chat completions.

    Reuse is the point: ``urllib.request.urlopen`` reopens TCP+TLS on every call,
    which at parallelism 12 over hundreds of judge calls is real handshake overhead.
    Connections are pooled per (scheme, host, port) with check-out / check-in: a
    healthy connection returns to the idle set for the next call; a broken or
    timed-out one is closed and never pooled.

    The pool is keyed by endpoint, not by thread. That matters because ``_post_once``
    runs each request inside a short-lived watchdog thread to enforce a hard per-call
    deadline — a thread-local cache would be empty in every one of those threads, so
    no connection would ever be reused and an abandoned-on-timeout thread would leak
    its socket.
    An endpoint pool survives across watchdog threads, and a timed-out request still
    closes its connection (it raises on the socket timeout → ``_close``), so nothing
    leaks. ``HTTP(S)Connection`` is not thread-safe; check-out removes a connection
    from the idle set, so only one caller ever holds a given one at a time. A
    pooled connection the server closed while it sat idle (its keep-alive
    timeout — uvicorn's is five seconds) is found at check-out and dropped
    (``_dropped_while_idle``), never handed to a request: a request sent on it
    fails only after the send, as ``RemoteDisconnected``, and that failure is
    the pool's own, not the endpoint's — the runner would retry it and the
    call-log health would charge the endpoint a provider error it never made.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._idle: dict[tuple[str, str, int], list[http.client.HTTPConnection]] = {}
        # Cumulative counts, cheap to keep (a lock, no I/O): how many connections were
        # freshly opened (a TCP+TLS handshake) vs picked up out of the idle pool. The
        # diagnostic use: opened_total climbing roughly in step with call volume while
        # reused_total stays flat means the pool isn't actually absorbing repeat calls;
        # a healthy majority-reused ratio rules that out.
        self._opened_total = 0
        self._reused_total = 0
        self._stale_dropped_total = 0

    def post(self, url: str, headers: Mapping[str, str], body: bytes,
             timeout: float) -> tuple[int, bytes, dict[str, str]]:
        """One POST, its answer read whole. A connection a request failed on,
        whatever failed, is closed and never pooled."""
        parsed = urlparse(url)
        scheme = parsed.scheme
        host = parsed.hostname
        if not host:
            raise RefusedValue(f"invalid URL host in {url!r}")
        port = parsed.port or (443 if scheme == "https" else 80)
        path = parsed.path or "/"
        if parsed.query:
            path = f"{path}?{parsed.query}"

        key = (scheme, host, port)
        conn = self._checkout(key, timeout)
        try:
            conn.request("POST", path, body=body, headers=dict(headers))
            response = conn.getresponse()
            data = response.read()
        except BaseException:
            self._close(conn)  # broken / timed-out → never return it to the pool
            raise
        self._checkin(key, conn)  # healthy → reuse on the next call
        return response.status, data, dict(response.getheaders())

    def _checkout(self, key: tuple[str, str, int], timeout: float) -> http.client.HTTPConnection:
        with self._lock:
            bucket = self._idle.get(key)
            while bucket:
                conn = bucket.pop()
                if self._dropped_while_idle(conn):
                    self._stale_dropped_total += 1
                    self._close(conn)
                    continue
                self._reused_total += 1
                # A pooled connection kept the timeout it was opened with; http.client applies the
                # socket timeout at connect, so a reused conn would ignore this caller's timeout
                # (a slow judge request reusing a counterpart's connection times out early).
                # Reset it.
                conn.timeout = timeout
                sock = getattr(conn, "sock", None)
                if sock is not None:
                    sock.settimeout(timeout)
                return conn
        # Open outside the lock (it does a TCP+TLS handshake); concurrent callers each
        # just open their own — peak idle size is bounded by peak concurrency.
        conn = self._open(key[0], key[1], key[2], timeout)
        with self._lock:
            self._opened_total += 1
        return conn

    @staticmethod
    def _dropped_while_idle(conn: http.client.HTTPConnection) -> bool:
        """Whether the peer closed this connection while it sat in the pool.
        An idle keep-alive socket has nothing to read; one that polls readable
        holds an EOF (or bytes no request asked for), and the next request on
        it dies after the send. Polled without blocking, so a live connection
        costs one ``select``. A connection whose socket is already gone is left
        to http.client, which reconnects on the next request."""
        sock = getattr(conn, "sock", None)
        if sock is None or not hasattr(sock, "fileno"):
            return False
        try:
            readable, _, _ = select.select([sock], [], [], 0)
        except (OSError, ValueError):
            return True
        return bool(readable)

    def _checkin(self, key: tuple[str, str, int], conn: http.client.HTTPConnection) -> None:
        with self._lock:
            self._idle.setdefault(key, []).append(conn)

    @staticmethod
    def _open(scheme: str, host: str, port: int, timeout: float) -> http.client.HTTPConnection:
        if scheme == "https":
            return http.client.HTTPSConnection(host, port, timeout=timeout)
        if scheme == "http":
            return http.client.HTTPConnection(host, port, timeout=timeout)
        raise RefusedValue(f"unsupported URL scheme {scheme!r}")

    @staticmethod
    def _close(conn: http.client.HTTPConnection) -> None:
        try:
            conn.close()
        except Exception:
            pass

    def stats(self) -> dict[str, object]:
        """Cheap snapshot of pool health (a lock, no I/O — safe to sample often): idle
        (checked-in, reusable) connection count per endpoint, plus the cumulative
        opened-vs-reused totals since process start. This is the only reuse signal
        available from inside the process; OS-level socket state (``ESTABLISHED`` /
        ``CLOSE_WAIT`` / ``TIME_WAIT``) is invisible here — ``http.client`` exposes no
        socket-state introspection; live OS state requires ``lsof``/``netstat`` against
        the running process.
        """
        with self._lock:
            idle_by_endpoint = {
                f"{scheme}://{host}:{port}": len(conns)
                for (scheme, host, port), conns in self._idle.items()
                if conns
            }
            return {
                "idle_connections": idle_by_endpoint,
                "idle_total": sum(len(conns) for conns in self._idle.values()),
                "opened_total": self._opened_total,
                "reused_total": self._reused_total,
                "stale_dropped_total": self._stale_dropped_total,
            }


_TRANSPORT = _ChatTransport()


def transport_stats() -> dict[str, object]:
    """Public snapshot of the shared pooled transport (see ``_ChatTransport.stats``).

    Covers every caller that shares this pool: the counterpart's model and the
    judge (through ``_post_once``) — one shared pool, keyed by (scheme, host,
    port). A stats snapshot alone cannot attribute reuse to one caller over
    another when they share a host; the per-call ``recorded_at`` field in the
    call log (``call_log.py``) narrows a time window down to one stage's
    calls.
    """
    return _TRANSPORT.stats()


@dataclass(frozen=True)
class _NetworkResult:
    body: str
    attempts: int
    # How many of the abandoned attempts (attempts - 1) failed with a timeout rather than a
    # retryable 5xx / connection drop. A timed-out request was billed server-side but its
    # response discarded — the true double-spend cost bills (``runs.cost_report``).
    timeout_attempts: int = 0


def post_with_deadline(
    *, url: str, headers: Mapping[str, str], body: bytes, timeout_seconds: float,
    max_attempts: int,
) -> _NetworkResult:
    """``body`` posted to ``url``, sent again after a transient failure, up to
    ``max_attempts`` times, each after a backoff that doubles."""
    last_error: Exception | None = None
    # Count how many abandoned attempts were timeouts (billed server-side, response discarded)
    # vs retryable 5xx / connection drops (typically not billed). Only timeouts are the true
    # double-spend cost bills; a 5xx that later succeeds must not inflate the bill.
    timeout_attempts = 0
    for attempt in range(1, max_attempts + 1):
        try:
            text = _post_once(url=url, headers=headers, body=body, timeout=timeout_seconds)
            return _NetworkResult(body=text, attempts=attempt, timeout_attempts=timeout_attempts)
        except TransientProviderError as exc:
            last_error = exc
            if isinstance(exc, ProviderTimeoutError):
                timeout_attempts += 1
            if attempt == max_attempts:
                break
            backoff = PROVIDER_RETRY_BASE_BACKOFF_SECONDS * (2 ** (attempt - 1))
            backoff *= 0.75 + random.random() * 0.5
            time.sleep(backoff)
        except Exception as exc:
            counted(exc, attempt, timeout_attempts)
            raise
    assert last_error is not None
    raise counted(last_error, max_attempts, timeout_attempts)


_ERROR_EXCERPT_CHARS = 300

_BEARER_TOKEN = re.compile(r"(?i)bearer\s+\S+")


def _error_excerpt(text: str) -> str:
    """The part of a provider error body an exception message may carry. The
    message is recorded verbatim as a call-log `reason`, so it is bounded and
    any echoed bearer token is scrubbed first: a gateway or proxy that reflects
    the request's Authorization header in its 401 body would otherwise write
    the key to disk."""
    return _BEARER_TOKEN.sub("Bearer [redacted]", text)[:_ERROR_EXCERPT_CHARS]


def _body_error_status(text: str) -> tuple[int, bool] | None:
    """The failure a 2xx body carries in place of a completion — ``(code,
    timed out)`` where the body is a JSON object whose top-level ``error``
    names a numeric ``code`` and no ``choices`` — else None. A body that is
    not JSON, or a completion, is not an error here; the chat provider's
    ``_parse_chat_response`` (`core/model_provider.py`) reads it."""
    try:
        doc = json.loads(text)
    except ValueError:
        return None
    if not isinstance(doc, dict) or doc.get("choices") or not isinstance(doc.get("error"), dict):
        return None
    error = doc["error"]
    code = error.get("code")
    if isinstance(code, bool) or not isinstance(code, int):
        return None
    metadata = error.get("metadata") if isinstance(error.get("metadata"), dict) else {}
    timed_out = code in _TIMEOUT_STATUSES or metadata.get("error_type") == "timeout"
    return code, timed_out


def _status_failure(status: int, text: str) -> Exception | None:
    """The error a response's status, or an error a gateway relays in its body under a success
    status, makes of it; None where the response is a completion."""
    if status < 400:
        # A gateway can answer 200 with the upstream's failure in the body:
        # OpenRouter relays an upstream timeout as ``{"error": {"code":
        # 504, "metadata": {"error_type": "timeout"}}}`` under HTTP 200,
        # with no ``choices``. Read as a completion, that body would fail
        # the call outright; it is the same failure the status would have
        # carried, and is classified as that status is.
        body_error = _body_error_status(text)
        if body_error is not None:
            code, timed_out = body_error
            message = (
                f"LLM provider HTTP {status} carrying error {code}: {_error_excerpt(text)}"
            )
            if timed_out:
                return ProviderTimeoutError(message)
            if code in PROVIDER_RETRYABLE_HTTP_STATUS:
                return RetryableStatusError(message, code)
            return ProviderStatusError(message, code)
    if status >= 400:
        message = f"LLM provider HTTP {status}: {_error_excerpt(text)}"
        # A 429 is usually a transient rate limit (retryable), but OpenAI's
        # "insufficient_quota" 429 is a hard exhaustion — is_insufficient_balance's own
        # contract says every remaining call will also fail. Folding it into the generic
        # 429-is-retryable bucket burns the full backoff ladder (DEFAULT_NETWORK_ATTEMPTS
        # retries with exponential sleeps) on a call that can never succeed, before the
        # caller ever gets a chance to see it and abort. Raise it non-retryable instead.
        if status == 429 and "insufficient_quota" in text.lower():
            return ProviderStatusError(message, status)
        if status in _TIMEOUT_STATUSES:
            return ProviderTimeoutError(message)
        if status in PROVIDER_RETRYABLE_HTTP_STATUS:
            return RetryableStatusError(message, status)
        return ProviderStatusError(message, status)
    return None


def _post_once(*, url: str, headers: Mapping[str, str], body: bytes, timeout: float) -> str:
    result_queue: queue.Queue[tuple[bool, str | BaseException]] = queue.Queue(maxsize=1)

    def run() -> None:
        try:
            status, data, _response_headers = _TRANSPORT.post(url, headers, body, timeout)
        except TimeoutError as exc:
            # Request sent, no response before the socket deadline: billed server-side but
            # discarded. socket.timeout subclasses OSError, so this branch must precede the
            # generic OSError catch below to be classified as a timeout, not a plain transient.
            result_queue.put(
                (False, ProviderTimeoutError(f"LLM provider request timed out: {exc}"))
            )
            return
        except (http.client.HTTPException, ConnectionError, OSError) as exc:
            # A non-timeout OSError can still be a read timeout surfaced as "timed out" by the
            # socket layer without raising socket.timeout on every platform; treat that text as
            # a timeout too, otherwise a plain connection drop (not billed) is a transient retry.
            if isinstance(exc, TimeoutError) or "timed out" in str(exc).lower():
                result_queue.put(
                    (False, ProviderTimeoutError(f"LLM provider request timed out: {exc}"))
                )
            else:
                result_queue.put(
                    (False, ProviderUnreachableError(f"LLM provider request failed: {exc}"))
                )
            return
        except BaseException as exc:
            result_queue.put((False, exc))
            return
        text = data.decode("utf-8", errors="replace")
        failure = _status_failure(status, text)
        if failure is not None:
            result_queue.put((False, failure))
            return
        result_queue.put((True, text))

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    try:
        ok, value = result_queue.get(timeout=timeout)
    except queue.Empty as exc:
        # The per-call watchdog deadline elapsed with the request still in flight: it was sent
        # and is presumably being processed server-side (billed), but we abandon the response.
        raise ProviderTimeoutError(
            f"LLM provider request exceeded timeout_seconds={timeout}"
        ) from exc
    if not ok:
        raise value
    return str(value)
