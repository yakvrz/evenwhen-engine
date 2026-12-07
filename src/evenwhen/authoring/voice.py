"""How a package reaches its agent as a voice: ``speaks``, which ``agent.py``
binds to :func:`voice_endpoint`, beside ``reply`` or in its place, or the
voice agent a ``registration.json`` declares (`package/registration.py`).

A voice endpoint is a live audio channel to the agent: a websocket at the
address the environment variable it names holds, or the address a
registration gives, opened once for each conversation, carrying the simulated
user's speech to the agent and the agent's speech back, as the agent prompt
of the docs sets out. The declaration holds what the player reads to open it
and to take its turns; the channel itself is the player's.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from evenwhen.authoring.reply import secret_headers_of


@dataclass(frozen=True)
class VoiceEndpoint:
    """A voice endpoint: the environment variable holding its address, as
    ``voice_endpoint`` declares it, or the address itself, ``url``, as a
    registration gives it, which a run connects to only as a registration
    connects; the header the session id goes in, None where a registration
    names none; the headers and the start message's parameters that carry
    the account's values, each by the key it names; the secret headers, each
    by the environment variable holding its value; the silence after which
    an utterance is over; the silence, with neither the agent nor the
    simulated user speaking, after which the conversation is; and whether the
    agent speaks first on a call, None where ``AGENT_OPENS`` says it for every
    channel."""

    url_env_var: str | None
    session_id_header: str | None
    account_headers: Mapping[str, str] = field(default_factory=dict)
    account_parameters: Mapping[str, str] = field(default_factory=dict)
    secret_headers: Mapping[str, str] = field(default_factory=dict)
    turn_silence: float = 0.7
    done_after_silence: float = 10.0
    url: str | None = None
    agent_opens: bool | None = None


def silence_faults(turn_silence: Any, done_after_silence: Any) -> list[tuple[str, str]]:
    """What is wrong with an endpoint's two silences, each by the name of the
    one it is about: each must be a number of seconds above 0, and the one
    that ends the conversation longer than the one that ends an utterance."""
    faults = [(name, f"{name} must be a number of seconds above 0")
              for name, value in (("turn_silence", turn_silence),
                                  ("done_after_silence", done_after_silence))
              if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0]
    if not faults and done_after_silence <= turn_silence:
        faults.append(("done_after_silence",
                       f"done_after_silence must be longer than turn_silence, {turn_silence!r}: "
                       "the silence that ends the conversation has to outlast the one that ends "
                       "an utterance"))
    return faults


def voice_endpoint(*, url_env_var: str, session_id_header: str,
                   account_headers: Mapping[str, str] | None = None,
                   account_parameters: Mapping[str, str] | None = None,
                   secret_headers: Mapping[str, str] | None = None,
                   turn_silence: float = 0.7,
                   done_after_silence: float = 10.0,
                   agent_opens: bool | None = None) -> VoiceEndpoint:
    """Declare the agent's voice endpoint: ``speaks = voice_endpoint(...)`` in
    ``agent.py``.

    The channel's address is read from the environment variable
    ``url_env_var`` when each conversation begins. The session id goes in the
    header ``session_id_header``, and a ``traceparent`` for the whole
    conversation in its own header. Each header in ``account_headers`` carries
    the account's value under the key it gives. Each header in
    ``secret_headers`` carries the value of the environment variable it gives,
    read when each conversation begins. That's a credential: it's only sent to
    the address in ``url_env_var``, or a proxy the environment or system
    settings give for it, and a channel with secret headers doesn't follow
    redirects. If ``account_parameters`` has any entries, Evenwhen's first
    frame on the channel, sent as it opens and before the agent's ``ready`` is
    read, is the start message, the text ``{"type": "start", "parameters":
    {...}}``, with each parameter carrying the account's value under the key
    it gives, as JSON.

    ``turn_silence`` is the silence, in seconds, after which an utterance is
    over: speech separated by less is one utterance. ``done_after_silence`` is
    the silence, in seconds, with neither the agent nor the simulated user
    speaking, after which the conversation ends, if the simulated user hasn't
    hung up after its goodbye first.

    ``agent_opens`` says whether the agent speaks first on a call: True for an
    agent that greets its caller, False for one the caller speaks to first.
    Left out, ``AGENT_OPENS`` says it for every channel, so a package that
    reaches its agent on chat and on a call can have the customer write first
    and the agent speak first.

    An error that quotes what the
    channel sent has each secret header's value redacted. What the agent says
    and reports on the channel is kept as sent."""
    for name, value in (("url_env_var", url_env_var),
                        ("session_id_header", session_id_header)):
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"voice_endpoint({name}={value!r}): {name} must be a non-empty text")
    headers = dict(account_headers or {})
    if not all(isinstance(header, str) and isinstance(key, str)
               for header, key in headers.items()):
        raise TypeError(f"voice_endpoint(account_headers={account_headers!r}): each header's name "
                        "must be a text, and it carries the account's value under the key it "
                        "gives, also a text")
    if account_parameters is not None and not isinstance(account_parameters, Mapping):
        raise TypeError(f"voice_endpoint(account_parameters={account_parameters!r}): "
                        "account_parameters must be a mapping from each parameter's name to the "
                        "account key whose value it carries")
    parameters = dict(account_parameters or {})
    if not all(isinstance(text, str) and text.strip()
               for named in parameters.items() for text in named):
        raise ValueError(f"voice_endpoint(account_parameters={account_parameters!r}): each "
                         "parameter's name and account key must be non-empty texts")
    secrets = secret_headers_of("voice_endpoint(secret_headers=...)", secret_headers,
                                session_id_header=session_id_header, account_headers=headers)
    if agent_opens is not None and not isinstance(agent_opens, bool):
        raise TypeError(f"voice_endpoint(agent_opens={agent_opens!r}): agent_opens must be True "
                        "if the agent speaks first on a call, False if the caller does, or left "
                        "out for AGENT_OPENS to say it")
    for name, fault in silence_faults(turn_silence, done_after_silence):
        value = turn_silence if name == "turn_silence" else done_after_silence
        raise ValueError(f"voice_endpoint({name}={value!r}): {fault}")
    return VoiceEndpoint(url_env_var=url_env_var, session_id_header=session_id_header,
                         account_headers=headers, account_parameters=parameters,
                         secret_headers=secrets,
                         turn_silence=float(turn_silence),
                         done_after_silence=float(done_after_silence),
                         agent_opens=agent_opens)
