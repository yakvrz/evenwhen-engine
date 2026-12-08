"""A recorded run copied into a run of its own, to be judged there under the package as it
stands, playing nothing (``judge --into``).

The copy holds the source's evidence: its episodes, snapshots, planned episodes, the episodes
that failed to run and the package as it was played. No report, answer or call log comes
across, since the copy's results are its own. The source is only read: it takes no lock and no
file, and its episodes must be of the schema this version writes.

The copy has an identity of its own and its lineage says where it came from, ``carried``: the
source's directory and run id, the fingerprint of each file the evidence was read from, how
many episodes were taken, and what played them, ``played``
(:func:`~evenwhen.runs.lineage.played_identity`). Its run summary says what the copy holds
(:func:`_receipt`). Copying again into the same directory finds it done, so a judging stopped
part way resumes and pays only for the pages not answered yet. A spoken episode's recording
isn't copied: it is read from the source's folder.

What a page needs and a recording does not hold is refused by name (:func:`missing`).
"""
from __future__ import annotations

import shutil
from collections.abc import Collection, Mapping, Sequence
from pathlib import Path
from typing import Any

from evenwhen.core.contracts import (
    EPISODE_SCHEMA,
    PLANNED_EPISODE_SCHEMA,
)
from evenwhen.core.data import read_jsonl, sha256_file, write_jsonl
from evenwhen.core.observer import Message
from evenwhen.core.refusal import RefusedValue
from evenwhen.core.report_format import counted
from evenwhen.runs import artifacts as run_artifacts
from evenwhen.runs import lineage, lineage_schema
from evenwhen.runs.evidence import read_snapshots

#: What a turn of the agent's records for a page given the operator's
#: instructions: what it was told, and the tools it was given.
TOLD = ("instructions", "tools")
def carried_from(run: str | Path) -> Path | None:
    """The recorded run ``run`` was carried from, where it was carried and
    the source is still there."""
    held = lineage_schema.load_lineage(run)
    source = Path(((held or {}).get("carried") or {}).get("from") or "")
    return source if held and held.get("carried") and source.is_dir() else None


def recorded_rows(source: Path, episodes: int | None = None) -> list[dict[str, Any]]:
    """The episodes the run at ``source`` recorded, in the order it played them, the first
    ``episodes`` of them where that is given. A row of another schema is refused."""
    path = source / run_artifacts.EPISODES
    if not path.is_file():
        raise RefusedValue(f"{source} has no {run_artifacts.EPISODES}, so there's no recorded "
                           "conversation to copy")
    rows = list(read_jsonl(path))
    rows = rows if episodes is None else rows[:episodes]
    for row in rows:
        if row.get("schema") != EPISODE_SCHEMA:
            raise RefusedValue(f"{path}: conversation {row.get('episode')} is of schema "
                               f"{row.get('schema')!r}, and this version of Evenwhen reads "
                               f"{EPISODE_SCHEMA}")
    return rows


def missing(rows: Sequence[Mapping[str, Any]], told_to: Collection[str]) -> Message | None:
    """What these recorded episodes lack for the requirements ``told_to``,
    those given the operator's instructions, in words; None where they lack
    nothing. A page given them shows what the agent was told and the tools it
    was given, and a recording that kept neither would have the page say the
    operator told it nothing. A turn of the agent's that failed may hold none,
    and a page reads only those accepted, so what counts is that those hold
    them at all."""
    if not told_to:
        return None
    lacking: dict[str, int] = {}
    for row in rows:
        turns = [turn for turn in row.get("turns") or ()
                 if turn.get("sender") == "agent" and turn.get("status") == "accepted"]
        for field in TOLD if turns else ():
            if not any(field in turn for turn in turns):
                lacking[field] = lacking.get(field, 0) + 1
    if not lacking:
        return None
    said = " and ".join(f"{field} on {count} of its {counted(len(rows), 'conversation')}"
                        for field, count in lacking.items())
    lacks = (f"the recording doesn't have {said}, and the prompt for "
             f"{', '.join(sorted(told_to))} needs them")
    return Message(f"{lacks}, so only the other rules can be judged",
                   ": list the other rules with --requirements", cli_statement=lacks)


def _source_lineage(source: Path) -> Mapping[str, Any]:
    """The source's lineage; a run with none has no package or agent to name, and is refused."""
    held = lineage_schema.load_lineage(source)
    if held is None:
        raise RefusedValue(f"{source} has no {run_artifacts.LINEAGE}, so nothing records what "
                           "played its conversations")
    return held


def _held(run: Path, source: Path, episodes: int | None) -> bool:
    """Whether ``run`` is this source already carried; refused where it holds anything else."""
    if not any(one.name != run_artifacts.RUN_LOCK for one in run.iterdir()):
        return False
    held = lineage_schema.load_lineage(run) or {}
    carried = held.get("carried") or {}
    if carried.get("from") != str(source) or carried.get("episodes") != episodes:
        raise RefusedValue(f"{run} already has something other than a copy of {source} with these "
                           "conversations: name a new directory")
    return True


#: What the command line says of a copy named into the recorded run itself.
_NEW_DIRECTORY = "needs a new directory, and this is the recorded run itself"


def carry(source: str | Path, run: str | Path, *, episodes: int | None = None) -> bool:
    """Write the recorded run at ``source`` into the empty directory ``run``,
    its first ``episodes`` episodes where that is given; whether it wrote
    anything, since a directory holding this copy already is left as it
    stands. An episode whose snapshots are short of the count its row closed
    with is refused, since a missing state is not an unchanged one."""
    source, run = Path(source).resolve(), Path(run).resolve()
    if run == source:
        raise RefusedValue("the copy goes in a new directory, not the recorded run itself",
                           cli_statement=f"--into {_NEW_DIRECTORY}")
    run.mkdir(parents=True, exist_ok=True)
    if _held(run, source, episodes):
        return False
    recorded = _source_lineage(source)
    rows = recorded_rows(source, episodes)
    taken: dict[str, list[dict[str, Any]]] = {}
    for one in read_snapshots(source / run_artifacts.SNAPSHOTS):
        taken.setdefault(str(one["episode_id"]), []).append(one)
    for row in rows:
        name = str(row["episode"])
        if len(taken.get(name, ())) != int(row.get("snapshots") or 0):
            raise RefusedValue(f"{source}: conversation {name} ended with "
                               f"{counted(int(row.get('snapshots') or 0), 'snapshot')}, but "
                               f"{run_artifacts.SNAPSHOTS} has {len(taken.get(name, ()))}")
    write_jsonl(run / run_artifacts.EPISODES, rows)
    write_jsonl(run / run_artifacts.SNAPSHOTS,
                [one for row in rows for one in taken[str(row["episode"])]])
    planned = _planned(source, rows, episodes)
    write_jsonl(run / run_artifacts.PLANNED_EPISODES, planned)
    write_jsonl(run / run_artifacts.FAILED_TO_RUN, _failed(source, episodes))
    if (source / run_artifacts.PACKAGE_SNAPSHOT).is_file():
        shutil.copyfile(source / run_artifacts.PACKAGE_SNAPSHOT,
                        run / run_artifacts.PACKAGE_SNAPSHOT)
    config = dict(recorded.get("config") or {})
    read_from = (run_artifacts.EPISODES, run_artifacts.SNAPSHOTS)
    lineage.record_run(
        out_dir=run, config=config, receipt=_receipt(recorded.get("receipt") or {}, rows, planned),
        package=recorded.get("package") or {},
        episodes=[str(row["episode"]) for row in rows],
        scenarios=sorted({str(row["scenario"]) for row in rows}),
        played=recorded.get("played") or {},
        carried={"from": str(source), "run_id": recorded.get("run_id"),
                 "episodes": episodes,
                 "files": {name: sha256_file(source / name) for name in read_from},
                 **_played(recorded, rows)})
    lineage.record_artifacts(run, run_artifacts.run_files(run))
    return True


def _played(recorded: Mapping[str, Any], rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """What played the source's conversations, as the carried run's lineage records it under
    ``played`` (:func:`~evenwhen.runs.lineage.played_identity`): nothing where the source is
    itself a copy that records none."""
    played = lineage.played_identity(recorded)
    return {"played": played} if played is not None else {}


def _planned(source: Path, rows: Sequence[Mapping[str, Any]],
             episodes: int | None) -> list[dict[str, Any]]:
    """The run's planned episodes: those the recording planned, or, of part of a run, those
    taken."""
    path = source / run_artifacts.PLANNED_EPISODES
    planned = list(read_jsonl(path)) if path.is_file() else []
    numbers = {str(one.get("episode")): one.get("number") for one in planned}
    kept = (planned if episodes is None and planned else
            [{"episode": row["episode"], "scenario": row["scenario"]} for row in rows])
    return [{"schema": PLANNED_EPISODE_SCHEMA, "episode": one["episode"],
             "scenario": one["scenario"],
             "number": numbers.get(str(one["episode"])) or at + 1}
            for at, one in enumerate(kept)]


def _receipt(recorded: Mapping[str, Any], rows: Sequence[Mapping[str, Any]],
             planned: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """The carried run's receipt: what this run plans and plays, ``planned`` and ``rows``.
    A source's run summary may speak of more than its files hold, as a part of a run split off
    with its lineage does, so its counts stand only where it planned what this run plans,
    and a fault it names only of an episode this run plans. Where every episode this run
    plans is played, no deadline or unreachable agent left any unplayed."""
    plans = {str(one["episode"]) for one in planned}
    whole = recorded.get("planned") == len(planned)
    unfinished = plans - {str(row["episode"]) for row in rows}
    return {**{key: value for key, value in recorded.items()
               if unfinished or key not in ("deadline", "unreachable", "no_spans")},
            "requested": recorded.get("requested", len(planned)) if whole else len(planned),
            "planned": len(planned), "played": len(rows),
            "faults": [one for one in recorded.get("faults") or ()
                       if str(one["episode"]) in plans]}


def _failed(source: Path, episodes: int | None) -> list[dict[str, Any]]:
    """The episodes the recording says failed to run; of part of a run, none, since only what
    was taken is planned."""
    path = source / run_artifacts.FAILED_TO_RUN
    if episodes is not None or not path.is_file():
        return []
    return list(read_jsonl(path))
