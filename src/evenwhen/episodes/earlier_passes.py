"""What the earlier passes over a run left, and what a further pass over it
plays."""
from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any, NamedTuple

from evenwhen.core import endings
from evenwhen.core.contracts import (
    ATTRIBUTED_TO_THE_AGENT,
    EPISODES_SUMMARY_SCHEMA,
    READABLE_EPISODES_SUMMARY_SCHEMAS,
)
from evenwhen.core.data import read_jsonl
from evenwhen.core.refusal import RefusedValue
from evenwhen.episodes import ACCEPTED, FAILED_STOP
from evenwhen.episodes.planned import load_planned
from evenwhen.runs import artifacts as run_artifacts


class Earlier(NamedTuple):
    """What a run's earlier passes left: the episodes they kept, those whose
    scenario faulted, the snapshots of the episodes kept, and the summary they
    wrote; and what a pass plays again, those that failed to run and those kept
    whose agent failed before it replied."""

    rows: list[dict[str, Any]]
    failed_to_run: list[dict[str, Any]]
    never_replied: list[dict[str, Any]]
    faulted: list[dict[str, Any]]
    snapshots: list[dict[str, Any]]
    summary: dict[str, Any]

    def finished(self) -> set[str]:
        """Every episode no later pass plays."""
        return {str(one["episode"]) for one in [*self.rows, *self.faulted]}

    def attempts(self, made: Mapping[str, int]) -> dict[str, list[dict[str, Any]]]:
        """The attempts recorded at each episode a later pass plays again, in
        the shape of a row's ``failed_attempts``. An episode kept whose agent
        never replied becomes its failed attempts and one more, charged to whom
        its failed turn was, its number the last ``made`` holds of it."""
        tried = {str(one["episode"]): list(one["attempts"]) for one in self.failed_to_run}
        for row in self.never_replied:
            before = list(row.get("failed_attempts") or ())
            failed = next((turn for turn in row["turns"] if turn["status"] != ACCEPTED), {})
            tried[str(row["episode"])] = [*before, {
                "attempt": made.get(str(row["episode"]), len(before) + 1),
                "session_id": row["session_id"], "status": row["status"],
                "stop_reason": row["stop_reason"],
                "reason": failed.get("reason", row["stop_reason"]),
                "charged_to": failed.get("charged_to", ATTRIBUTED_TO_THE_AGENT)}]
        return tried


def _failed_before_it_replied(row: Mapping[str, Any]) -> bool:
    """Whether a kept episode ended on a failure before the agent replied."""
    return row["status"] == FAILED_STOP and not endings.held(row)


def earlier(run: Path) -> Earlier:
    """What the passes over ``run`` have left, refused where it holds no
    finished pass."""
    if not (run / run_artifacts.EPISODES).is_file():
        raise RefusedValue(f"{run} has no {run_artifacts.EPISODES}: no pass over it finished, so "
                           "there's nothing to resume")
    summary = json.loads((run / run_artifacts.EPISODES_SUMMARY).read_text(encoding="utf-8"))
    if summary.get("schema") not in READABLE_EPISODES_SUMMARY_SCHEMAS:
        raise RefusedValue(f"{run / run_artifacts.EPISODES_SUMMARY} has schema "
                           f"{summary.get('schema')!r}, expected {EPISODES_SUMMARY_SCHEMA!r}: the "
                           "run was played with another version of Evenwhen")
    rows = list(read_jsonl(run / run_artifacts.EPISODES))
    never_replied = [row for row in rows if _failed_before_it_replied(row)]
    again = {str(row["episode"]) for row in never_replied}
    return Earlier([row for row in rows if str(row["episode"]) not in again],
                    list(read_jsonl(run / run_artifacts.FAILED_TO_RUN)), never_replied,
                    list(summary.get("faulted") or ()),
                    [row for row in read_jsonl(run / run_artifacts.SNAPSHOTS)
                     if str(row["episode_id"]) not in again], summary)


def remaining(run_dir: str | Path) -> list[dict[str, Any]]:
    """The planned episodes of a played run a further pass plays: those a
    deadline or a failed connection check left unplayed, those that failed to
    run, and those whose agent failed before it replied. An episode kept
    otherwise is finished, and so is one whose scenario faulted, since its code
    would fault again."""
    run = Path(run_dir)
    finished = earlier(run).finished()
    return [one for one in load_planned(run / run_artifacts.PLANNED_EPISODES)
            if one["episode"] not in finished]

