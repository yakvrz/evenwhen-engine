"""A package's registration: how Evenwhen reaches the agent, a chat endpoint
over HTTP or a voice endpoint over a websocket, and the test hooks over HTTP,
declared in ``registration.json`` beside the package's files, in place of
``reply`` or ``speaks``, ``create_account`` and ``snapshot``, so no Python
adapts the agent to Evenwhen.

    {"agent": {"kind": "chat", "url": ..., "message_field": ..., "reply_field": ...,
               "done_field": ..., "history": ..., "session_header": ...,
               "account_headers": {header: field of the account},
               "headers": {header: variable holding its whole value}},
     "set_up": {"url": ..., "credential": variable},
     "read_records": {"url": ..., "credential": variable},
     "tear_down": {"url": ..., "credential": variable},
     "spans_wait": seconds}

**A chat turn** is a POST to ``agent.url``: a JSON object holding the simulated
user's newest message at ``message_field``, nothing where the agent opens, or,
where ``history`` is true, the whole conversation, each message ``{"role",
"content"}``. It carries the attempt's id in ``session_header``, each account
header from the account, each credential header with its variable's value, and
the turn's ``traceparent``. The agent's text is read at ``reply_field`` of the JSON object
it answers with, and it ends the conversation where ``done_field`` holds true.
Its calls and its instructions reach the run in the spans it exports.

**A voice agent** is declared with ``"kind": "voice"``, its ``url`` the
websocket a call is played on, as ``voice_endpoint`` declares one in
``agent.py`` (``authoring/voice.py``) and the player opens it
(``episodes/spoken.py``):

    {"agent": {"kind": "voice", "url": ..., "session_header": ...,
               "account_headers": {header: field of the account},
               "account_parameters": {parameter: field of the account},
               "headers": {header: variable holding its whole value},
               "turn_silence": seconds, "done_after_silence": seconds}, ...}

The hooks are the same, and called at the same moments: ``read_records``
after each of the agent's utterances, as a call's snapshots are taken.

**The hooks** are POSTs with their credential as ``Authorization: Bearer``:
``set_up`` is sent ``{"conversation_id", "scenario", "parameters"}`` and a
``traceparent`` header, and answers with the conversation's account;
``read_records`` is sent ``{"conversation_id", "account"}`` and answers with the
account's records, at the start, after each of the agent's responses and at the
end; and ``tear_down``, where there is one, is sent ``{"conversation_id", "account"}``
once the last records are read, and answers with any JSON object. Each answers
within :data:`HOOK_SECONDS`, and ``conversation_id`` is the id of the attempt at the
conversation, the one ``session_header`` carries.

Anything else the agent or a hook answers raises :class:`EndpointFailed`, whose
message says who, what came back and what was expected, each credential's value
redacted. An answer holding a credential's value fails too, since what comes
back is kept with the run and a credential never is.

**Addresses.** A run connects only where the caller's connection policy allows,
by default to a public address or to this machine, and verifies a host's certificate
with the policy's TLS (`package/connections.py`). Plain ``http`` and ``ws`` are
refused but for this machine, since a credential goes over them. The load makes
no connection: it refuses what the file itself shows, and, for a job that reaches
the agent or the hooks, an address written in it that the policy doesn't allow
(`package/loader.py`).

**Credentials** are environment variables, named in capitals, so a value written
in place of its name is refused as the package loads. Each is read as it is
sent. The file holds names alone, so a run keeps a copy of it, under a ``schema``
(``runs/artifacts.py``), and the package's fingerprint does not cover it: where
an agent is reached is not what the package tests, and two versions of the agent
at two addresses are compared under one package.
"""
from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from evenwhen.authoring.reply import (
    _FRAMING,
    _HANDSHAKE_PREFIX,
    _HEADER_NAME,
    Reply,
    chat_body,
    redacted,
    secret_headers_of,
    secret_values,
    traceparent,
)
from evenwhen.authoring.voice import VoiceEndpoint, silence_faults
from evenwhen.core.json_contracts import strict_json_loads
from evenwhen.core.report_format import listed
from evenwhen.package.connections import (
    DEFAULT_POLICY,
    ConnectionFailed,
    ConnectionPolicy,
    address_allowed,
    connection_to,
    literal,
    on_this_machine,
    post,
)

#: The file a package declares its registration in.
FILE = "registration.json"

#: How long the agent has for one turn, and a hook for one request, in seconds.
TURN_SECONDS = 60.0
HOOK_SECONDS = 30.0

#: How long a run waits to open a connection when it checks an address before it starts.
CONNECT_SECONDS = 5.0

#: How much of what came back a failure quotes.
_EXCERPT_CHARS = 300

#: The fields each part of the file may hold.
_FIELDS = ("agent", "set_up", "read_records", "tear_down", "spans_wait")
_AGENT_FIELDS = {
    "chat": ("kind", "url", "message_field", "reply_field", "done_field", "history",
             "session_header", "account_headers", "headers"),
    "voice": ("kind", "url", "session_header", "account_headers", "account_parameters",
              "headers", "turn_silence", "done_after_silence")}
_HOOK_FIELDS = ("url", "credential")

#: The schemes each kind of address is reached over, the one for another machine
#: first and then the one for this machine alone, and the path an example of it
#: shows.
_HTTP = ("https", "http", "/v1/chat")
_SCHEMES = {"chat": _HTTP, "voice": ("wss", "ws", "/v1/voice")}

#: The headers each kind of agent's request sets itself, beside ``traceparent``.
_SETS_ITSELF = {"chat": ("Content-Type",), "voice": ()}

#: What each hook is for, and what it answers with.
_HOOK_PURPOSE = {"set_up": "the test hook that sets up a conversation's starting state",
                 "read_records": "the test hook that reads the account's records back"}
_EXPECTED = {"set_up": "a JSON object, the conversation's account",
             "read_records": "a JSON object, the account's records",
             "tear_down": "any JSON object, once the account is removed"}

#: A URL a registration may name, before its host is read.
_URL = re.compile(r"(?:https?|wss?)://[^/?#@\s]+(/[^#\s]*)?")

#: An environment variable's name, as a credential is named: in capitals, which
#: a token written in its place is not.
_CREDENTIAL = re.compile(r"[A-Z_][A-Z0-9_]*")


class RegistrationRefused(ValueError):
    """A ``registration.json`` the load refuses, and every reason."""

    def __init__(self, reasons: Sequence[str]) -> None:
        self.reasons = tuple(reasons)
        super().__init__("; ".join(reasons))


class EndpointFailed(RuntimeError):
    """The agent or a hook did not answer as it should. The message says who,
    what came back and what was expected, each credential's value redacted."""


class AccountRefused(EndpointFailed):
    """The set-up hook answered with an account that doesn't hold what the
    agent's endpoint carries from it: ``account``, which was made all the same,
    so it is still torn down."""

    def __init__(self, message: str, account: Mapping[str, Any]) -> None:
        super().__init__(message)
        self.account = account


class Account(dict):
    """The account the set-up hook answered with: reading a field it does not
    hold, as a scenario's body does, says so in plain words."""

    def __missing__(self, field: Any) -> Any:
        raise KeyError(f"the account the set_up hook answered with has no {field!r}: it has "
                       f"{sorted(self)}")


def _url_fault(url: Any, allowed: Callable[[str], bool],
               schemes: tuple[str, str, str] = _HTTP) -> str | None:
    """What is wrong with a URL as a registration declares it, of one of
    ``schemes`` (:data:`_SCHEMES`), an address written in it one ``allowed`` allows, never
    quoting it, since a credential may be written in it; None where nothing is."""
    secure, plain, path = schemes
    written = (f"must be {secure}:// with a host, and no user information, fragment or spaces, "
               f"such as {secure}://staging.example.com{path}")
    if not isinstance(url, str) or not url.isascii() or not _URL.fullmatch(url):
        return written
    parts = urlsplit(url)
    try:
        host, _port = parts.hostname, parts.port
    except ValueError:
        return written
    if not host or parts.scheme not in (secure, plain):
        return written
    if parts.scheme == plain and not on_this_machine(host):
        return (f"is plain {plain} to another machine, which would send credentials and "
                f"conversations unencrypted. Use {secure}, or {plain} only for this machine, such "
                f"as {plain}://127.0.0.1:8341{path}")
    if literal(host) and not allowed(host):
        return (f"names {host}, which a run isn't allowed to reach: only a public address or this "
                "machine. Expose a system on a private network through an authenticated tunnel")
    return None


def _shown(url: str) -> str:
    """A URL as a failure says it: its scheme, host and path, never its query."""
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}{parts.path}"


def _unknown(given: Mapping[str, Any], fields: Sequence[str], where: str) -> list[str]:
    known = ", ".join(fields)
    return [f"{where} has {name!r}, and it may only have {known}" for name in given
            if name not in fields]


def _agent_faults(agent: Any, allowed: Callable[[str], bool]) -> list[str]:
    where = f"{FILE}: agent"
    if not isinstance(agent, Mapping):
        return [f"{where} must be a JSON object saying how the agent is reached"]
    kind = agent.get("kind")
    if kind not in _AGENT_FIELDS:
        return [f"{where}.kind must be \"chat\", for an agent reached over HTTP, or \"voice\", for "
                "one reached on a call over a websocket"]
    faults = _unknown(agent, _AGENT_FIELDS[kind], where)
    fault = _url_fault(agent.get("url"), allowed, _SCHEMES[kind])
    if fault:
        faults.append(f"{where}.url {fault}")
    faults += _chat_faults(agent, where) if kind == "chat" else _voice_faults(agent, where)
    return faults + _header_faults(agent, where, _SETS_ITSELF[kind])


def _chat_faults(agent: Mapping[str, Any], where: str) -> list[str]:
    """What is wrong with the fields a chat agent's part alone has."""
    faults = []
    for name, says in (("message_field", "the request's field that carries the message"),
                       ("reply_field", "the response's field that has the agent's text")):
        if _blank(agent.get(name)):
            faults.append(f"{where}.{name} must be {says}, a text")
    if "done_field" in agent and _blank(agent["done_field"]):
        faults.append(f"{where}.done_field must be the response's field that says the conversation "
                      "is over, a text")
    if not isinstance(agent.get("history", False), bool):
        faults.append(f"{where}.history must be true or false")
    return faults


def _voice_faults(agent: Mapping[str, Any], where: str) -> list[str]:
    """What is wrong with the fields a voice agent's part alone has: the start
    message's parameters, and the two silences, each where it is given."""
    faults = []
    parameters = agent.get("account_parameters", {})
    if not isinstance(parameters, Mapping) or any(
            _blank(one) for named in parameters.items() for one in named):
        faults.append(f"{where}.account_parameters must map each parameter of the start message "
                      "to the account's field it carries")
    faults += [f"{where}.{fault}" for _name, fault in silence_faults(
        agent.get("turn_silence", VoiceEndpoint.turn_silence),
        agent.get("done_after_silence", VoiceEndpoint.done_after_silence))]
    return faults


def _header_faults(agent: Mapping[str, Any], where: str, sets_itself: Sequence[str]) -> list[str]:
    """Each header the agent's part declares that cannot be sent: the session
    header and the account headers, then the credential headers, each named once
    and none a header HTTP or the request sets itself, ``traceparent`` and
    ``sets_itself``."""
    session = agent.get("session_header")
    account = agent.get("account_headers", {})
    credentials = agent.get("headers", {})
    if not isinstance(account, Mapping) or any(_blank(one) for one in account.values()):
        return [f"{where}.account_headers must map each header's name to the account's field it "
                "carries"]
    if not isinstance(credentials, Mapping):
        return [f"{where}.headers must map each header's name to the environment variable with its "
                "whole value"]
    faults = []
    named = [*(() if session is None else (session,)), *account]
    for header in named:
        lowered = str(header).lower()
        if not isinstance(header, str) or not _HEADER_NAME.fullmatch(header):
            faults.append(f"{where} has a header name that isn't an HTTP token")
        elif (lowered in _FRAMING or lowered.startswith(_HANDSHAKE_PREFIX)
              or lowered in {"traceparent", *(one.lower() for one in sets_itself)}):
            faults.append(f"{where} names {header!r}, a header HTTP or the request sets itself")
    if len({str(one).lower() for one in named}) < len(named):
        faults.append(f"{where} has one header twice: the session header and each account header "
                      "are sent once")
    faults += [f"{where}.headers must name the environment variable with each header's whole "
               "value, in capitals, such as DESK_AUTHORIZATION. The value itself never goes in "
               "this file" for variable in credentials.values()
               if not isinstance(variable, str) or not _CREDENTIAL.fullmatch(variable)][:1]
    if faults:
        return faults
    try:
        secret_headers_of(f"{where}.headers", credentials, session_id_header=session,
                          account_headers=account, sets_itself=sets_itself)
    except (TypeError, ValueError) as refused:
        return [str(refused)]
    return []


def _hook_faults(name: str, hook: Any, allowed: Callable[[str], bool]) -> list[str]:
    where = f"{FILE}: {name}"
    if not isinstance(hook, Mapping):
        return [f"{where} must be a JSON object with its url and its credential"]
    faults = _unknown(hook, _HOOK_FIELDS, where)
    fault = _url_fault(hook.get("url"), allowed)
    if fault:
        faults.append(f"{where}.url {fault}")
    credential = hook.get("credential")
    if not isinstance(credential, str) or not _CREDENTIAL.fullmatch(credential):
        faults.append(f"{where}.credential must name the environment variable with the hook's "
                      "token, in capitals, such as DESK_HOOKS_TOKEN. The token itself never goes "
                      "in this file")
    return faults


def _blank(value: Any) -> bool:
    return not isinstance(value, str) or not value.strip()


def faults_of(document: Any, allowed: Callable[[str], bool] = address_allowed) -> list[str]:
    """Why ``document``, what ``registration.json`` holds, is no registration:
    each thing wrong with it, by the field it is in, an address written in it that ``allowed``
    doesn't allow among them."""
    if not isinstance(document, Mapping):
        return [f"{FILE} must be a JSON object with agent, set_up and read_records"]
    faults = _unknown(document, _FIELDS, FILE)
    if "agent" in document:
        faults += _agent_faults(document["agent"], allowed)
    else:
        faults.append(f"{FILE} has no agent: how the agent is reached")
    for name, purpose in _HOOK_PURPOSE.items():
        if name not in document:
            faults.append(f"{FILE} has no {name}: {purpose}")
    for name in _EXPECTED:
        if name in document:
            faults += _hook_faults(name, document[name], allowed)
    wait = document.get("spans_wait", 10)
    if isinstance(wait, bool) or not isinstance(wait, int) or not 1 <= wait <= 60:
        faults.append(f"{FILE}: spans_wait must be whole seconds, from 1 to 60")
    return faults


def read(directory: Path, origin: str | None = None,
         connections: ConnectionPolicy = DEFAULT_POLICY) -> Registration | None:
    """The registration ``directory`` declares, reached under ``connections``; None where it
    holds no :data:`FILE`. One the load refuses raises :class:`RegistrationRefused`.
    Where ``origin`` is given, the agent and every hook are reached at that
    origin instead (:func:`at_origin`)."""
    path = directory / FILE
    if not path.is_file():
        if origin is not None:
            raise RegistrationRefused([f"--origin replaces the origin of the addresses in {FILE}, "
                                       f"and the package has no {FILE}"])
        return None
    try:
        document = strict_json_loads(path.read_text(encoding="utf-8"))
    except ValueError as error:
        raise RegistrationRefused([f"{FILE} isn't JSON: {error}"]) from error
    faults = faults_of(document, connections.allowed)
    if faults:
        raise RegistrationRefused(faults)
    if origin is None:
        return Registration(document, connections=connections)
    moved = at_origin(document, origin)
    faults = faults_of(moved, connections.allowed)
    if faults:
        raise RegistrationRefused([f"with --origin {origin}: {one}" for one in faults])
    return Registration(moved, origin, connections)


def named_addresses(directory: Path, origin: str | None) -> list[str]:
    """Each address written as one, not a name, among the hosts of the agent's and the hooks'
    URLs in ``directory``'s :data:`FILE` and of ``origin``: those a load decides whether a run
    may reach. A file that can't be read names none."""
    urls: list[Any] = [origin] if origin is not None else []
    try:
        document = strict_json_loads((directory / FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        document = None
    if isinstance(document, Mapping):
        urls += [document[name].get("url") for name in ("agent", *_EXPECTED)
                 if isinstance(document.get(name), Mapping)]
    hosts = []
    for url in urls:
        try:
            host = urlsplit(url).hostname if isinstance(url, str) else None
        except ValueError:
            host = None
        if host and literal(host):
            hosts.append(host)
    return list(dict.fromkeys(hosts))


def at_origin(document: Mapping[str, Any], origin: str) -> dict[str, Any]:
    """``document``, a registration, with the scheme, host and port of the agent's address and
    of each hook's replaced by ``origin``'s, each path and query kept. ``origin`` is
    ``http://``, ``https://``, ``ws://`` or ``wss://``, a host and a port, with no path: its
    scheme says whether the connection is encrypted, and each address keeps its own kind, so a
    voice agent's ``ws`` address takes ``wss`` where the origin is ``https``. An origin not of
    that form raises :class:`RegistrationRefused`."""
    parts = urlsplit(origin)
    try:
        host = parts.hostname
        parts.port  # noqa: B018 — reading it checks it
    except ValueError:
        host = None
    if (parts.scheme not in ("http", "https", "ws", "wss") or not host or parts.username
            or parts.password or parts.path not in ("", "/") or parts.query or parts.fragment):
        raise RegistrationRefused([
            f"--origin must be a scheme, a host and a port with no path, such as "
            f"http://127.0.0.1:8402, and {origin!r} isn't"])
    secure = parts.scheme in ("https", "wss")

    def moved(url: str) -> str:
        old = urlsplit(url)
        kind = "ws" if old.scheme in ("ws", "wss") else "http"
        return urlunsplit((kind + ("s" if secure else ""), parts.netloc, old.path, old.query,
                           old.fragment))

    held = {key: dict(value) if isinstance(value, Mapping) else value
            for key, value in document.items()}
    for name in ("agent", *_EXPECTED):
        if name in held:
            held[name]["url"] = moved(held[name]["url"])
    return held


@dataclass(frozen=True)
class Registration:
    """A registration, as :func:`read` checked it: ``document`` is the file's
    JSON object, its addresses at ``origin`` where one replaced theirs, reached under
    ``connections``. Each call reaches the agent or a hook once."""

    document: Mapping[str, Any]
    origin: str | None = None
    connections: ConnectionPolicy = field(default=DEFAULT_POLICY, compare=False)

    @property
    def tears_down(self) -> bool:
        """Whether a tear-down hook is declared."""
        return "tear_down" in self.document

    @property
    def voice(self) -> VoiceEndpoint | None:
        """The agent's voice endpoint, where the file declares a voice agent;
        None where it declares a chat agent, reached by :meth:`reply`."""
        agent = self.document["agent"]
        if agent["kind"] != "voice":
            return None
        silences = {name: float(agent[name]) for name in ("turn_silence", "done_after_silence")
                    if name in agent}
        return VoiceEndpoint(url_env_var=None, url=agent["url"],
                             session_id_header=agent.get("session_header"),
                             account_headers=dict(agent.get("account_headers") or {}),
                             account_parameters=dict(agent.get("account_parameters") or {}),
                             secret_headers=dict(agent.get("headers") or {}), **silences)

    @property
    def spans_wait(self) -> int | None:
        """How long the agent's spans are waited for, in seconds, where the
        file says."""
        return self.document.get("spans_wait")

    def closed_addresses(self) -> list[str]:
        """What a run cannot open a connection to, each said with who it is:
        the agent and each hook, by their addresses (:meth:`_opens`). Nothing is
        sent on a connection."""
        who = {"the agent": self.document["agent"]["url"],
               **{f"the {name} hook": self.document[name]["url"]
                  for name in _EXPECTED if name in self.document}}
        faults = {name: self._opens(url) for name, url in who.items()}
        return [f"{name} at {_shown(who[name])} {fault}" for name, fault in faults.items() if fault]

    def said(self) -> str:
        """What the load says of how the package reaches its agent."""
        hooks = [name for name in _EXPECTED if name in self.document]
        if self.origin is not None:
            return (f"--origin {self.origin}: the agent is reached at "
                    f"{_shown(self.document['agent']['url'])}, and your systems through the hooks "
                    f"{', '.join(hooks)} at the same origin, in place of the addresses in {FILE}")
        return (f"{FILE} reaches the agent at {_shown(self.document['agent']['url'])}, and your "
                f"systems through the hooks {', '.join(hooks)}")

    def reply(self, messages: Sequence[Mapping[str, str]], session_id: str, account: Any,
              traceparent: str) -> Reply:
        """The chat agent's response to the conversation so far, as ``reply``
        is called (``authoring/reply.py``)."""
        agent = self.document["agent"]
        who = f"the agent at {_shown(agent['url'])}"
        field = agent["reply_field"]
        expected = f"a JSON object with the agent's text at {field!r}"
        credentials = _credentials(who, f"{FILE}'s agent.headers", agent.get("headers") or {})
        headers = {"traceparent": traceparent, **credentials}
        if agent.get("session_header"):
            headers[agent["session_header"]] = session_id
        for header, name in (agent.get("account_headers") or {}).items():
            headers[header] = str(account[name])
        body = chat_body(messages, agent["message_field"], bool(agent.get("history")))
        answer = self._answered(who, agent["url"], body, headers, TURN_SECONDS,
                                credentials.values(), expected)
        text = answer.get(field)
        if not isinstance(text, str):
            raise EndpointFailed(f"{who} answered with a JSON object that has no text at "
                                 f"{field!r}; expected {expected}")
        done_field = agent.get("done_field")
        done = answer.get(done_field, False) if done_field else False
        if not isinstance(done, bool):
            raise EndpointFailed(f"{who} answered with something other than true or false at "
                                 f"{done_field!r}; expected whether the conversation is over")
        return Reply(text=text, done=done)

    def set_up(self, episode: str, scenario: str, parameters: Mapping[str, Any]) -> Account:
        """A fresh account, made from the scenario's parameters, and checked
        to hold what the agent's endpoint carries from it: one that doesn't
        raises :class:`AccountRefused`, which holds it."""
        account = self._hook("set_up", {"conversation_id": episode, "scenario": scenario,
                                        "parameters": dict(parameters)},
                             {"traceparent": traceparent()})
        agent = self.document["agent"]
        hook = f"the set_up hook at {_shown(self.document['set_up']['url'])}"
        for header, name in (agent.get("account_headers") or {}).items():
            value = account.get(name)
            if not _header_value(value):
                raise AccountRefused(
                    f"{hook} answered with an account that has "
                    f"{'no' if value is None else 'something other than'} text or a number at "
                    f"{name!r}, which agent.account_headers sends in the {header} header. The "
                    f"account has {sorted(account)}; expected a JSON object with it, as printable "
                    "text or a whole number", account)
        for parameter, name in (agent.get("account_parameters") or {}).items():
            if name not in account:
                raise AccountRefused(
                    f"{hook} answered with an account that has no {name!r}, which "
                    f"agent.account_parameters sends as the start message's {parameter}. The "
                    f"account has {sorted(account)}; expected a JSON object with it", account)
        return Account(account)

    def read_records(self, episode: str, account: Any) -> dict[str, Any]:
        """The account's records as they stand."""
        return self._hook("read_records", {"conversation_id": episode, "account": dict(account)},
                          {})

    def tear_down(self, episode: str, account: Any) -> None:
        """Have the operator's systems remove the account."""
        self._hook("tear_down", {"conversation_id": episode, "account": dict(account)}, {})

    def _hook(self, name: str, body: Mapping[str, Any],
              headers: Mapping[str, str]) -> dict[str, Any]:
        hook = self.document[name]
        who = f"the {name} hook at {_shown(hook['url'])}"
        token = _credentials(who, f"{FILE}'s {name}.credential",
                             {"Authorization": hook["credential"]})["Authorization"]
        return self._answered(who, hook["url"], body,
                              {**headers, "Authorization": f"Bearer {token}"}, HOOK_SECONDS,
                              (token,), _EXPECTED[name], fixed_body=True)

    def _answered(self, who: str, url: str, body: Mapping[str, Any],
                  headers: Mapping[str, str], seconds: float, hidden: Iterable[str],
                  expected: str, fixed_body: bool = False) -> dict[str, Any]:
        """The JSON object ``url`` answers one POST of ``body`` with, over a connection opened
        under :attr:`connections` (:func:`_answered`)."""
        try:
            status, raw = post(url, json.dumps(body).encode("utf-8"), headers, seconds,
                               self.connections)
        except ConnectionFailed as failed:
            raise EndpointFailed(f"{who} {failed}; expected {expected}") from None
        return _answered(who, status, raw, body, hidden, expected, fixed_body)

    def _opens(self, url: str) -> str:
        """Why a connection to ``url``'s host and port can't be opened under
        :attr:`connections`, ``""`` where one can. It is closed at once."""
        opened = connection_to(url, CONNECT_SECONDS, self.connections)
        if isinstance(opened, str):
            return opened
        opened.close()
        return ""


def _header_value(value: Any) -> bool:
    """Whether an account's value can go in a header: printable text, or a whole
    number."""
    if isinstance(value, str):
        return value.isascii() and value.isprintable()
    return isinstance(value, int) and not isinstance(value, bool)


def _credentials(who: str, named_by: str, variables: Mapping[str, str]) -> dict[str, str]:
    """Each header of ``variables`` with its variable's value; unset, it says
    which header, never the variable, which may be a credential written in its
    place."""
    try:
        return secret_values(variables, named_by=named_by)
    except RuntimeError as unset:
        raise EndpointFailed(f"{who} was not called: {unset}") from None


def _answered(who: str, status: int, raw: bytes, body: Mapping[str, Any],
              hidden: Iterable[str], expected: str, fixed_body: bool) -> dict[str, Any]:
    """The JSON object an endpoint answered ``body`` with, ``status`` and ``raw``; anything
    else raises :class:`EndpointFailed`, ``hidden`` the values it must not quote or keep. Where
    the body's fields are fixed, ``fixed_body``, as a hook's are, a refusal of the request as
    malformed says which fields it was sent and that the endpoint is to read them."""
    hidden = tuple(hidden)
    text = raw.decode("utf-8", "replace")
    shown = redacted(text, hidden)
    excerpt = shown[:_EXCERPT_CHARS]
    if 300 <= status < 400:
        came = (f"answered HTTP {status}, a redirect, and a registered address doesn't follow "
                "redirects")
    elif not 200 <= status < 300:
        came = f"answered HTTP {status}: {excerpt}"
        if fixed_body and status in (400, 422):
            raise EndpointFailed(f"{who} {came}; expected {expected}. It was sent "
                                 f"{listed(sorted(body))}, the fields every run sends it, which "
                                 f"{FILE} can't rename: have the hook read those fields")
    elif shown != text:
        came = ("answered with text containing the value of a credential it was sent, which a "
                "run never keeps (a short test token can match by chance: use a longer one)")
    else:
        try:
            answer = strict_json_loads(text)
        except ValueError:
            came = f"answered with something that isn't JSON: {excerpt!r}"
        else:
            if isinstance(answer, dict):
                return answer
            came = f"answered with a JSON {type(answer).__name__}: {excerpt}"
    raise EndpointFailed(f"{who} {came}; expected {expected}")
