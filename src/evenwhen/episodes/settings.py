"""What a pass over a run's conversations is played under: who plays them, the
limits it plays within, and how it listens for the agent's spans."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from evenwhen.core.price_limit import PriceLimit
from evenwhen.episodes.call_interface import SimulatedCaller
from evenwhen.episodes.deadline import Deadline
from evenwhen.episodes.receiver import SpanReceiver
from evenwhen.episodes.simulated_user import SimulatedUser
from evenwhen.episodes.sources import AgentSource

#: How many times the simulated user's model is asked for one message before it gives none,
#: where a run names no other number.
DEFAULT_COUNTERPART_ATTEMPTS = 3


def default_counterpart_attempts() -> int:
    """:data:`DEFAULT_COUNTERPART_ATTEMPTS`, for a run given no other number."""
    return DEFAULT_COUNTERPART_ATTEMPTS


#: How long a spoken episode's call may last, in seconds, where the run
#: names no limit.
DEFAULT_MAX_CALL_SECONDS = 600.0


@dataclass(frozen=True)
class Players:
    """Who plays a conversation: the agent, the simulated user, and whether the conversations
    are spoken, which the simulated caller plays as calls."""

    agent: AgentSource
    counterpart: SimulatedUser | SimulatedCaller
    spoken: bool = False


@dataclass(frozen=True)
class PlayingLimits:
    """The limits a pass plays within: the turns a text conversation may take, the
    seconds a spoken one's call may last, how many conversations are played at once,
    the command's deadline, None where it has none, how many times the simulated user's
    model is asked for one turn, as its summary records it, and the run's price limit, None
    where it has none."""

    max_turns: int = 32
    max_call_seconds: float = DEFAULT_MAX_CALL_SECONDS
    max_parallelism: int = 12
    deadline: Deadline | None = None
    counterpart_attempts: Callable[[], int] = default_counterpart_attempts
    price: PriceLimit | None = None


@dataclass(frozen=True)
class Spans:
    """How a pass listens for the spans the agent exports: the receiver they are sent to,
    None where it listens for none, and whether a package that declares tools stops
    after its first conversation where no span reached it."""

    receiver: SpanReceiver | None = None
    stop_without: bool = False
