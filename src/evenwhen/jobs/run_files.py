"""The run a job works on: its lock, where it is kept, a pass that stopped while publishing its
files, finished, the audit a job that reads a run's evidence starts from, and the report files
a judging wrote."""
from __future__ import annotations

import contextlib
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

from evenwhen.core.data import locked
from evenwhen.core.observer import Observer
from evenwhen.core.refusal import Refusal, RefusedValue
from evenwhen.core.report_format import counted
from evenwhen.runs import artifacts as run_artifacts
from evenwhen.runs import code_revision_text, lineage, verification


def say_where_the_run_is_kept(run: str | Path, observer: Observer) -> None:
    """Warn where the run is kept inside a linked git worktree, which removing the worktree
    deletes it with."""
    warning = code_revision_text.worktree_warning(run)
    if warning is not None:
        observer.status(f"warning: {warning}.", quotes=False)


@contextlib.contextmanager
def holding_the_run(run: Path) -> Iterator[None]:
    """Hold the run's lock for the block, as playing and judging do: one of them works on a run
    at a time, and another is refused at once."""
    lock = run / run_artifacts.RUN_LOCK
    with contextlib.ExitStack() as held:
        try:
            held.enter_context(locked(lock, wait=False))
        except BlockingIOError:
            held_by = (f"holding {lock}. Only one can work on a run at a time, and a process "
                       "that still holds the lock, such as a child process of the agent, keeps "
                       "it locked until it ends")
            raise Refusal(f"{run} is locked: another run or judging is working on it, {held_by}",
                          cli_statement=f"{run} is locked: another `run` or `judge` is working "
                          f"on it, {held_by}") from None
        yield


def say_where_publishing_was_finished(run: Path, observer: Observer, *,
                                      held: bool = False) -> None:
    """Finish publishing a pass the run recorded and that stopped part way, and say so; ``held``
    says the caller holds the run's lock. Raises as
    :func:`~evenwhen.runs.lineage.finish_publishing` does."""
    finished = lineage.finish_publishing(run, held=held)
    if finished:
        observer.status(f"note: the last pass over {run} stopped while publishing its files. Its "
                        f"{counted(len(finished), 'file')} are now in place, as it recorded them",
                        quotes=False)


def audited(run: Path, doing: str = "recheck") -> dict[str, Any]:
    """The audit ``verify`` makes of ``run``, where it verifies; refused
    otherwise, and where a pass is working on the run or the last one
    stopped while it was publishing. ``doing`` is the command's verb, as a
    refusal names what waits on the run."""
    if lineage.pass_working_on(run):
        raise RefusedValue(f"a pass is working on {run} and holds its {run_artifacts.RUN_LOCK}: "
                           f"{doing} the run after it finishes")
    if lineage.unfinished_publishing(run):
        raise RefusedValue(f"the last pass over {run} stopped while publishing, so its files are "
                           "not all in place",
                           f": `evenwhen verify {run}` finishes it and audits the run",
                           cli_statement=f"the last pass over {run} stopped while publishing")
    audit = verification.verify_run(run)
    if audit is None:
        raise RefusedValue(f"no {run_artifacts.LINEAGE} at {run / run_artifacts.LINEAGE}: no run "
                           f"was made here, so there's nothing to {doing}")
    if audit["lineage"] != verification.VERIFIED:
        counts = audit["counts"]
        raise RefusedValue(
            f"the files of {run} don't match its lineage ({audit['lineage']}: {counts['mismatch']} "
            f"mismatched and {counts['unverifiable']} unverifiable of {counts['artifacts']}), so "
            "nothing in it can be trusted", f". `evenwhen verify {run}` lists them")
    return audit


def reports_written(run: Path, result: Mapping[str, Any],
                    second_pass: Mapping[str, Any] | None = None) -> tuple[Path, ...]:
    """The report files a judging of the run at ``run`` wrote, by their paths: the report and its
    rendering ``result`` names, and the report of its ``second_pass`` with its rendering, where
    it wrote one; none where it wrote no report."""
    written = result.get("artifacts") or {}
    names = [written[key] for key in ("report", "rendered") if written.get(key)]
    if second_pass is not None and second_pass.get("report"):
        names += [second_pass["report"], Path(second_pass["report"]).with_suffix(".md").name]
    return tuple(run / name for name in names if (run / name).is_file())
