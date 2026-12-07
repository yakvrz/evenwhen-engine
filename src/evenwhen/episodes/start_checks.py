"""What a run checks before it starts another conversation: the connection to the
agent, after a conversation the agent never replied to, and, until a span of the
agent's arrives, whether the first conversation's spans say the rest are worth
paying for."""
from __future__ import annotations

import threading
from collections.abc import Callable, Mapping
from typing import Any

from evenwhen.core import endings
from evenwhen.core.contracts import ATTRIBUTED_TO_THE_OPERATORS_SYSTEMS
from evenwhen.core.observer import Observer
from evenwhen.episodes import MAX_ATTEMPTS
from evenwhen.episodes.reported_system import no_span_reached

#: How long a worker waiting on the connection check waits before it looks
#: again whether the run has stopped, in seconds.
_LOOK_AGAIN_SECONDS = 0.5

#: How often a worker waiting for the first conversation looks whether a span
#: of the agent's has arrived, in seconds.
_SPAN_LOOK_SECONDS = 0.1


class Reaching:
    """The connection to the agent, checked again by ``check`` after an
    episode the agent never replied to (:func:`~evenwhen.core.endings.held`),
    or one every attempt at which failed on the operator's systems, so that
    a broken backend stops the run, before another episode starts: by the
    first worker about to start one,
    while the others wait for it. ``check`` returns why the agent cannot be
    reached, or ``""`` where it can. Once a check fails, ``failed`` says why,
    and no episode starts; those in flight finish. Nothing is checked where
    no episode is left to start."""

    def __init__(self, check: Callable[[], str], stop: threading.Event,
                 observer: Observer) -> None:
        self._check, self._stop, self._observer = check, stop, observer
        self._turn = threading.Condition()
        #: An episode that owes a check ended since the last check began;
        #: and a check is under way.
        self._owed = self._checking = False
        self.failed = ""

    def ended(self, row: Mapping[str, Any] | None,
              failed: Mapping[str, Any] | None = None) -> None:
        """An episode ended, ``row``, None where none was kept, and
        ``failed``, its record where it failed to run: where the agent never
        replied in it, or every attempt at it failed on the operator's
        systems, the connection is owed a check."""
        unheld = row is not None and not endings.held(row)
        broken = failed is not None and all(
            one["charged_to"] == ATTRIBUTED_TO_THE_OPERATORS_SYSTEMS
            for one in failed["attempts"][-MAX_ATTEMPTS:])
        if unheld or broken:
            with self._turn:
                self._owed = True

    def may_start(self) -> bool:
        """Whether an episode may start now: once the check owed, where one
        is, has passed, and while none has failed and the run goes on."""
        while True:
            with self._turn:
                while self._checking and not self.failed and not self._stop.is_set():
                    self._turn.wait(_LOOK_AGAIN_SECONDS)
                if self.failed or self._stop.is_set():
                    return False
                if not self._owed:
                    return True
                self._owed, self._checking = False, True
            why = ""
            try:
                why = self._check()
            finally:
                with self._turn:
                    self._checking = False
                    self.failed = why
                    self._turn.notify_all()
                if why:
                    failed = (f"the connection check failed: {why}. A conversation ended "
                              "before the agent replied, so the run checked the connection")
                    ends = ("No more conversations will start, and those in progress will "
                            "finish.")
                    self._observer.status(
                        f"{failed} to the agent again. {ends}", quotes=True,
                        cli_statement=f"run: {failed} again, as `validate --connect` does. "
                        f"{ends}")


class FirstConversation:
    """Conversations played one at a time until a span of the agent's reaches
    the run, ``heard`` set, or the agent has replied in one, whose spans say
    whether the rest are worth paying for: where neither a span nor anything
    the agent reported itself reached the run (:func:`no_span_reached`), the
    run stops there, ``no_spans`` true, having paid for that conversation
    alone. One the agent never replied in says nothing of its spans, so the
    next is played alone in turn. The others start as soon as a span arrives,
    while the first is still being played."""

    def __init__(self, stop: threading.Event, heard: threading.Event) -> None:
        self._stop, self._heard = stop, heard
        self._turn = threading.Condition()
        self._playing = self._settled = False
        self.no_spans = False

    def may_start(self) -> bool:
        """Whether a conversation may start now: once it's this one's turn, or
        a span has arrived, and while the run goes on."""
        with self._turn:
            while self._playing and not self._heard.is_set() and not self._stop.is_set():
                self._turn.wait(_SPAN_LOOK_SECONDS)
            if self._stop.is_set():
                return False
            self._settled = self._settled or self._heard.is_set()
            self._playing = not self._settled
            return True

    def ended(self, row: Mapping[str, Any] | None) -> None:
        """A conversation allowed to start ended, ``row``, None where none was
        kept."""
        with self._turn:
            self._settled = self._settled or self._heard.is_set()
            if not self._settled and row is not None and endings.held(row):
                self._settled = True
                if no_span_reached(row):
                    self.no_spans = True
                    self._stop.set()
            self._playing = False
            self._turn.notify_all()
