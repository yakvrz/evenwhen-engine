"""What stops a pass part way before its deadline: its caller cancelling the run
(:class:`~evenwhen.episodes.deadline.Deadline`), asked before each simulated user's reply on chat
and as each conversation and each call starts; and how a run's summary records such a stop."""
from __future__ import annotations

import threading
from typing import Any

from evenwhen.episodes.deadline import Cancelled, Deadline

#: The key of a run summary that records its caller cancelled the run, with the caller's
#: ``reason``, how many planned conversations it didn't play, ``not_played``, and whether it
#: stopped while it played or while it was judged, ``during``.
CANCELLED = "cancelled"
PLAYING, JUDGING = "playing", "judging"


def stop_entry(stop: Cancelled, *, not_played: int, during: str) -> tuple[str, dict[str, Any]]:
    """The key and the entry a run summary records ``stop`` under: why the run was cancelled,
    how many planned conversations it didn't play, and ``during`` which it stopped."""
    return CANCELLED, {"reason": stop.reason, "not_played": not_played, "during": during}


def stopped_while_judging(receipt: dict[str, Any]) -> dict[str, Any]:
    """``receipt`` without the stop it records of a judging, which the next judging finishes."""
    return {key: value for key, value in receipt.items()
            if not (key == CANCELLED and (value or {}).get("during") == JUDGING)}


class Stops:
    """What stops a pass before a conversation starts or a simulated user's next reply or call,
    setting ``event``, the pass's stop, so that every conversation in flight stops at its next
    turn: the caller's cancelling, asked through ``deadline``, None where there is none. ``by`` is
    what stopped it, None while nothing has."""

    def __init__(self, event: threading.Event, deadline: Deadline | None) -> None:
        self.event = event
        self.deadline = deadline
        self.by: Cancelled | None = None
        self._held = threading.Lock()

    def stop(self, stop: Cancelled) -> None:
        """Stop the pass for ``stop``, where nothing has stopped it already."""
        with self._held:
            if self.by is None:
                self.by = stop
        self.event.set()

    def go_on(self) -> bool:
        """Whether the caller lets the pass go on; it stops where the caller cancels it."""
        why = self.deadline.cancelled() if self.deadline is not None else None
        if why is not None:
            self.stop(Cancelled(why))
            return False
        return True
