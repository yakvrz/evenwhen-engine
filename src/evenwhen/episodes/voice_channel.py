"""The channel to the agent's voice endpoint: what it is opened with, its opening,
and the agent's frames read as the protocol says.

**The channel** is a websocket to the address the endpoint's variable holds
(:func:`~evenwhen.authoring.reply.variable`), or the address its registration gives, opened with the
session id's header, the account's headers, the secret headers and one
``traceparent`` for the whole episode. Where the
endpoint names account parameters, the player's first frame, sent as the
channel opens and before the agent's is read, is the start message,
``{"type": "start", "parameters"}``, each parameter the account's value
under the key it names, as the episode's row keeps the account; the player
sends no other text frame. The agent's first frame is
``{"type": "ready", "clock": <its Unix time>, "encoding", "sample_rate"}``:
the offset between that clock and the player's as the frame arrived maps
the agent's times onto the episode's; and the format of
its audio (:mod:`~evenwhen.episodes.agent_audio`), PCM at the
line's rate where it names none. Audio both ways is binary frames of
:data:`~evenwhen.package.spoken.FRAME_SECONDS` in the agent's format, each
of the agent's converted to the line's as it arrives and each the agent is
sent converted from it as it is sent. The agent's text frames ``clear``,
``call``, ``instructions`` and ``done`` drop its frames not yet played,
report a call or what it was told, placed at the ``at`` the frame gives,
the agent's time mapped through the offset, or else by the moment it
arrived, whichever is earlier, an ``at`` more than
:data:`~evenwhen.episodes.voice_line.AT_SLACK_SECONDS` before the channel opened or after the frame
arrived failing as out of the protocol, and end the episode; the agent closing the channel with a
normal close, 1000, ends it as ``done`` does.

**A phone number or a SIP address** in the endpoint's variable, ``tel:+<E.164 number>`` or
``sip:user@host``, is no channel: Evenwhen's service calls it through the telephone network,
and nothing here opens it (:func:`telephone_address`). A call to a phone number carries no
header; a SIP call carries each in its INVITE.

A channel with secret headers
follows no redirect, which fails it as the agent's, so the headers reach no
address but the one the endpoint's variable holds, or a proxy the
environment or the system's settings name for it. A registration's channel
follows none either, reads no proxy, and connects only as a registration
connects, under its connection policy, to an address it checked and over the policy's TLS
(:func:`~evenwhen.package.connections.connection_to`). A failure says what
the channel gave with each secret header's value redacted, in the forms
:func:`~evenwhen.authoring.reply.redacted` names, and the channel's
connection logs nothing at debug, where it would log each header it sends.
"""
from __future__ import annotations

import collections
import contextlib
import json
import logging
import math
import re
import threading
import time
from collections.abc import Mapping, Sequence
from typing import Any
from urllib.parse import urlsplit

from websockets.exceptions import (
    ConnectionClosed,
    InvalidStatus,
    InvalidURI,
    WebSocketException,
)
from websockets.frames import CloseCode
from websockets.sync.client import ClientConnection, connect
from websockets.uri import parse_uri

from evenwhen.authoring.reply import redacted, secret_values, unfollowed, variable
from evenwhen.authoring.voice import VoiceEndpoint
from evenwhen.core.report_format import counted
from evenwhen.episodes.agent_audio import AgentAudio
from evenwhen.episodes.agent_line import Closed, Connected, Received, Sent
from evenwhen.episodes.call_interface import by_telephone
from evenwhen.package.connections import ConnectionPolicy, connection_to

#: How long the player waits for the channel to open and the agent's first
#: frame to arrive, and for the counterpart's session to start and to close.
OPEN_SECONDS = 10.0

#: The longest the counterpart's session waits for the agent's channel, from
#: the session's start to the line's: the channel's opening and then its
#: ``ready``, each waited for up to :data:`OPEN_SECONDS`.
CHANNEL_WAIT_SECONDS = 2 * OPEN_SECONDS


#: An E.164 number: a plus, then at most 15 digits, the first not 0.
E164 = re.compile(r"\+[1-9][0-9]{1,14}")
#: A SIP address: its user, its host and any parameters.
_SIP = re.compile(r"sips?:[^@\s;]+@[^@\s;]+(;\S*)?", re.IGNORECASE)
#: What the name of a header a SIP call carries begins with: a custom SIP header's.
SIP_HEADER_PREFIX = "X-"
#: The custom SIP header a SIP call carries its trace context in.
SIP_TRACEPARENT = "X-Traceparent"

#: Why the agent's channel failed where the agent closed it other than by a
#: normal close, and before its ``done``.
CLOSED_EARLY = "the agent closed its voice channel before the conversation ended"


class AgentFailed(Exception):
    """What the agent did out of the channel's protocol."""


class _Undebugged(logging.LoggerAdapter):
    """The logger the channel's connection logs through: websockets' own,
    logging nothing at debug, whatever level the process logs at, since at
    debug it logs every header it sends, the secret headers' values among
    them."""

    def isEnabledFor(self, level: int) -> bool:  # noqa: N802 — the name logging calls
        return level > logging.DEBUG and super().isEnabledFor(level)


_CHANNEL_LOG = _Undebugged(logging.getLogger("websockets.client"))


class _Redirected(WebSocketException):
    """A handshake of a channel with secret headers answered with a
    redirect: its status, and the ``Location`` it names."""

    def __init__(self, code: int, location: str | None) -> None:
        super().__init__(f"the handshake was answered with a redirect, {code}")
        self.code, self.location = code, location


class _Unredirecting(ClientConnection):
    """The agent's channel where its endpoint has secret headers or is a
    registration's: a redirect answering the handshake fails it, never
    followed, since websockets would follow it to another address keeping
    every header but those it takes for a credential, and to an address no
    registration checked."""

    def handshake(self, *given: Any, **named: Any) -> None:
        try:
            super().handshake(*given, **named)
        except InvalidStatus as refused:
            if 300 <= refused.response.status_code < 400:
                raise _Redirected(refused.response.status_code,
                                  refused.response.headers.get("Location")) from None
            raise


def unframed(held: bytes, audio: AgentAudio) -> str:
    """Why a binary message of the agent's is out of the protocol, its audio
    in the format ``audio``: it is not a whole number of that format's
    frames, one or more; ``""`` where it is."""
    size = audio.frame_bytes
    if held and not len(held) % size:
        return ""
    return (f"the agent sent {len(held)} bytes of audio, and its audio, {audio.encoding} at "
            f"{audio.sample_rate} samples a second, must be sent in frames of {size} bytes")


def a_time(given: Any) -> bool:
    """Whether ``given`` is a time as the agent gives one, its Unix time in
    seconds: a number, never ``true`` or ``false``, finite as a float."""
    try:
        return (not isinstance(given, bool) and isinstance(given, (int, float))
                and math.isfinite(given))
    except OverflowError:
        return False


def report(held: str, hidden: Sequence[str]) -> Mapping[str, Any]:
    """A text frame of the agent's, read; one that is no JSON object fails,
    saying it with the values ``hidden`` redacted."""
    try:
        report = json.loads(held)
    except ValueError as unreadable:
        raise AgentFailed("the agent sent a text frame that is not JSON: "
                           f"{_excerpt(held, hidden)!r}") from unreadable
    except RecursionError as unreadable:
        raise AgentFailed("the agent sent a text frame nested too deep to read as JSON: "
                           f"{_excerpt(held, hidden)!r}") from unreadable
    if not isinstance(report, dict):
        raise AgentFailed("the agent sent a text frame that isn't an object: "
                           f"{_excerpt(held, hidden)!r}")
    return report


def _excerpt(said: str, hidden: Sequence[str]) -> str:
    """The first 200 characters of what the agent ``said``, the values
    ``hidden`` redacted before it is cut."""
    return redacted(said, hidden)[:200]


def channel_address(endpoint: VoiceEndpoint, session: str, account: Any, sent_trace: str
                    ) -> tuple[str, dict[str, str], str | None, tuple[str, ...]] | str:
    """What the channel to the agent is opened with, read without reaching
    the agent: its address, the endpoint's own or its variable's, which
    websockets parses as it would to connect, any it cannot parse failing,
    its scheme, host, port or brackets, the headers it is opened with, the
    start message, None where the endpoint names no parameters, and the
    secret headers' values among the headers; or why it cannot be opened."""
    headers = {"traceparent": sent_trace}
    if endpoint.session_id_header is not None:
        headers[endpoint.session_id_header] = session
    for header, key in endpoint.account_headers.items():
        if not isinstance(account, Mapping) or key not in account:
            return (f"the header {header} carries the account's {key!r}, and the account doesn't "
                    f"have it: {account!r}")
        headers[header] = str(account[key])
    parameters = {}
    for parameter, key in endpoint.account_parameters.items():
        if not isinstance(account, Mapping) or key not in account:
            return (f"the parameter {parameter} carries the account's {key!r}, and the account "
                    f"doesn't have it: {account!r}")
        parameters[parameter] = account[key]
    start = json.dumps({"type": "start", "parameters": parameters}) if parameters else None
    url = endpoint.url or (variable(endpoint.url_env_var) if endpoint.url_env_var else None)
    if not url:
        return f"set {endpoint.url_env_var} to the agent's voice endpoint"
    if by_telephone(url):
        return telephone_address(url, endpoint, headers, start)
    try:
        parse_uri(url)
    except (InvalidURI, ValueError) as invalid:
        unparsed = invalid if isinstance(invalid, InvalidURI) else InvalidURI(url, str(invalid))
        return f"the agent's voice channel at {url} did not open: {unparsed}"
    try:
        secrets = secret_values(endpoint.secret_headers)
    except RuntimeError as unset:
        return str(unset)
    return url, {**headers, **secrets}, start, tuple(secrets.values())


def telephone_address(url: str, endpoint: VoiceEndpoint, headers: Mapping[str, str],
                      start: str | None) -> tuple[str, dict[str, str], None, tuple[str, ...]] | str:
    """What a call to the agent at a phone number or SIP address is placed with, as
    :func:`channel_address` gives it, or why it cannot be. A phone number is ``tel:`` and an
    E.164 number, and the call carries no header. A SIP address carries every header in its
    INVITE as a custom SIP header, which begins with :data:`SIP_HEADER_PREFIX`, the trace
    context as :data:`SIP_TRACEPARENT`. Neither carries a start message."""
    if start is not None:
        return (f"a call to a phone number or SIP address carries no start message, and the "
                f"endpoint names the parameters {', '.join(sorted(endpoint.account_parameters))}")
    if url.partition(":")[0].lower() == "tel":
        if not E164.fullmatch(url[4:]):
            return (f"the agent's address {url} is no phone number: a phone number is tel: and an "
                    "E.164 number, such as tel:+12025550123")
        named = [*endpoint.account_headers, *endpoint.secret_headers]
        if named:
            return (f"a call to a phone number carries no headers, and the endpoint names "
                    f"{', '.join(named)}; reach the agent at a SIP address to send them")
        return url, {}, None, ()
    if not _SIP.fullmatch(url):
        return f"the agent's address {url} is no SIP address, such as sip:agent@example.com"
    try:
        secrets = secret_values(endpoint.secret_headers)
    except RuntimeError as unset:
        return str(unset)
    sent = {SIP_TRACEPARENT: headers["traceparent"],
            **{name: value for name, value in headers.items() if name != "traceparent"},
            **secrets}
    unnamed = [name for name in sent if not name.lower().startswith(SIP_HEADER_PREFIX.lower())]
    if unnamed:
        return (f"a SIP call carries each header in its INVITE as a custom SIP header, whose name "
                f"begins with {SIP_HEADER_PREFIX}, and the endpoint names {', '.join(unnamed)}")
    return url, sent, None, tuple(secrets.values())


def open_channel(held: contextlib.ExitStack, url: str, headers: Mapping[str, str],
                 start: str | None, hidden: Sequence[str], *,
                 connections: ConnectionPolicy | None = None
                 ) -> tuple[Any, float, AgentAudio, float] | str:
    """The channel to the agent at ``url``, opened with ``headers`` for as
    long as ``held`` holds it, sent the start message ``start`` first where
    there is one, and the agent's first frame ``ready``: the connection, the
    agent's clock less the player's as ``ready`` arrived, so the time the
    agent took to send it adds nothing to the offset, the format of the
    agent's audio ``ready`` names, and when the player began to open it, as
    Unix time; or why it did not open, saying what the channel gave with the
    secret headers' values, ``hidden``, redacted. A channel with secret
    headers follows no redirect (:class:`_Unredirecting`). A registration's channel, opened
    under its ``connections``, follows none either, and is opened on a connection to an
    address it checked under them, with their TLS, so no proxy is read.
    It takes in every frame the agent sends however many wait unread, so that
    once the call ends and the line stops reading, the agent's answer to the
    close is still read and the channel closes at once."""
    if by_telephone(url):
        return (f"the agent is at {url}, a phone number or SIP address, which only Evenwhen's "
                "service calls, through the telephone network")
    opened = time.time()
    connection = None
    tls = {}
    if connections is not None:
        connection = connection_to(url, OPEN_SECONDS, connections)
        if isinstance(connection, str):
            return f"the agent's voice channel at {url} {connection}"
        if urlsplit(url).scheme == "wss":
            tls["ssl"] = connections.context()
    try:
        socket = held.enter_context(connect(
            url, sock=connection, additional_headers=headers, open_timeout=OPEN_SECONDS,
            max_size=None, max_queue=None, compression=None, logger=_CHANNEL_LOG,
            create_connection=_Unredirecting if hidden or connections is not None else None, **tls))
        if start is not None:
            socket.send(start)
        first = socket.recv(timeout=OPEN_SECONDS)
    except _Redirected as redirected:
        if not hidden:
            return (f"the agent's voice channel at {url} did not open: it answered HTTP "
                    f"{redirected.code}, a redirect, and a registered address doesn't follow "
                    "redirects")
        return (f"the agent's voice channel at {url} did not open: "
                f"{unfollowed(redirected.code, url, redirected.location, hidden)}")
    except (OSError, TimeoutError, WebSocketException) as unopened:
        return (f"the agent's voice channel at {url} did not open: "
                f"{redacted(str(unopened), hidden)}")
    arrived = time.time()
    try:
        ready = report(first, hidden) if isinstance(first, str) else {}
        clock = ready.get("clock")
        if ready.get("type") != "ready" or not a_time(clock):
            raise AgentFailed(f"the agent's first frame is {_excerpt(str(first), hidden)!r}, and "
                               "it must be {\"type\": \"ready\", \"clock\": <its Unix time>}")
        audio = AgentAudio.named_in(ready)
    except AgentFailed as why:
        return str(why)
    except ValueError as unnamed:
        return redacted(str(unnamed), hidden)
    return socket, float(clock) - arrived, audio, opened


class ChannelLine:
    """The agent's line as a websocket to the address it is ``reached`` at
    (:class:`~evenwhen.episodes.call_interface.AgentReached`), opened by :func:`open_channel`,
    under ``connections`` where it is a registration's: the default
    :class:`~evenwhen.episodes.agent_line.AgentLine`."""

    #: How many lines this process has opening or open, and the lock that counts them.
    _under_way = 0
    _counting = threading.Lock()

    def __init__(self, reached: Any, connections: ConnectionPolicy | None = None) -> None:
        self.reached, self.connections = reached, connections
        self._held = contextlib.ExitStack()
        self._socket: Any = None
        self._counted = False
        #: When each frame sent to the agent and not yet taken as :class:`Sent` was sent.
        self._sent: collections.deque[float] = collections.deque()

    def connect(self) -> Connected | str:
        """The line opened, or why it did not open; where other calls were under way, that says
        a model provider may cap how many live sessions run at once, and what plays fewer."""
        reached = self.reached
        with ChannelLine._counting:
            others = ChannelLine._under_way
            ChannelLine._under_way += 1
        self._counted = True
        opened = open_channel(self._held, reached.url, reached.headers, reached.start,
                              reached.hidden, connections=self.connections)
        if isinstance(opened, str):
            self._uncount()
            unopened = opened.startswith(f"the agent's voice channel at {reached.url} ")
            return opened + _while_others(others) if unopened else opened
        self._socket, offset, audio, began = opened
        return Connected(offset, audio, began)

    def send(self, frame: bytes) -> bool:
        try:
            self._socket.send(frame)
        except ConnectionClosed:
            return False
        self._sent.append(time.time())
        return True

    def take(self, timeout: float) -> Received | Sent | Closed | None:
        if self._sent:
            return Sent(self._sent.popleft())
        try:
            return Received(self._socket.recv(timeout=timeout), time.time())
        except TimeoutError:
            return None
        except ConnectionClosed as closed:
            return Closed(closed.rcvd is not None
                          and closed.rcvd.code == CloseCode.NORMAL_CLOSURE)

    def close(self) -> None:
        self._uncount()
        self._held.close()

    def _uncount(self) -> None:
        if self._counted:
            self._counted = False
            with ChannelLine._counting:
                ChannelLine._under_way -= 1


def _while_others(others: int) -> str:
    """What a channel that did not open adds where ``others`` calls were under way as it opened:
    model providers cap how many live sessions run at once, the agent's and Evenwhen's alike."""
    if not others:
        return ""
    return (f". {counted(others, 'other call')} {'was' if others == 1 else 'were'} under way: "
            "model providers cap how many live sessions run at once, and a lower "
            "--max-parallelism plays fewer calls at once")
