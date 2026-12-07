"""The agent's audio line on a call, as whoever conducts the call reaches the agent: connect,
send audio, take what the agent sends, close.

Audio both ways is in the agent's own format, as its ``ready`` names it, in frames of
:data:`~evenwhen.package.spoken.FRAME_SECONDS`; what the agent sends is a frame of its audio, a
text frame of its protocol (``clear``, ``call``, ``instructions``, ``done``), or the close of the
line. Each message the agent sends, and each frame sent to it, carries the moment the side that
reaches the agent took it or sent it, on that side's clock, so whoever conducts the call
measures its timing on that clock, whatever lies between the two sides.

The default line is a websocket to the address the voice endpoint gives
(:class:`~evenwhen.episodes.voice_channel.ChannelLine`); a caller of the engine may supply
another, such as one that carries the audio through the developer's machine to an agent that runs
only there (:class:`~evenwhen.episodes.carried_line.CarriedLine`).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

from evenwhen.core.contracts import ATTRIBUTED_TO_THE_AGENT


@dataclass(frozen=True)
class Connected:
    """A line connected and the agent ready: its clock less the conducting side's as ``ready``
    arrived, the format of its audio (:class:`~evenwhen.episodes.agent_audio.AgentAudio`), and
    when the conducting side began to connect, as Unix time."""

    offset: float
    audio: Any
    opened: float


@dataclass(frozen=True)
class Received:
    """A message the agent sent: a frame of its audio as bytes or a text frame as text, and when
    the side that reaches the agent took it from the agent, as Unix time on that side's clock."""

    message: bytes | str
    at: float


@dataclass(frozen=True)
class Sent:
    """A frame given to :meth:`AgentLine.send` was sent to the agent, at this Unix time on the
    clock of the side that reaches it: one for each frame sent, in the order they were given."""

    at: float


@dataclass(frozen=True)
class Closed:
    """The line closed: with a normal close by the agent, which ends a call as ``done`` does, or
    otherwise, saying why where the line knows, and whose failure it is: the agent's, or the
    side conducting the call's where its own end of the line failed."""

    normal: bool
    reason: str | None = None
    charged_to: str = ATTRIBUTED_TO_THE_AGENT


class AgentLine(Protocol):
    """The line to the agent of one call."""

    def connect(self) -> Connected | str | Closed:
        """Connect and read the agent's ``ready``; why it could not, said with any secret
        header's value redacted, where the agent could not be reached; or :class:`Closed`,
        not normal, where the side conducting the call could not place it."""
        ...

    def send(self, frame: bytes) -> bool:
        """Send the agent one frame of audio in its format: whether it was sent, False once the
        agent has closed the line."""
        ...

    def take(self, timeout: float) -> Received | Sent | Closed | None:
        """What came next on the line, waiting up to ``timeout`` seconds: a message the agent
        sent (:class:`Received`), a frame sent to it (:class:`Sent`), :class:`Closed` once it has
        closed the line, None where nothing came."""
        ...

    def close(self) -> None:
        """Close the line."""
        ...
