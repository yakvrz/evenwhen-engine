"""Telling the judge to stop a pass when the developer's side stops it: the pass's deadline
passing, or its caller cancelling the run, which the judge cannot ask of the developer's side
itself (:meth:`~evenwhen.evaluation.judge_interface.Judging.stop`)."""
from __future__ import annotations

import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager

from evenwhen.episodes.deadline import Deadline
from evenwhen.evaluation.judge_interface import Judging

#: How often the deadline and the caller are checked while the judge is asked, in seconds.
CHECKED_EVERY = 0.02


def _stopped(judging: Judging, run: str, asked_in: str, deadline: Deadline) -> bool:
    """Tell the judge to stop the pass where ``deadline`` has passed or its caller cancels the
    run; whether it was told."""
    if time.monotonic() >= deadline.at:
        judging.stop(run, asked_in)
        return True
    why = deadline.cancelled()
    if why is not None:
        judging.stop(run, asked_in, why)
        return True
    return False


@contextmanager
def watched(judging: Judging, run: str, asked_in: str,
            deadline: Deadline | None) -> Iterator[None]:
    """While the pass over the run of identifier ``run`` begun at ``asked_in`` is asked of
    ``judging``, tell it to stop once ``deadline`` passes or its caller cancels the run: checked
    once before the pass is asked, then every :data:`CHECKED_EVERY` seconds on a thread of its
    own until the pass is over. Nothing is watched without a deadline."""
    if deadline is None or _stopped(judging, run, asked_in, deadline):
        yield
        return
    over = threading.Event()

    def watch() -> None:
        while not over.wait(CHECKED_EVERY):
            if _stopped(judging, run, asked_in, deadline):
                return

    watcher = threading.Thread(target=watch, name="judging-stop-watcher", daemon=True)
    watcher.start()
    try:
        yield
    finally:
        over.set()
        watcher.join()
