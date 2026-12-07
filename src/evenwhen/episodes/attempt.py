"""One attempt at an episode, and what every attempt in a pass shares."""
from __future__ import annotations

import threading
from collections.abc import Mapping
from dataclasses import dataclass

from evenwhen.authoring.scenario import Brief
from evenwhen.core.call_log import CallLog
from evenwhen.environment.setups import Setup, Setups
from evenwhen.episodes.receiver import SpanReceiver
from evenwhen.episodes.stops import Stops


@dataclass(frozen=True)
class PassContext:
    """What every attempt in a pass shares: the call logs by stage, the accounts and
    their snapshots, the receiver of the agent's spans, the flag that stops the pass, and
    what stops the pass before a simulated user's reply or call."""

    logs: Mapping[str, CallLog]
    setups: Setups
    receiver: SpanReceiver | None = None
    stop: threading.Event | None = None
    stops: Stops | None = None


@dataclass(frozen=True)
class Attempt:
    """One attempt at an episode, on the account its scenario's body set up: its name,
    the session id the agent is handed, the account's setup, the brief the body handed
    the counterpart, the manner the episode drew from its seed and the seed, the trace ids
    issued to the agent, and what the pass's attempts share."""

    name: str
    session: str
    setup: Setup
    brief: Brief
    manner: str | None
    seed: int
    issued: list[str] | None
    context: PassContext
