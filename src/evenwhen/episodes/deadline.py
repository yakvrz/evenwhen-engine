"""The deadline a run plays under, with what its caller asks to stop it sooner, and the pace of
its playing against the deadline."""
from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from typing import NamedTuple

from evenwhen.core.observer import Message
from evenwhen.core.report_format import counted


class Deadline(NamedTuple):
    """The command's deadline: when the command started, on the monotonic
    clock, the seconds it has, and the seconds after it a run has to stop and
    write its record before its process is exited outright; and what the
    caller is asked, before each simulated user's reply, each call to a judging
    model and each conversation started, whether to stop the run there: the
    reason to stop, or None to go on. None where the caller asks nothing."""

    started: float
    seconds: float
    grace: float = 0.0
    cancel: Callable[[], str | None] | None = None

    @property
    def at(self) -> float:
        return self.started + self.seconds

    def cancelled(self) -> str | None:
        """Why the caller stops the run now, None where it goes on."""
        return self.cancel() if self.cancel is not None else None


class Cancelled(BaseException):
    """The caller stopped the run, for ``reason``. Carried as a ``BaseException``, so the
    requirement's code it passes through cannot take it for an error of its own."""

    @property
    def reason(self) -> str:
        """Why the caller stopped the run."""
        return str(self.args[0])


class Pace:
    """The pace of a run's playing against its deadline.

    Once :attr:`enough` episodes have finished, 3 or a tenth of the plan,
    whichever is more, it gives one line: how long an episode takes, and when
    the playing ends at that pace, ``parallelism`` at once, set against the
    deadline, with the ``deadline_seconds`` the playing needs where it ends
    past it. Each episode in flight counts as long as it has run so far, or
    as the mean of those finished where that is more, so the shorter episodes
    of a wave, which finish first, do not stand for it alone; an episode whose scenario faulted was
    not played and says nothing of how long one takes. After the first line
    it gives one more only where the projection first passes the deadline.
    The projection is of the playing alone: judging takes time beyond it. It
    never stops a run."""

    def __init__(self, *, total: int, parallelism: int, deadline: Deadline,
                 started: float) -> None:
        self.total = total
        self.parallelism = max(1, min(parallelism, total))
        self.deadline = deadline
        self.started = started
        self.enough = max(3, math.ceil(total / 10))
        self._finished = 0
        self._took: list[float] = []
        self._said = False
        self._past = False

    def finished(self, took: float | None, now: float,
                 running: Sequence[float] = ()) -> Message | None:
        """Count one episode finished at ``now`` on the monotonic clock,
        ``took`` the seconds it took, None where its scenario faulted, and
        ``running`` how long each episode still in flight has run: the line
        to say, where there is one."""
        self._finished += 1
        if took is not None:
            self._took.append(took)
        floor = sum(self._took) / len(self._took) if self._took else 0.0
        lengths = [*self._took, *(max(one, floor) for one in running)]
        if self._finished < self.enough or self._past or not lengths:
            return None
        each = sum(lengths) / len(lengths)
        ends = self.started + math.ceil(self.total / self.parallelism) * each
        past = ends > self.deadline.at
        if self._said and not past:
            return None
        self._said, self._past = True, past
        pace = (f"pace: {self._finished} of {counted(self.total, 'conversation')} finished in "
                f"{_span(now - self.started)}, {_span(each)} per conversation. Playing "
                f"{self.parallelism} at a time")
        ends_at = (f", the run finishes playing about {_span(ends - self.deadline.started)} after "
                   "the command started, ")
        flags = f"{pace} (--max-parallelism){ends_at}"
        deadline = f"its deadline of {_span(self.deadline.seconds)}"
        given = f"(deadline_seconds = {self.deadline.seconds:g} under [limits] in the profile)"
        if not past:
            return Message(f"{pace}{ends_at}within {deadline}. Judging takes extra time",
                           cli_statement=f"{flags}within {deadline} {given}. Judging takes extra "
                           "time")
        needed = 60 * math.ceil((ends - self.deadline.started) / 60)
        return Message(f"{pace}{ends_at}past {deadline}. Playing alone needs a deadline of "
                       f"{needed}s at least, and judging takes extra time. At the deadline the run "
                       "stops and keeps what finished, and resuming it plays the rest",
                       f". Playing alone needs deadline_seconds = {needed} at least, and judging "
                       "takes extra time. At the deadline the run stops and keeps what finished, "
                       "and `run --resume` plays the rest",
                       cli_statement=f"{flags}past {deadline} {given}")


def _span(seconds: float) -> str:
    """A length of time as a reader takes it in: ``45s``, ``12m05s``,
    ``2h03m``."""
    whole = max(0, round(seconds))
    if whole < 60:
        return f"{whole}s"
    if whole < 3600:
        return f"{whole // 60}m{whole % 60:02d}s"
    return f"{whole // 3600}h{whole % 3600 // 60:02d}m"
