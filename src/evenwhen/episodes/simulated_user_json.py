"""The values that cross the simulated user's interface (``episodes/simulated_user.py``) as JSON
text, for a simulated user that runs in another process: what it is asked, and what it gives
back, a message, no message, or the model provider's refusal.

What it is asked is :class:`~evenwhen.episodes.simulated_user.Asked`, its fields as they stand.
What it gives back is one of::

    {"message": {"text": <text or null>, "done": <bool>}}
    {"no_message": <why>}
    {"refused": {"statement", "advice", "cli_statement", "balance_ran_out"}}

Each object keeps its keys in the order it was given them, so a brief reads back as it was sent.
"""
from __future__ import annotations

import dataclasses
import json
from typing import Any

from evenwhen.core.json_contracts import parse_json_object, require_exact_fields
from evenwhen.core.provider_errors import (
    InsufficientBalanceError,
    ProviderRefusedError,
    RunLimitReached,
)
from evenwhen.episodes.simulated_user import Asked, Message, NoMessage

_ASKED = {field.name for field in dataclasses.fields(Asked)}
_REFUSED = {"statement", "advice", "cli_statement", "balance_ran_out"}


def as_json(value: Asked | Message | NoMessage | ProviderRefusedError) -> str:
    """``value`` as JSON text."""
    held: dict[str, Any]
    if isinstance(value, Asked):
        held = dataclasses.asdict(value)
    elif isinstance(value, Message):
        held = {"message": {"text": value.text, "done": value.done}}
    elif isinstance(value, NoMessage):
        held = {"no_message": str(value)}
    else:
        held = {"refused": {"statement": value.statement, "advice": value.advice,
                            "cli_statement": value.cli_statement,
                            "balance_ran_out": isinstance(value, InsufficientBalanceError)}}
    return json.dumps(held, ensure_ascii=False, allow_nan=False)


def asked_from_json(text: str) -> Asked:
    """What the simulated user is asked, from its JSON text."""
    held = parse_json_object(text, "the simulated user's request")
    require_exact_fields(held, _ASKED, "the simulated user's request")
    return Asked(**held)


def message_from_json(text: str) -> Message:
    """The simulated user's message, from the JSON text of what it gave back; raises
    :class:`~evenwhen.episodes.simulated_user.NoMessage` where it gave none, and the provider's
    refusal where the provider refused its call."""
    held = parse_json_object(text, "the simulated user's answer")
    if len(held) != 1:
        raise ValueError("the simulated user's answer must hold exactly one of message, "
                         f"no_message and refused, not {sorted(held)}")
    if "message" in held:
        said = held["message"]
        require_exact_fields(said, {"text", "done"}, "the simulated user's message")
        return Message(text=said["text"], done=said["done"])
    if "no_message" in held:
        raise NoMessage(held["no_message"])
    refused = held.get("refused")
    if not isinstance(refused, dict):
        raise ValueError("the simulated user's answer must hold exactly one of message, "
                         f"no_message and refused, not {sorted(held)}")
    require_exact_fields(refused, _REFUSED, "the provider's refusal")
    # A balance refusal that reaches the client is the service's own: it turns a provider's
    # refusal into a failure of its own.
    kind = RunLimitReached if refused["balance_ran_out"] else ProviderRefusedError
    raise kind(refused["statement"], refused["advice"], cli_statement=refused["cli_statement"])
