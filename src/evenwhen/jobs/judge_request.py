"""What a judging of a run already played is asked and what it comes to (`jobs/judge_again.py`)."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from evenwhen.core.model_clients import ModelClients
from evenwhen.core.observer import Observer
from evenwhen.core.unfinished import Unfinished
from evenwhen.episodes.deadline import Deadline
from evenwhen.evaluation.judging import JUDGED_AT_ONCE
from evenwhen.jobs.models import Judges
from evenwhen.jobs.services import Services
from evenwhen.package.loader import DEFAULT_LOADING, PackageLoading


@dataclass(frozen=True)
class JudgeSettings(Judges):
    """What a run is judged under: the package, by its directory; the rules it judges, None for
    every one; how many calls it makes at a time; and ``chosen``, the settings the caller chose,
    by name: a judging model left unnamed is taken from the run, with its effort where that isn't
    chosen (:func:`~evenwhen.jobs.judged_with.as_the_run_was_judged`)."""

    package: str = ""
    requirements: Sequence[str] | None = None
    max_parallelism: int = JUDGED_AT_ONCE
    chosen: frozenset[str] = frozenset()


@dataclass(frozen=True)
class JudgeRequest:
    """A run to judge: its settings; the run's directory; the directory it is carried into to be
    judged there, None to judge it where it is; the folder of recorded runs its estimate learns
    from, None for none; the clients of every model it calls; where it says what it does; its
    deadline; whether it only says what it would cost; the most it may spend, None where it only
    estimates; how the package is loaded (:class:`~evenwhen.package.loader.PackageLoading`); and
    the services it uses (:class:`~evenwhen.jobs.services.Services`)."""

    settings: JudgeSettings
    run_dir: Path
    into: Path | None
    recorded_runs: Path | None
    clients: ModelClients
    observer: Observer
    deadline: Deadline
    estimate_only: bool = False
    max_cost: float | None = None
    loading: PackageLoading = DEFAULT_LOADING
    services: Services = field(kw_only=True)


@dataclass(frozen=True)
class JudgeResult:
    """What a judging came to: the run it judged; its estimate, where only that was asked;
    whether it stopped short; the report files it wrote, by their paths, its second pass's among
    them, none where it wrote none; and, where it stopped short of its report, what stopped it
    and that judging the run again finishes it, None where it didn't stop short. A reader of the
    run is shown its report as :func:`~evenwhen.runs.discovery.report_to_show` says."""

    run_dir: Path
    estimate: Mapping[str, Any] | None = None
    failed: bool = False
    reports: tuple[Path, ...] = ()
    unfinished: Unfinished | None = None
