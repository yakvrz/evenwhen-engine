"""What the jobs that play, judge and estimate are given to do it: the simulated user and the
simulated caller, the judge of each pass, the estimate and what a run's model calls cost, each built
for the job from what it gives; what judging a set of reports took, the budgets a run is held to,
judging from an answers file, the pages a reader labels on, the library of standards, the record of
a run's calls and the model clients, as :func:`~evenwhen.jobs.in_process.services` builds them."""
from __future__ import annotations

import contextlib
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from evenwhen.core.model_clients import ModelClients
from evenwhen.core.observer import Observer
from evenwhen.episodes.call_interface import SimulatedCaller
from evenwhen.episodes.simulated_user import SimulatedUser
from evenwhen.evaluation.estimate_interface import Estimating
from evenwhen.evaluation.judge_interface import Judging
from evenwhen.jobs.models import Judges, JudgingModels
from evenwhen.package.call_record import CallRecordOf
from evenwhen.package.library import Library


@dataclass(frozen=True)
class JudgeAsked:
    """What a job gives for the judge of one pass: the clients of its models, the settings that
    name and reach them, the models of the pass, the run it judges, how many calls it makes at
    once, whether it is a run's second pass, its model then in the judge's seat, and whether a
    model's key is needed before anything is spent or only as its first call is sent."""

    clients: ModelClients
    settings: Judges
    models: JudgingModels
    run: Path
    at_once: int
    second_pass: bool = False
    key_at_once: bool = True


#: What gives the simulated user of a written run: from the clients, the run's settings and the
#: model named to play it.
SimulatedUserOf = Callable[[ModelClients, Any, str], SimulatedUser]
#: What gives the simulated caller of a spoken run: from the clients and the run's settings.
SimulatedCallerOf = Callable[[ModelClients, Any], SimulatedCaller]
#: What gives the judge of one pass.
JudgeOf = Callable[[JudgeAsked], Judging]
#: What gives the estimate of the run at its second argument, measured by the package's runs
#: recorded beneath the first, None for none.
EstimatesOf = Callable[[Path | None, Path], Estimating]


class Grants(Protocol):
    """What holds a paid command to a grant, before its first call and as it settles."""

    def settling(self, observer: Observer) -> contextlib.AbstractContextManager[None]: ...

    def gate(self, *, grant_path: str | None, out_dir: str | Path,
             estimate_report: Mapping[str, Any], what: str, observer: Observer,
             afresh: Callable[[], None] | None = None, standing: str | None = None) -> Any: ...

    def close(self, reservation: Any, observer: Observer) -> None: ...

    def standing_of(self, grant_path: str | None, out_dir: str | Path,
                    estimate_report: Mapping[str, Any], *, what: str,
                    afresh: bool) -> tuple[dict[str, Any], str] | None: ...

    def bring_onto_the_bill(self, grant_path: str | None, out_dir: str | Path) -> None: ...


@dataclass(frozen=True)
class Services:
    """The simulated user, the judge and the estimate a job asks, what a run's model calls cost,
    and the rest the module names. ``library`` is the library of standards a command reaches while
    it runs (:func:`~evenwhen.package.library.used`), ``call_record`` the record of a run's calls
    (:func:`~evenwhen.package.call_record.used`), and ``clients`` gives the model clients a
    command calls through, from how many times each call is sent."""

    simulated_user: SimulatedUserOf
    judge: JudgeOf
    estimates: EstimatesOf
    model_cost: Callable[[Path], Mapping[str, Any]]
    simulated_caller: SimulatedCallerOf
    grants: Grants
    library: Library
    call_record: CallRecordOf
    clients: Callable[[Callable[[], int]], ModelClients]
