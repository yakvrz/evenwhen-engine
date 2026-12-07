"""The snapshots: one row per boundary at which Evenwhen took a snapshot
of an episode's account, written by Evenwhen itself.

What makes it evidence. Evenwhen called the package's ``snapshot`` on the
episode's account and wrote down what came back, at a moment it chose: after
the setup, after each of the agent's turns, and at the end. Nothing here is
reported by the agent.

Where a row stands in the episode is what it is tied to: ``start`` and
``end`` stand before and after everything, and ``after_turn`` names the turn
it follows by its number among the episode's turns. The evaluator places each
row in the episode's one event order from that tie and nothing else.

A snapshot that fails is written down as no row: before the agent replied
it fails its attempt at the episode, and after, it ends the episode, truncated by the
operator's systems, so every row holds a state.

Its reader is the evidence's (`runs/evidence.py`).
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from evenwhen.core.contracts import SNAPSHOT_ROW_SCHEMA
from evenwhen.core.json_contracts import compact_json

#: The boundaries a snapshot is taken at.
START = "start"
AFTER_TURN = "after_turn"
END = "end"
BOUNDARIES = (START, AFTER_TURN, END)


def snapshot_row(*, episode: str, seq: int, at: str, boundary: str,
                 turn: int | None = None, state: Mapping[str, Any]) -> dict[str, Any]:
    """The writer. The tie a boundary needs is refused here rather than
    believed."""
    if boundary not in BOUNDARIES:
        raise ValueError(f"boundary must be one of {list(BOUNDARIES)}, not {boundary!r}")
    if (boundary == AFTER_TURN) != (turn is not None):
        raise ValueError("a snapshot after a turn names that turn, and only it does")
    if not isinstance(at, str) or not at.strip():
        raise ValueError("a row records when Evenwhen took the snapshot (`at`)")
    return {
        "schema": SNAPSHOT_ROW_SCHEMA,
        "episode_id": episode,
        "seq": seq,
        "at": at,
        "boundary": boundary,
        "turn": turn,
        "state": dict(state),
    }


def append_snapshots(path: str | Path, rows: Sequence[Mapping[str, Any]]) -> None:
    """Append rows to an attempt's file of snapshots, one JSON object per line."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a", encoding="utf-8") as handle:
        for row in rows:
            handle.write(compact_json(dict(row)) + "\n")
