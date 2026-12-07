"""A run's files read again and compared with the hashes its lineage records, after a pass that
stopped while publishing them is finished."""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from evenwhen.core.observer import Observer
from evenwhen.core.refusal import Refusal
from evenwhen.core.report_format import counted
from evenwhen.jobs.run_files import say_where_publishing_was_finished
from evenwhen.runs import artifacts as run_artifacts
from evenwhen.runs import lineage, verification
from evenwhen.runs.lineage_text import the_lineage_line


class RunBusy(Refusal):
    """A run another process is working on, whose files are recorded when it ends."""


class NoRun(Refusal):
    """A directory no run was made in."""


@dataclass(frozen=True)
class VerifyRequest:
    """The run to verify, by its directory."""

    run: str
    observer: Observer


@dataclass(frozen=True)
class Verified:
    """The run's audit (:func:`~evenwhen.runs.verification.verify_run`), and the line saying how
    far its lineage verifies."""

    verdict: Mapping[str, Any]
    line: str


def verify(request: VerifyRequest) -> Verified:
    """Verify the run: where a pass is working on it, refuse with :class:`RunBusy`, since what it
    writes is recorded as it ends; where the last pass stopped while it was publishing, finish
    it, or, where the run can't be written, say which command finishes it; then audit it. A run
    with nothing to finish is only read. A directory with no lineage raises :class:`NoRun`."""
    run = Path(request.run)
    working = (f"verify: a pass is working on {run} and has its {run_artifacts.RUN_LOCK}. Its "
               "files are recorded when it ends, so verify the run after that")
    if lineage.pass_working_on(run):
        raise RunBusy(working)
    try:
        say_where_publishing_was_finished(run, request.observer)
    except BlockingIOError:
        raise RunBusy(working) from None
    except PermissionError:
        pending = lineage.unfinished_publishing(run)
        request.observer.status(
            f"verify: the last pass over {run} stopped while publishing its files, leaving "
            f"{counted(len(pending), 'file')} staged and not in place. This command can't write "
            "to the run to finish it", quotes=False,
            advice=f". `evenwhen verify {run}`, run by someone who can, finishes it")
    verdict = verification.verify_run(request.run)
    if verdict is None:
        raise NoRun(f"no {run_artifacts.LINEAGE} at {run / run_artifacts.LINEAGE}: no run was "
                    "made here, so there's nothing to check")
    return Verified(verdict, the_lineage_line(verdict["lineage"], verdict["counts"]))
