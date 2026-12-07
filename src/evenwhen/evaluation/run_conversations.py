"""The conversations a reading is of, as the runs hold them: the runs a path names, each
episode of a run where it stands and its digest, and one as a page a person reads shows it."""
from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any, NamedTuple

from evenwhen.core.data import read_jsonl
from evenwhen.core.refusal import RefusedValue
from evenwhen.evaluation.digests import conversation_digest
from evenwhen.package.transcript import transcript
from evenwhen.runs import artifacts as run_artifacts
from evenwhen.runs.evidence import episode_snapshots


def runs_at(paths: Iterable[str | Path]) -> list[Path]:
    """The run directories each of ``paths`` names: itself where it holds a
    run's episodes, or every run beneath it. A path holding neither is
    refused."""
    found: list[Path] = []
    for given in paths:
        path = Path(given)
        beneath = ([path] if (path / run_artifacts.EPISODES).is_file()
                   else sorted(one.parent for one in path.rglob(run_artifacts.EPISODES)))
        if not beneath:
            raise RefusedValue(f"no {run_artifacts.EPISODES} in or under {path}")
        found += beneath
    return list(dict.fromkeys(found))


class Held(NamedTuple):
    """One conversation as a run holds it."""

    run: Path
    row: Mapping[str, Any]
    snapshots: Sequence[Any]


def conversations_of(run: Path) -> dict[str, Held]:
    """Each episode of the run ``run`` by its id, read where it stands."""
    rows = list(read_jsonl(run / run_artifacts.EPISODES))
    snapshots = episode_snapshots(run, rows)
    return {str(row["episode"]): Held(run, row, snapshots[str(row["episode"])]) for row in rows}


def digests_of(run: Path) -> dict[str, str]:
    """Each episode of the run by its id, as its conversation's digest."""
    return {episode: conversation_digest(held.row, held.snapshots)
            for episode, held in conversations_of(run).items()}


def shown(held: Held) -> dict[str, Any]:
    """The conversation ``held`` as a page a person reads shows it: its messages, responses and
    tool calls in order (:func:`~evenwhen.package.transcript.transcript`), and the records at
    its start and at its end."""
    records = list(held.snapshots)
    return {"turns": transcript(held.row.get("turns") or ()),
            "records": [records[0], records[-1]] if records else []}


def episode_shown(runs: Mapping[str, Path]) -> Callable[[str, str], dict[str, Any]]:
    """What shows an episode of ``runs``, each directory by its run's id, by the run's id and
    the episode's (:func:`shown`)."""
    held: dict[str, dict[str, Held]] = {}

    def show(run_id: str, episode: str) -> dict[str, Any]:
        if run_id not in held:
            held[run_id] = conversations_of(Path(runs[run_id]))
        return shown(held[run_id][episode])

    return show
