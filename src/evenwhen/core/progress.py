"""A tiny progress heartbeat for the parallel stage loops.

Playing episodes and judging them fan thousands of model calls across a
thread pool, so with no heartbeat a long run looks stalled. ``Progress`` says
``<label>: <done>/<total> (<pct>%)`` to its observer as work completes, throttled
so a long fan-out shows steady movement without flooding the log. It is pure
observability — it never affects results.
"""

from __future__ import annotations

import time

from evenwhen.core.observer import Observer


class Progress:
    """Throttled completion counter. Call :meth:`tick` once per finished item of work;
    it emits a line at most every ``min_interval`` seconds, and always on the final
    tick. Thread-safe enough for the as_completed / executor.map loops: ticks are cheap
    and an occasional duplicated/skipped heartbeat line is harmless. ``missed_as`` is
    how the line names the items that finished without coming to anything."""

    def __init__(
        self, total: int, label: str, observer: Observer, *, missed_as: str,
        min_interval: float = 2.0
    ) -> None:
        self.total = total
        self.label = label
        self.observer = observer
        self.missed_as = missed_as
        self.min_interval = min_interval
        self.done = 0
        self.missed = 0
        self._last_emit = 0.0

    def tick(self, *, missed: int = 0) -> None:
        """``missed`` counts items that finished without coming to anything. Surfacing the
        split live is the point: a run where they pile up must not look identical to a
        healthy one, and a "100%" done counter would hide them unless they are shown
        alongside it."""
        self.done += 1
        self.missed += missed
        now = time.monotonic()
        if self.done >= self.total or (now - self._last_emit) >= self.min_interval:
            self._last_emit = now
            pct = int(self.done * 100 / self.total) if self.total else 100
            tail = f", {self.missed} {self.missed_as}" if self.missed else ""
            self.observer.status(f"{self.label}: {self.done}/{self.total} ({pct}%{tail})",
                                 quotes=False)
