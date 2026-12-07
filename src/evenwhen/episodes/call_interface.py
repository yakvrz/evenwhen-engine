"""A spoken conversation's call, as the play loop asks for it, and its record, as the developer's
side reads it back.

A spoken conversation cannot wait on a relay of each turn, so the simulated caller conducts the
whole call itself (:class:`SimulatedCaller`): its live session speaks with the agent over the
agent's line (`episodes/agent_line.py`), it records both sides, transcribes the recording with
word timings and reads its timing. The play loop sets the call's starting state up before it,
asks for the call once (:meth:`SimulatedCaller.call`), takes a snapshot of the records after each
of the agent's turns as the call says one ended, places the agent's spans on the turns once it
has ended, and reads the records after it.

What crosses is plain data, every value one JSON holds as it stands (`episodes/call_json.py`):
what the call is asked (:class:`CallAsked`), and what comes back of it: each of the agent's turns
as it ends (:class:`TurnEnded`), then how the call ended and what the conversation's row keeps of
it (:class:`CallEnded`), or that it was not conducted and whose failure that was
(:class:`NotConducted`), or that it was played but could not be heard (:class:`Unheard`), or that
the run stopped it (:class:`CallStopped`). The recording, the
live session's log, the transcriber's output and every prompt stay with the implementation, kept
in its own record of the run. The developer's side reads that record only through its own
interface (`package/call_record.py`): the recording, fetched to be played, and what is read from
it.

The simulated caller in the engine's process is
:class:`~evenwhen.episodes.call_in_process.InProcessCaller`.
"""
from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from evenwhen.episodes.agent_line import AgentLine


@dataclass(frozen=True)
class AgentReached:
    """Where the agent of a call is reached: its voice endpoint's address, the headers the line is
    opened with, the start message sent first, None for none, and the values among the headers
    that are secret, which nothing the call says repeats."""

    url: str
    headers: Mapping[str, str]
    start: str | None
    hidden: tuple[str, ...]


#: The schemes of an address reached through the telephone network: a phone number, ``tel:`` and
#: an E.164 number, and a SIP address, ``sip:`` or ``sips:``.
TELEPHONE_SCHEMES = ("tel", "sip", "sips")


def by_telephone(url: str) -> bool:
    """Whether the agent's address ``url`` is a phone number or a SIP address, which Evenwhen's
    service calls through the telephone network, rather than a WebSocket address."""
    scheme, colon, _ = url.partition(":")
    return bool(colon) and scheme.lower() in TELEPHONE_SCHEMES


def address_only(reached: AgentReached) -> AgentReached:
    """``reached`` with no headers, no start message and no secret values: where the agent is
    reached, as a call is asked over a line its caller supplies and opens itself."""
    return AgentReached(reached.url, {}, None, ())


@dataclass(frozen=True)
class CallLimits:
    """The limits a call is held to: the most seconds it may last, the silence in seconds that
    ends an utterance, and the silence with neither side speaking that ends the call."""

    seconds: float
    turn_silence: float
    done_after_silence: float


@dataclass(frozen=True)
class CallAsked:
    """What a call is asked: the conversation's identifier, which the play loop never hands out
    twice in a run; the brief as written
    (:func:`~evenwhen.episodes.simulated_user.as_written`); the manner the conversation drew,
    None for none; ``AGENT_NAME`` and ``SIMULATED_USER_NAME``; whether the agent speaks first;
    where the agent is reached; the limits; the share of the agent's responses the caller cuts
    into and the share of its own utterances it pauses in, None for none; and the conversation's
    seed, which chooses them."""

    conversation: str
    brief: Mapping[str, Any]
    manner: str | None
    names: Sequence[str]
    agent_opens: bool
    reached: AgentReached
    limits: CallLimits
    interrupts: float | None
    pauses: float | None
    seed: int


@dataclass(frozen=True)
class TurnEnded:
    """One of the agent's turns has ended, the ``number``-th turn of the call counted over both
    sides. The call goes on once the play loop has answered it
    (:meth:`SimulatedCaller.turn_read`)."""

    number: int


@dataclass(frozen=True)
class FailedSide:
    """The side whose failure ended a call or kept it from being conducted, why, and whom it is
    charged to."""

    sender: str
    reason: str
    charged_to: str


@dataclass(frozen=True)
class CallEnded:
    """How a call ended and what the conversation's row keeps of it: the stop's reason and the
    sender whose turn ended it, None for neither; its ``speech``, as the row holds it, its words
    with their timings among it; the calls and the instructions the agent reported on its line,
    each with ``at``; the agent's clock less the call's and the call's start as Unix time, which
    place the agent's spans on it; and the failure of the agent's line that ended it, None for
    none."""

    stop_reason: str
    stopped_by: str | None
    speech: Mapping[str, Any]
    calls: Sequence[Mapping[str, Any]]
    instructions: Sequence[Mapping[str, Any]]
    offset: float
    began: float
    failed: FailedSide | None = None
    spans: Sequence[Mapping[str, Any]] = ()


@dataclass(frozen=True)
class NotConducted:
    """The call was not conducted, or ended keeping nothing: whose failure it was, and whether
    the conversation may be played again for it."""

    failed: FailedSide
    again: bool = True


@dataclass(frozen=True)
class Unheard:
    """The call was played and recorded, and the transcriber still gave nothing to use: Evenwhen's
    failure, ``reason``. Nothing of it is kept, and it is not played again, since that would pay
    for the call again to reach the same transcriber."""

    reason: str


@dataclass(frozen=True)
class CallStopped:
    """The run stopped the call (:meth:`SimulatedCaller.hang_up`): nothing of it is kept."""


class SimulatedCaller(Protocol):
    """The simulated caller of a run's spoken conversations."""

    def describe(self) -> dict[str, Any]:
        """What a run records of how its calls are conducted: ``counterpart`` and
        ``transcriber``."""
        ...

    def begin(self, run: str, *, resume: bool) -> None:
        """Begin a pass over the run in the folder ``run``, ``resume`` where the pass adds to
        what an earlier pass of it recorded."""
        ...

    def end(self) -> None:
        """End the pass."""
        ...

    def call(self, asked: CallAsked, line: AgentLine | None = None
             ) -> Iterator[TurnEnded | CallEnded | NotConducted | Unheard | CallStopped]:
        """Conduct the call ``asked``, over ``line``, or over a line the caller connects to the
        agent itself where it is None: each :class:`TurnEnded` as it comes, then how it ended.
        A supplied line is opened by whoever supplies it, with the headers and the start message
        it needs, so ``asked.reached`` may then hold the address alone
        (:func:`address_only`)."""
        ...

    def turn_read(self, conversation: str, failed: str | None) -> None:
        """Answer the last :class:`TurnEnded` of the call ``conversation``: the snapshot after it
        was taken, or why it failed, which ends the call there."""
        ...

    def hang_up(self, conversation: str) -> None:
        """End the call ``conversation`` because the run stopped."""
        ...

    def keep(self, conversations: Sequence[str]) -> None:
        """Keep the recordings of the calls ``conversations`` in the run's record, as the pass
        that played them publishes their rows; no other call of the pass is kept."""
        ...
