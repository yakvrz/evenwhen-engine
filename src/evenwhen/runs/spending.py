"""What a command has spent on Evenwhen's model calls against its ``--max-cost``, read from the
run's call logs as they grow: the simulated user's, the transcriber's and each judging model's,
never the agent's own."""
from __future__ import annotations

import json
import threading
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from evenwhen.core import model_rates
from evenwhen.core.contracts import AGENT_STAGE
from evenwhen.core.refusal import Refusal
from evenwhen.runs.artifacts import call_logs


def upper_bound(estimate: Mapping[str, Any]) -> float:
    """The most the estimated model calls can cost, every reply at its token limit."""
    return float(estimate["estimate"]["cost_usd"]["usd_at_the_token_cap"])


def refuse_over_the_limit(estimate: Mapping[str, Any], max_cost: float, command: str) -> None:
    """Refuse a command whose estimate's upper bound is above ``max_cost``, before anything is
    spent."""
    most = upper_bound(estimate)
    if most > max_cost:
        raise Refusal(
            f"{command} could cost up to ${most:.4f}, above its limit of ${max_cost:.4f}, so "
            "nothing was started",
            f": raise --max-cost to {most:.2f} or more, or play fewer conversations",
            cli_statement=f"{command} could cost up to ${most:.4f}, above --max-cost "
            f"{max_cost:g}, so nothing was started")


def _billed(row: Mapping[str, Any]) -> float:
    try:
        rates: tuple[float, ...] | None = model_rates.rate_for_model(str(row.get("model") or ""))[1]
    except model_rates.UnpricedModelError:
        rates = None
    return model_rates.call_usd(row, rates) or 0.0


class Spending:
    """What a command has spent since it began on the run in ``run``, held to ``limit_usd``.
    The calls the run's logs held before the command began are not counted."""

    def __init__(self, run: Path, limit_usd: float) -> None:
        self.limit_usd = limit_usd
        self._run = run
        self._read: dict[Path, int] = {}
        self._spent = 0.0
        self._lock = threading.Lock()
        self._take_in()
        self._spent = 0.0

    def _take_in(self) -> None:
        for log in call_logs(self._run):
            if log.stem == AGENT_STAGE:
                continue
            with log.open("rb") as held:
                held.seek(self._read.get(log, 0))
                text = held.read()
            whole = text[:text.rfind(b"\n") + 1]
            self._read[log] = self._read.get(log, 0) + len(whole)
            for line in whole.splitlines():
                if line.strip():
                    self._spent += _billed(json.loads(line))

    def spent(self) -> float:
        """What the command has spent so far, in dollars."""
        with self._lock:
            self._take_in()
            return self._spent

    def reached(self) -> str | None:
        """Why the command stops, where what it has spent has reached its limit; None where it
        goes on."""
        spent = self.spent()
        if spent < self.limit_usd:
            return None
        return f"it spent ${spent:.4f}, reaching its limit of ${self.limit_usd:g}"

    def after(self, asked: Callable[[], str | None] | None) -> Callable[[], str | None]:
        """Why the command stops: its caller's reason, ``asked``, where it has one, else this
        limit's; None where it goes on."""
        def cancel() -> str | None:
            return (asked() if asked is not None else None) or self.reached()

        return cancel
