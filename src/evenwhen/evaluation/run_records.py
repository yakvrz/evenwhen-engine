"""Where the engine keeps its record of each run: the record of every model call the judge made
on it, the replies saved for its prompts, the prompts still unanswered and the projection of each
pass that completed. A run is named by its identifier, and each implementation finds its record
of the run here: in the run's own folder (:meth:`RunRecords.beside`).
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from evenwhen.core.contracts import LINEAGE_FILE
from evenwhen.core.data import read_json_object_or_none
from evenwhen.core.refusal import RefusedValue
from evenwhen.package.call_record import calls_run


@dataclass(frozen=True)
class RunRecords:
    """Each run's record: in the folder of the run ``run`` and in those of the runs it was
    carried from."""

    run: Path

    @classmethod
    def beside(cls, run: Path) -> RunRecords:
        """The record of the run at ``run`` kept in its own folder, and that of the run it was
        carried from in that run's folder."""
        return cls(run=run)

    def of(self, run: str) -> Path:
        """The folder the record of the run of identifier ``run`` is kept in; beside a run whose
        lineage gives it no identifier, ``""`` names it."""
        if not run and run_id_of(self.run) is None:
            # A run that records no identifier is named by none, and its record is its folder.
            return self.run
        chain = _carried_chain(self.run)
        for folder in chain:
            if run_id_of(folder) == run:
                return folder
        for folder in chain:
            # A carry once copied its source's recordings into the run it wrote.
            held = read_json_object_or_none(folder / LINEAGE_FILE) or {}
            if (held.get("carried") or {}).get("run_id") == run:
                return folder
        raise RefusedValue(f"no record is kept of run {run} beside {self.run}")


    def calls_of(self, run: str) -> Path:
        """The folder the recordings of the calls of the run of identifier ``run`` are kept in:
        that of its record; or, beside a run carried from another, which plays no call, that of
        the record of its source's calls (:func:`~evenwhen.package.call_record.calls_run`)."""
        folder = self.of(run)
        calls = calls_run(folder)
        return folder if calls in (run, "") else self.of(calls)


def _carried_chain(run: Path) -> list[Path]:
    """``run``, the run it was carried from, the run that was carried from, and so on, while
    each is there."""
    chain = [run]
    while (source := _source_of(chain[-1])) is not None and source not in chain:
        chain.append(source)
    return chain


def _source_of(run: Path) -> Path | None:
    """The run ``run`` was carried from, as its lineage of whatever schema says, where it is
    still there."""
    carried = (read_json_object_or_none(run / LINEAGE_FILE) or {}).get("carried") or {}
    source = Path(str(carried.get("from") or ""))
    return source if carried.get("from") and source.is_dir() else None


def run_id_of(run: Path) -> str | None:
    """The identifier the lineage of the run at ``run`` gives it, whatever its schema; None
    where it gives none."""
    held = read_json_object_or_none(run / LINEAGE_FILE) or {}
    return str(held["run_id"]) if held.get("run_id") else None
