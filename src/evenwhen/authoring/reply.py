"""How a package reaches its agent: ``reply``, which ``agent.py`` defines,
and what it returns.

``reply(messages, session_id, account, traceparent)`` sends the conversation so
far to the agent and returns a :class:`Reply`. ``messages`` holds every turn
of the conversation so far, the agent's and the simulated user's alike, oldest
first, each ``{"sender", "text"}`` with its sender ``"agent"`` or
``"simulated_user"``; the last, the simulated user's, is the one to answer; on the
agent's first turn where it opens (``AGENT_OPENS``), it holds none.
``session_id`` is fresh and opaque for every attempt, and the agent carries
it as its conversation id. ``account`` is what the package's
``create_account`` returned. ``traceparent`` is a W3C trace context, sent as
the ``traceparent`` header so the agent's spans for the turn join
Evenwhen's trace.

The body is the operator's code. :func:`chat_endpoint` builds the common
case, one JSON request to an HTTP endpoint and one JSON answer.

A declared endpoint's address and its secret headers, each carrying a credential, are named
by variables (:func:`secret_headers_of`), whose values are looked up in what the caller of a run
gives (:func:`variables_from`): on the command line, the environment. The values are looked up
as the endpoint is reached (:func:`secret_values`) and sent
to no address but the one its variable holds, or a proxy the environment or
the system's settings name for it: an endpoint with secret headers follows
no redirect (:func:`unfollowed`), and opens its own connection, so an
opener ``agent.py`` installs does not apply to it. Where a failure records
text the endpoint gave, each value it holds, in the forms :func:`redacted`
names, is first written as :data:`REDACTED`.
"""
from __future__ import annotations

import http.client
import json
import re
import secrets
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any

#: The value of a variable a package names, by its name; None where it has none.
Variables = Callable[[str], str | None]

#: Where the variables a package names are looked up while a caller's work runs.
_VARIABLES: ContextVar[Variables | None] = ContextVar("variables", default=None)

#: The sender of each turn ``reply`` is handed in ``messages``.
AGENT_SENDER = "agent"
SIMULATED_USER_SENDER = "simulated_user"

#: What a recorded turn holds as the sender of a turn of the simulated user's. A
#: conversation's digest covers it, so it stays as recorded and only ``reply``
#: is handed :data:`SIMULATED_USER_SENDER` (:func:`as_handed`).
COUNTERPART_SENDER = "counterpart"

#: How long :func:`chat_endpoint` waits for the agent to answer one turn.
TIMEOUT_SECONDS = 200.0

#: How much of what the agent's endpoint gave in a failure the failure says.
_EXCERPT_CHARS = 300

#: What a recorded text holds where a secret header's value was.
REDACTED = "[redacted]"

#: The shortest part of a secret header's value, between whitespace, or a
#: run of its letters and digits, that a text is redacted of on its own.
_SHORTEST_PART = 8

#: A run of letters and digits.
_ALPHANUMERIC = re.compile(r"[A-Za-z0-9]+")

#: A header's name: an HTTP token.
_HEADER_NAME = re.compile(r"[!#$%&'*+\-.^_`|~0-9A-Za-z]+")

#: An environment variable's name.
_VARIABLE_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")

#: The schemes an endpoint is reached at, the only ones a failure names.
_SCHEMES = frozenset({"http", "https", "ws", "wss"})

#: The headers HTTP sets itself or that frame the connection, by their names
#: in lower case, and the prefix of the websocket handshake's own.
_FRAMING = frozenset({"host", "connection", "upgrade", "content-length", "transfer-encoding"})
_HANDSHAKE_PREFIX = "sec-websocket-"


@dataclass(frozen=True, kw_only=True)
class Reply:
    """What ``reply`` returns: one turn of the agent's. It has the response's
    text, the tool calls the agent made if the reply itself reports them, each
    ``{"name", "arguments", "result"}`` with ``"error"`` if the call failed,
    whether the agent ended the conversation, and the instructions you gave
    the agent, if the reply reports them."""

    text: str
    calls: Sequence[Mapping[str, Any]] = field(default_factory=tuple)
    done: bool = False
    instructions: str = ""


def as_handed(turns: Sequence[Mapping[str, str]]) -> list[dict[str, str]]:
    """Recorded turns as ``reply`` is handed them in ``messages``."""
    return [{**one, "sender": SIMULATED_USER_SENDER if one["sender"] == COUNTERPART_SENDER
             else one["sender"]} for one in turns]


def traceparent() -> str:
    """A W3C trace context for one request: a fresh trace id, so the spans
    exported for it are told apart by it."""
    return f"00-{secrets.token_hex(16)}-{secrets.token_hex(8)}-01"


def chat_body(messages: Sequence[Mapping[str, str]], message_field: str,
              sends_history: bool) -> dict[str, Any]:
    """The JSON body of one turn of a chat endpoint: at ``message_field``, the
    simulated user's newest message alone, nothing where the agent opens; or,
    where ``sends_history``, every turn ``messages`` holds as a chat list, the
    agent's under the role ``assistant`` and the simulated user's under
    ``user``."""
    if sends_history:
        return {message_field: [
            {"role": "assistant" if one["sender"] == AGENT_SENDER else "user",
             "content": one["text"]} for one in messages]}
    return {message_field: messages[-1]["text"]} if messages else {}


@contextmanager
def variables_from(variables: Variables) -> Iterator[None]:
    """Look each variable a package names up in ``variables`` while the block runs, in this
    thread and in what it starts with its context."""
    token = _VARIABLES.set(variables)
    try:
        yield
    finally:
        _VARIABLES.reset(token)


def variable(name: str) -> str | None:
    """The value of the variable ``name``, as :func:`variables_from` gives it; None where it
    has none. Asked with nothing to look it up in, it raises :class:`RuntimeError`."""
    variables = _VARIABLES.get()
    if variables is None:
        raise RuntimeError("a package's endpoint was reached with no lookup of the variables it "
                           "names")
    return variables(name)


def chat_endpoint(*, url_env_var: str, session_id_header: str, message_field: str,
                  text_field: str, sends_history: bool,
                  account_headers: Mapping[str, str] | None = None,
                  secret_headers: Mapping[str, str] | None = None,
                  done_field: str | None = None,
                  instructions_field: str | None = None) -> Callable[..., Reply]:
    """A ``reply`` that posts each turn to the agent's HTTP endpoint as JSON.

    The endpoint's address is looked up by the variable ``url_env_var`` at every turn
    (:func:`variable`). The session id goes in the header
    ``session_id_header``, the ``traceparent`` in its own header, each
    header of ``account_headers`` carries the value the account holds under
    the key it names, and each header of ``secret_headers`` the value of the
    variable it names, looked up at every turn: a credential, which
    is sent to no address but the one ``url_env_var`` holds, or a proxy the
    environment or the system's settings name for it, since an endpoint with
    secret headers follows no redirect; with them, it opens its own
    connection, so an opener ``agent.py`` installs does not apply to it. The
    body holds, at ``message_field``, the simulated user's newest message alone
    — nothing where the agent opens — or, where ``sends_history``, every
    turn ``messages`` holds as a chat list: the agent's under the role
    ``assistant`` and the simulated user's under ``user``. The answer's text is
    read at ``text_field``, whether the conversation is over at ``done_field``,
    and the instructions the operator gave the agent for the turn at
    ``instructions_field``. A failure that says what the endpoint gave says
    it with each secret header's value redacted, in the forms
    :func:`redacted` names; the agent's answers are kept as it gave them."""
    headers_of = dict(account_headers or {})
    secret_of = secret_headers_of("chat_endpoint(secret_headers=...)", secret_headers,
                                  session_id_header=session_id_header,
                                  account_headers=headers_of, sets_itself=("Content-Type",))

    def reply(messages: Sequence[Mapping[str, str]], session_id: str, account: Any,
              traceparent: str) -> Reply:
        url = variable(url_env_var)
        if not url:
            raise RuntimeError(f"set {url_env_var} to the agent's endpoint")
        credentials = secret_values(secret_of)
        hidden = tuple(credentials.values())
        opened = (urllib.request.build_opener(_Unredirected).open if credentials
                  else urllib.request.urlopen)
        headers = {"Content-Type": "application/json", "traceparent": traceparent,
                   session_id_header: session_id, **_account_headers(headers_of, account)}
        headers.update(credentials)
        body = chat_body(messages, message_field, sends_history)
        request = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"),
                                         headers=headers, method="POST")
        raw = _posted(opened, request, url, url_env_var, hidden)
        return _read_answer(raw, hidden, text_field, done_field, instructions_field)

    reply.url_env_var = url_env_var
    return reply


def _account_headers(headers_of: Mapping[str, str], account: Any) -> dict[str, str]:
    """Each header that carries a value of the account, by the key ``headers_of`` names for it;
    refused where the account doesn't have it."""
    headers = {}
    for header, key in headers_of.items():
        if not isinstance(account, Mapping) or key not in account:
            raise RuntimeError(f"the header {header} carries the account's {key!r}, and the "
                               f"account doesn't have it: {account!r}")
        headers[header] = str(account[key])
    return headers


def _posted(opened: Callable[..., Any], request: urllib.request.Request, url: str,
            url_env_var: str, hidden: tuple[str, ...]) -> bytes:
    """What the agent's endpoint answered ``request`` with; a failure says what the endpoint gave
    with each of ``hidden`` redacted, and a redirect is refused where secret headers are sent."""
    try:
        with opened(request, timeout=TIMEOUT_SECONDS) as answered:
            raw = answered.read()
    except urllib.error.HTTPError as refused:
        if hidden and 300 <= refused.code < 400:
            raise RuntimeError(unfollowed(refused.code, url, refused.headers.get("Location"),
                                          hidden)) from refused
        said = redacted(refused.read().decode("utf-8", "replace"), hidden)
        raise RuntimeError(f"the agent answered {refused.code}: "
                           f"{said[:_EXCERPT_CHARS]}") from refused
    except http.client.InvalidURL as invalid:
        raise RuntimeError(f"{url_env_var}, or a redirect from its endpoint, has no valid "
                           f"address: {redacted(str(invalid), hidden)}") from invalid
    except http.client.HTTPException as broken:
        raise RuntimeError("the agent's endpoint gave a broken HTTP response: "
                           f"{type(broken).__name__}: {redacted(str(broken), hidden)}"
                           ) from broken
    return raw


def _read_answer(raw: bytes, hidden: tuple[str, ...], text_field: str, done_field: str | None,
                 instructions_field: str | None) -> Reply:
    """The agent's answer read from what its endpoint gave: its text, whether the conversation
    is over and the instructions given for the turn."""
    try:
        answer = json.loads(raw)
    except ValueError as unreadable:
        said = redacted(raw.decode("utf-8", "replace"), hidden)
        raise RuntimeError("the agent's answer is not JSON: "
                           f"{said[:_EXCERPT_CHARS]!r}") from unreadable
    text = answer.get(text_field) if isinstance(answer, Mapping) else None
    if not isinstance(text, str):
        raise RuntimeError(f"the agent's answer has no text at {text_field!r}")
    done = answer.get(done_field, False) if done_field else False
    if not isinstance(done, bool):
        raise RuntimeError(f"the agent's answer has {redacted_repr(done, hidden)} at "
                           f"{done_field!r}, which should be a boolean saying whether the "
                           "conversation is over")
    instructions = answer.get(instructions_field, "") if instructions_field else ""
    if not isinstance(instructions, str):
        raise RuntimeError(f"the agent's answer has {redacted_repr(instructions, hidden)} at "
                           f"{instructions_field!r}, which should be a string with the "
                           "instructions you gave the agent")
    return Reply(text=text, done=done, instructions=instructions)


def secret_headers_of(declared: str, secret_headers: Mapping[str, str] | None, *,
                      session_id_header: str | None, account_headers: Mapping[str, str],
                      sets_itself: Sequence[str] = ()) -> dict[str, str]:
    """The secret headers ``declared``, where they are written, declares, each
    header by the environment variable holding its whole value: a mapping,
    each header named by an HTTP token and each variable by an environment
    variable's name, and no header the session id's, the ``traceparent``, an
    account header, a header the endpoint sets itself, ``sets_itself``, one
    HTTP sets itself or that frames the connection, or another secret header,
    names compared ignoring case, as HTTP compares them, since a header is
    sent once. A bad declaration raises :class:`TypeError` or
    :class:`ValueError` naming where it is and never saying a variable it
    was given, which may be a credential written in its place."""
    if secret_headers is None:
        return {}
    if not isinstance(secret_headers, Mapping):
        raise TypeError(f"{declared}: secret_headers must be a mapping from each header's name to "
                        "the environment variable with its value")
    sent = {session_id_header: "the session id's header",
            "traceparent": "the traceparent header",
            **{header: f"the account header {header}" for header in account_headers},
            **{header: "a header the endpoint sets itself" for header in sets_itself}}
    taken = {name.lower(): what for name, what in sent.items() if isinstance(name, str)}
    for header, variable in secret_headers.items():
        if not isinstance(header, str):
            raise TypeError(f"{declared}: a header's name must be a text, and one isn't")
        if not _HEADER_NAME.fullmatch(header):
            raise ValueError(f"{declared}: a header's name must be an HTTP token, and one isn't")
        if not isinstance(variable, str):
            raise TypeError(f"{declared}: {header!r} is given a variable that isn't a text")
        if not _VARIABLE_NAME.fullmatch(variable):
            raise ValueError(f"{declared}: {header!r} is given a variable that isn't a valid "
                             "environment variable name")
        named = header.lower()
        if named in _FRAMING or named.startswith(_HANDSHAKE_PREFIX):
            raise ValueError(f"{declared}: {header!r} is a header HTTP sets itself or that "
                             "frames the connection")
        if named in taken:
            raise ValueError(f"{declared}: {header!r} is also {taken[named]}, and a header can "
                             "only be sent once")
        taken[named] = f"the secret header {header}"
    return dict(secret_headers)


def secret_values(secret_headers: Mapping[str, str], *,
                  named_by: str = "secret_headers") -> dict[str, str]:
    """Each of ``secret_headers`` with its value, looked up by the variable it names as the
    endpoint is reached (:func:`variable`). A variable that is unset
    or empty, or that holds what is not printable ASCII, raises
    :class:`RuntimeError` naming its header and ``named_by``, where it is
    named, never the variable, which may be a credential written where its
    name goes, nor what it holds: a value with a line break, or past ASCII,
    is refused here, since an HTTP client that cannot send a value names it
    in its error."""
    values = {}
    for header, name in secret_headers.items():
        value = variable(name) or ""
        if not value:
            raise RuntimeError(f"set the variable that {named_by} names for the {header} header")
        if not (value.isascii() and value.isprintable()):
            raise RuntimeError(f"set the variable that {named_by} names for the {header} header to "
                               "printable ASCII")
        values[header] = value
    return values


def redacted(text: str, values: Iterable[str]) -> str:
    """``text`` with every stretch it holds of a secret header's value of
    ``values`` written as :data:`REDACTED`: the value, each of its parts
    between whitespace and each run of its letters and digits 8 characters
    long or longer, and each of those as a JSON string writes it, as one
    writes it with each ``/`` escaped ``\\/``, and as a repr writes it
    between its quotes. Stretches that overlap or
    touch are written as one, so no part of a value stands beside the mark.
    A failure that cuts an excerpt of a text redacts it first, so the cut
    leaves no part of one either, and redacts a text before it takes its
    repr (:func:`redacted_repr`). An echo written any other way, such as in
    base64, URL-encoded or with ``\\u`` escapes, is not found."""
    covered = []
    for form in _forms(values):
        at = text.find(form)
        while at >= 0:
            covered.append((at, at + len(form)))
            at = text.find(form, at + 1)
    kept, shown = [], 0
    for start, stop in sorted(covered):
        if start > shown or not kept:
            kept += [text[shown:start], REDACTED]
        shown = max(shown, stop)
    return "".join(kept) + text[shown:]


def redacted_repr(value: Any, values: Iterable[str]) -> str:
    """The repr of ``value``, what an endpoint gave, with ``values``
    redacted (:func:`redacted`): a text is redacted before its repr is
    taken, since how a repr escapes a quote in a value turns on the quotes
    of the whole text; anything else, after."""
    if isinstance(value, str):
        return repr(redacted(value, values))
    return redacted(repr(value), values)


def _forms(values: Iterable[str]) -> set[str]:
    """Every stretch of text :func:`redacted` writes as :data:`REDACTED` for
    the secret headers' ``values``."""
    forms = set()
    for value in values:
        parts = {*value.split(), *_ALPHANUMERIC.findall(value)}
        for part in {value, *(one for one in parts if len(one) >= _SHORTEST_PART)}:
            written = json.dumps(part)[1:-1]
            forms |= {part, written, written.replace("/", "\\/"), repr(part)[1:-1]}
    return forms - {""}


def unfollowed(code: int, base: str, location: str | None, values: Iterable[str]) -> str:
    """What fails an endpoint with secret headers answered with a redirect,
    which it never follows, since the redirect would carry the headers to
    another address: the redirect's status, and the scheme and host its
    ``location`` names from ``base``, never its path or query, nor a user it
    names, nor a scheme no endpoint speaks, which an agent could fill with
    what it was sent, ``values`` redacted."""
    where = "a redirect that names no address"
    if location:
        try:
            parts = urllib.parse.urlsplit(urllib.parse.urljoin(base, location))
            where = (f"a redirect to {parts.scheme}://{parts.netloc.rpartition('@')[2]}"
                     if parts.scheme in _SCHEMES else
                     "a redirect to an address of another scheme")
        except ValueError:
            where = "a redirect to something that isn't an address"
    return (f"the agent answered {code}, {redacted(where, values)}, and an endpoint with secret "
            "headers follows no redirect")


class _Unredirected(urllib.request.HTTPRedirectHandler):
    """Follows no redirect, which urllib follows from a POST as a GET with
    every header the POST carried: a redirect's status is answered as the
    HTTP error it is, before its ``Location`` is read."""

    def http_error_302(self, *_given: Any) -> None:
        return None

    http_error_301 = http_error_303 = http_error_307 = http_error_308 = http_error_302
