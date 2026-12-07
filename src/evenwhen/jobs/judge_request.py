"""What a judging of a run already played is asked and what it comes to, and the selection and
the answerer it names (`jobs/judge_again.py`, `jobs/judge_from_answers.py`)."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from evenwhen.core.model_clients import ModelClients
from evenwhen.core.observer import Observer
from evenwhen.core.refusal import RefusedValue
from evenwhen.core.unfinished import Unfinished
from evenwhen.episodes.deadline import Deadline
from evenwhen.evaluation import selections
from evenwhen.evaluation.judge_names import ANSWERED_BY
from evenwhen.evaluation.judging import JUDGED_AT_ONCE
from evenwhen.evaluation.package_records import PackageRecords
from evenwhen.jobs.models import Judges
from evenwhen.jobs.services import Grants, Services
from evenwhen.package.loader import DEFAULT_LOADING, PackageLoading


@dataclass(frozen=True)
class JudgeSettings(Judges):
    """What a run is judged under: the package, by its directory; the rules it judges, None for
    every one, or the sample it asks, by its id; where a recorded run is carried to be judged,
    how many of its conversations, and the mutant its agent is declared to be; the answers file
    that answers in place of a model, whether it is only checked, and who answered it; and how
    many calls it makes at a time; and ``chosen``, the settings the caller chose, by name: a
    judging model left unnamed is taken from the run, with its effort where that isn't chosen
    (:func:`~evenwhen.jobs.judged_with.as_the_run_was_judged`)."""

    package: str = ""
    requirements: Sequence[str] | None = None
    selection: str | None = None
    episodes: int | None = None
    mutant_of: str | None = None
    breaks: Sequence[str] | None = None
    answers: str | None = None
    lint: bool = False
    answered_by: str | None = None
    max_parallelism: int = JUDGED_AT_ONCE
    chosen: frozenset[str] = frozenset()


@dataclass(frozen=True)
class JudgeRequest:
    """A run to judge: its settings; the run's directory; the directory it is carried into to be
    judged there, None to judge it where it is; where the package's records are kept, the table
    of readings its answers go to among them; the folder of recorded runs its estimate learns
    from, None for none; the grant it is judged under, None for none; the clients of every model
    it calls; where it says what it does; its deadline; whether it only says what it would
    cost; how the package is loaded (:class:`~evenwhen.package.loader.PackageLoading`); and
    the services it uses (:class:`~evenwhen.jobs.services.Services`)."""

    settings: JudgeSettings
    run_dir: Path
    into: Path | None
    records: PackageRecords
    recorded_runs: Path | None
    grant: str | None
    clients: ModelClients
    observer: Observer
    deadline: Deadline
    estimate_only: bool = False
    loading: PackageLoading = DEFAULT_LOADING
    services: Services = field(kw_only=True)

    @property
    def grants(self) -> Grants:
        """The budgets it is held to (:attr:`~evenwhen.jobs.services.Services.grants`)."""
        return self.services.grants


@dataclass(frozen=True)
class JudgeResult:
    """What a judging came to: the run it judged; its estimate, and where its grant stands for
    it, where only that was asked; whether prompts of an answers file are pending; whether it
    stopped short or its answers file would be refused; the report files it wrote, by their paths,
    its second pass's among them, none where it wrote none; and, where it stopped short of its
    report, what stopped it and that judging the run again finishes it, None where it didn't stop
    short. A reader of the run is shown its report as
    :func:`~evenwhen.runs.discovery.report_to_show` says."""

    run_dir: Path
    estimate: Mapping[str, Any] | None = None
    standing: tuple[Mapping[str, Any], str] | None = None
    pending: bool = False
    failed: bool = False
    reports: tuple[Path, ...] = ()
    unfinished: Unfinished | None = None


def selection_named(request: JudgeRequest) -> dict[str, Any] | None:
    """The selection the sample names, recorded beside the table; refused where none of that id
    is. None where it names none."""
    sample = request.settings.selection
    if sample is None:
        return None
    held = selections.read_selections(request.records.readings).get(sample)
    if held is None:
        raise RefusedValue(f"no sample {sample!r} is recorded beside {request.records.readings}",
                           ": `evenwhen label` chooses and records one, and prints its ID")
    return held



def answered_by(settings: JudgeSettings) -> str:
    """Who answers the pages of a pass from the answers file."""
    return settings.answered_by or ANSWERED_BY
