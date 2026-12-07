"""The simulated user of a chat conversation, as the play loop asks it for each message.

The play loop hands it plain data and takes plain data back, every value one JSON holds as it
stands: what it is asked (:class:`Asked`), and the message it sends (:class:`Message`), or
:class:`NoMessage` where it could give no usable one. A model provider that refuses its calls
raises :class:`~evenwhen.core.provider_errors.ProviderRefusedError`, which stops the run; an
implementation that reaches Evenwhen's service raises
:class:`~evenwhen.episodes.stops.ServiceFailed` where the service could not be reached or broke
off, which stops the pass to be resumed.

How the simulated user is played, its prompts, the model it calls and the log of those calls,
belongs to the implementation, which may run in another process. A pass over a run's
conversations begins it before its first conversation and ends it once the pass ends. It keeps
whatever it holds across a conversation's messages by the conversation's identifier, and lets it
go when the play loop ends the conversation. The play loop never hands out a conversation's
identifier twice, in a run or in a pass that resumes it.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Protocol

from evenwhen.authoring.scenario import Brief


def as_written(brief: Brief) -> dict[str, Any]:
    """The brief a scenario's body handed, as its author wrote it: its ``text``, and the things
    it gives, each under its label, in ``given``, every object's keys in sorted order, the order
    a JSON writer that sorts keys leaves them in, so the brief shows the same wherever it is
    read back from."""
    return {"text": brief.text, "given": json.loads(json.dumps(brief.given, sort_keys=True))}


@dataclass(frozen=True)
class Asked:
    """What the simulated user is asked for its next message: the identifier of the
    conversation and the turn's number in it, counted from one over both sides' turns; the brief
    it plays from, as :func:`as_written` gives it; the manner its conversation drew, None where
    the package declares none; the words the package's texts use for the agent and for the
    simulated user, ``AGENT_NAME`` and ``SIMULATED_USER_NAME``; the conversation so far, each
    message as ``{"sender", "text"}``; and whether it may stop instead of sending a message,
    False until it has sent one."""

    conversation: str
    turn: int
    brief: dict[str, Any]
    manner: str | None
    names: list[str]
    messages: list[dict[str, str]]
    may_stop: bool


@dataclass(frozen=True)
class Message:
    """What the simulated user sent: its message, None where it stopped, and whether it is
    done."""

    text: str | None
    done: bool


class NoMessage(Exception):
    """The simulated user gave no usable message, and why."""


class SimulatedUser(Protocol):
    """The simulated user of chat conversations."""

    def describe(self) -> dict[str, Any]:
        """What a run records of how the simulated user is played."""
        ...

    def begin(self, run: str, *, resume: bool) -> None:
        """Begin a pass over the run in the folder ``run``, ``resume`` where the pass adds to
        what an earlier pass of it recorded."""
        ...

    def end(self) -> None:
        """End the pass: nothing it does after this is recorded in the run."""
        ...

    def next_message(self, asked: Asked) -> Message:
        """The simulated user's next message."""
        ...

    def end_conversation(self, conversation: str) -> None:
        """Let go of what is held for the conversation ``conversation``: it is asked for no more
        messages."""
        ...
