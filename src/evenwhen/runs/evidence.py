"""A run's evidence, read: the snapshots of its episodes, and how each
attempt a call log records ended.

The snapshots are read back as they were written: a line that does not
parse refuses, since a lost row is a lost boundary and every answer over the
rows after it would be wrong. An episode's snapshots are held to the count
its row closed with: a missing snapshot is not an unchanged state.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from evenwhen.core.contracts import (
    CALL_RECORD_SCHEMA,
    NO_AUDIO_CALL_RECORD_SCHEMA,
    UNFINGERPRINTED_CALL_RECORD_SCHEMA,
    UNMARKED_CALL_RECORD_SCHEMA,
    UNPREFIXED_CALL_RECORD_SCHEMA,
)
from evenwhen.core.json_contracts import strict_json_loads
from evenwhen.core.refusal import RefusedValue
from evenwhen.core.report_format import counted
from evenwhen.runs.artifacts import SNAPSHOTS


def read_snapshots(path: str | Path) -> list[dict[str, Any]]:
    """Every snapshot row in a file, in file order; a line that does not parse
    refuses."""
    target = Path(path)
    if not target.exists():
        return []
    rows: list[dict[str, Any]] = []
    for number, line in enumerate(target.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            row = strict_json_loads(line)
        except ValueError as exc:
            raise ValueError(f"{target}:{number}: unreadable snapshot row — {exc}") from exc
        if not isinstance(row, dict):
            raise ValueError(f"{target}:{number}: a snapshot row must be a JSON object")
        rows.append(row)
    return rows


def episode_snapshots(run: Path, rows: Sequence[Mapping[str, Any]]) -> dict[str, list[Any]]:
    """Each played episode's snapshots, in the order they were taken, held to
    the count its row closed with. A missing snapshot is not an unchanged
    state: a file short of what the episodes say refuses before any judge is
    asked."""
    taken: dict[str, list[Mapping[str, Any]]] = {}
    for row in read_snapshots(run / SNAPSHOTS):
        taken.setdefault(str(row["episode_id"]), []).append(row)
    held: dict[str, list[Any]] = {}
    for row in rows:
        name = str(row["episode"])
        mine = sorted(taken.pop(name, []), key=lambda one: int(one["seq"]))
        if len(mine) != int(row.get("snapshots") or 0):
            raise RefusedValue(f"{run / SNAPSHOTS}: conversation {name} ended with "
                               f"{counted(int(row.get('snapshots') or 0), 'snapshot')}, but the "
                               f"file has {len(mine)}")
        held[name] = [one["state"] for one in mine]
    if taken:
        raise RefusedValue(f"{run / SNAPSHOTS}: has snapshots of conversations that aren't in the "
                           f"run: {sorted(taken)}")
    return held


def status_of(row: dict[str, object]) -> object:
    """How a logged attempt ended, read from a row of any schema in
    :data:`~evenwhen.core.contracts.READABLE_CALL_RECORD_SCHEMAS`: its ``status``, which the two
    records that name it ``outcome`` hold there."""
    return (row.get("status") if row.get("schema") in (CALL_RECORD_SCHEMA,
                                                       NO_AUDIO_CALL_RECORD_SCHEMA,
                                                       UNPREFIXED_CALL_RECORD_SCHEMA,
                                                       UNMARKED_CALL_RECORD_SCHEMA,
                                                       UNFINGERPRINTED_CALL_RECORD_SCHEMA)
            else row.get("outcome"))
