"""The agent's turns of a run, counted beside what its model calls cost Evenwhen: they run on the
operator's infrastructure, unmetered here, so they are never in the figure. Beside them stand the
model calls the agent's spans record (:func:`~evenwhen.core.model_rates.agent_spend`), the
operator's spend."""
from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from evenwhen.core import model_rates
from evenwhen.core.contracts import AGENT_STAGE
from evenwhen.core.data import read_jsonl
from evenwhen.runs import artifacts as run_artifacts


def agent_turns(run: Path) -> dict[str, Any]:
    """The agent's turns of the run at ``run``, as a report states them under its ``cost``:
    ``{"agent": {"turns", ...}}``, nothing where the agent took none."""
    log = run_artifacts.call_log(run, AGENT_STAGE)
    turns = sum(1 for _ in read_jsonl(log)) if log.exists() else 0
    if not turns:
        return {}
    played = run / run_artifacts.EPISODES
    said = [turn for row in (read_jsonl(played) if played.exists() else ())
            for turn in row.get("turns") or ()]
    return {"agent": {"turns": turns, **model_rates.agent_spend(said)}}


def with_agent_turns(cost: Mapping[str, Any], run: Path) -> dict[str, Any]:
    """``cost``, what a run's model calls cost Evenwhen, with the agent's turns of the run at
    ``run`` beside it."""
    return {**cost, **agent_turns(run)}
