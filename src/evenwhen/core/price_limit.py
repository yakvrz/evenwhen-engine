"""A limit on the customer's price of a run (`core/pricing.py`), held as the run plays and is
judged: the price charged so far, with what is held for each charge under way, and whether the
next charge fits under the limit.

A simulated user's reply on chat holds its fee before it is asked. A call holds, as it starts,
the most its seconds can come to, and is settled at the seconds it lasted. A rule's first call
to the LLM judge on a conversation holds the fee of a rule judged. What the price can come to is
never less than what the run is charged in fees, so a run held to the limit is charged no more
than it. Evenwhen's service holds, beside the fees, the most each model call can cost
(:func:`most_input_tokens`) against the run's ceiling and the account's balance.
"""
from __future__ import annotations

import math
import threading
from collections.abc import Mapping
from typing import Any

from evenwhen.core.json_contracts import canonical_json
from evenwhen.core.pricing import Rates

#: The tokens a call's messages and its reply schema add to their text: the role of each
#: message and what marks where it begins and ends.
_FRAMING_TOKENS = 64

#: The most input tokens a second of a recording is taken to come to, sent to a model that
#: hears.
AUDIO_TOKENS_A_SECOND_AT_MOST = 100


def most_input_tokens(system: str, user: str, schema: Mapping[str, Any],
                      audio_seconds: float | None = None) -> int:
    """The most input tokens a call with this system message, user message and reply schema can
    report: a model's tokenizer makes no token shorter than one byte, so a text is at most its
    bytes in UTF-8, with :data:`_FRAMING_TOKENS` for how the call frames them, and
    :data:`AUDIO_TOKENS_A_SECOND_AT_MOST` for each second of a recording sent with it."""
    text = sum(len(part.encode("utf-8")) for part in (system, user, canonical_json(schema)))
    return most_tokens_of(text, audio_seconds)


def most_tokens_of(text_bytes: int, audio_seconds: float | None = None) -> int:
    """The most input tokens a call whose messages and reply schema come to ``text_bytes`` bytes
    in UTF-8 can report, with ``audio_seconds`` of a recording sent with it
    (:func:`most_input_tokens`)."""
    return (text_bytes + _FRAMING_TOKENS
            + round((audio_seconds or 0.0) * AUDIO_TOKENS_A_SECOND_AT_MOST))


def most_call_seconds(max_call_seconds: float, done_after_silence: float) -> int:
    """The most seconds a call can be charged: its time limit, and the agent's last words played
    out after it says it is done, which the line waits ``done_after_silence`` for at most."""
    return math.ceil(max_call_seconds + done_after_silence)


class PriceLimitReached(BaseException):
    """The next charge would take the run's price over its limit, so the run stops before it.
    Carried as a ``BaseException``, so the requirement's code it passes through cannot take it
    for an error of its own. Where the limit's holder knows them, ``needs_usd`` is what the next
    charge needs held and ``left_usd`` what the limit leaves of it."""

    def __init__(self, limit_usd: float, needs_usd: float | None = None,
                 left_usd: float | None = None) -> None:
        super().__init__(limit_usd)
        self.limit_usd = limit_usd
        self.needs_usd = needs_usd
        self.left_usd = left_usd

    def least_limit_usd(self) -> float | None:
        """The least limit under which the next charge is held, to the cent above; None where
        what it needs isn't known."""
        if self.needs_usd is None or self.left_usd is None:
            return None
        return math.ceil(round((self.limit_usd - self.left_usd + self.needs_usd) * 100, 6)) / 100


class PriceLimit:
    """The customer's price of a run held to ``limit_usd``, at the rate card ``rates``:
    ``spent_usd`` what was charged before this pass, and each charge of the pass added as it is
    held. Charges may be held from several threads at once."""

    def __init__(self, limit_usd: float, rates: Rates, spent_usd: float = 0.0) -> None:
        self.limit_usd = limit_usd
        self.rates = rates
        self._spent = spent_usd
        self._held = threading.Lock()

    @property
    def spent_usd(self) -> float:
        """What the run is charged so far, with what is held for the charges under way."""
        with self._held:
            return round(self._spent, 6)

    def hold(self, usd: float) -> bool:
        """Hold ``usd`` for a charge about to be made, where it fits under the limit; whether
        it does. A charge that does not fit holds nothing."""
        with self._held:
            if round(self._spent + usd, 6) > self.limit_usd:
                return False
            self._spent += usd
            return True

    def settle(self, held: float, charged: float) -> None:
        """A charge that held ``held`` is made, and comes to ``charged``."""
        with self._held:
            self._spent += charged - held
