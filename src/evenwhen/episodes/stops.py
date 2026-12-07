"""What stops a pass part way before its deadline: its caller cancelling the run
(:class:`~evenwhen.episodes.deadline.Deadline`), Evenwhen's service failing
(:class:`ServiceFailed`), or the next charge taking the run's price over its limit
(`core/price_limit.py`), asked before each simulated user's reply on chat and as each
conversation and each call starts; and how a run's summary records such a stop."""
from __future__ import annotations

import threading
from typing import Any

from evenwhen.core.price_limit import PriceLimit, PriceLimitReached
from evenwhen.episodes.deadline import Cancelled, Deadline

#: The key of a run summary that records the run's price limit stopped it, with the limit,
#: ``usd``, how many planned conversations it didn't play, ``not_played``, and whether it stopped
#: while it played or while it was judged, ``during``.
PRICE_LIMIT = "price_limit"
#: The key of a run summary that records its caller cancelled the run, with the caller's
#: ``reason``, ``not_played`` and ``during`` as above.
CANCELLED = "cancelled"
#: The keys of a run summary that record what stopped the run part way, to be resumed.
STOPPED_PART_WAY = (PRICE_LIMIT, CANCELLED)
PLAYING, JUDGING = "playing", "judging"


class ServiceFailed(Cancelled):
    """Evenwhen's service could not be reached, or broke off a call before it answered: the
    failure each implementation of the simulated user, the judge and the estimate that reaches
    the service raises. The run stops there as where its caller cancels it, its summary
    recording ``reason``, what happened, and is finished later by resuming or judging it
    again."""


def stop_entry(stop: BaseException, *, not_played: int, during: str) -> tuple[str, dict[str, Any]]:
    """The key and the entry a run summary records ``stop`` under: what stopped the run, how
    many planned conversations it didn't play, and ``during`` which it stopped."""
    if isinstance(stop, PriceLimitReached):
        return PRICE_LIMIT, {"usd": stop.limit_usd, "not_played": not_played, "during": during}
    if isinstance(stop, Cancelled):
        return CANCELLED, {"reason": stop.reason, "not_played": not_played, "during": during}
    raise TypeError(f"{type(stop).__name__} is not a stop a run summary records")


def stopped_while_judging(receipt: dict[str, Any]) -> dict[str, Any]:
    """``receipt`` without the stop it records of a judging, which the next judging finishes."""
    return {key: value for key, value in receipt.items()
            if not (key in STOPPED_PART_WAY and (value or {}).get("during") == JUDGING)}


class Stops:
    """What stops a pass before a conversation starts or a simulated user's next reply or call,
    setting ``event``, the pass's stop, so that every conversation in flight stops at its next
    turn: the caller's cancelling, asked through ``deadline``, None where there is none, and the
    run's ``price``, None where it has no limit. ``by`` is what stopped it, None while nothing
    has."""

    def __init__(self, event: threading.Event, deadline: Deadline | None,
                 price: PriceLimit | None) -> None:
        self.event = event
        self.deadline = deadline
        self.price = price
        self.by: BaseException | None = None
        self._held = threading.Lock()

    def stop(self, stop: BaseException) -> None:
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

    def reply(self) -> bool:
        """Whether the simulated user may send its next reply on chat, charged at its rate; the
        pass stops where the caller cancels it or the reply would take the price over its
        limit."""
        if not self.go_on():
            return False
        price = self.price
        if price is not None and not price.hold(price.rates.simulated_user_reply):
            self.stop(PriceLimitReached(price.limit_usd))
            return False
        return True

    def call(self, seconds: float) -> float | None:
        """What is held for a call about to start that can be charged ``seconds`` at most; None
        where the pass stops instead, as at :meth:`reply`."""
        if not self.go_on():
            return None
        price = self.price
        if price is None:
            return 0.0
        most = seconds * price.rates.call_minute / 60
        if not price.hold(most):
            self.stop(PriceLimitReached(price.limit_usd))
            return None
        return most

    def call_ended(self, held: float, seconds: float) -> None:
        """A call that held ``held`` lasted ``seconds``."""
        if self.price is not None:
            self.price.settle(held, seconds * self.price.rates.call_minute / 60)
