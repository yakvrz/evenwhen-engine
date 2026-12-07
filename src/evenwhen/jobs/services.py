"""What Evenwhen's side gives the jobs that play, judge and estimate, as the job's caller
supplies it: the simulated user, the judge of each pass, the estimate and what a run's model
calls cost, each built for the job from what it gives; and, where the caller holds them, the
simulated caller of a spoken run, what judging a set of reports took, the grants a run is held
to, judging from an answers file, the pages a reader labels on and the rate card a caller that
charges by use charges a run at; and how the caller's command line spells a command the engine
tells its operator to run; and the library of standards. The product's client supplies the first
four, the rate card and the library through Evenwhen's service, and its own command line; the lab
supplies every other one, built in the engine's process (`jobs/in_process.py`)."""
from __future__ import annotations

import contextlib
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from evenwhen.core.command_line import Spelling
from evenwhen.core.model_clients import ModelClients
from evenwhen.core.observer import Observer
from evenwhen.core.pricing import Rates
from evenwhen.core.refusal import Refusal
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


class NoGrants:
    """The grants of a caller that holds none: a command names no grant, so nothing is gated,
    reserved or settled."""

    @staticmethod
    @contextlib.contextmanager
    def settling(observer: Observer) -> Iterator[None]:
        yield

    @staticmethod
    def gate(**_: Any) -> None:
        return None

    @staticmethod
    def close(reservation: Any, observer: Observer) -> None:
        return None

    @staticmethod
    def standing_of(*_: Any, **__: Any) -> None:
        return None

    @staticmethod
    def bring_onto_the_bill(grant_path: str | None, out_dir: str | Path) -> None:
        return None


@dataclass(frozen=True)
class Services:
    """The simulated user, the judge and the estimate a job asks, and what a run's model calls
    cost; and the simulated caller of a spoken run, what judging a set of reports took, the
    grants a run is held to, judging from an answers file and the pages a reader labels on, each
    None where the caller holds none.

    ``rate_card`` gives the rate card a caller that charges by use charges a new run at, None
    for a caller that does not: then what a command prints and records of an estimate is the
    run's price at that card, never what Evenwhen's model calls cost
    (:func:`~evenwhen.runs.withheld.estimate_as_charged`). ``charged`` gives, for a run of that
    caller, by its identifier, what the caller charged each of its conversations for its play
    and in each judging pass, its fee and its models' cost apart
    (:class:`~evenwhen.evaluation.judging.Charged`), which a report states; None for a caller
    that does not charge.

    ``command_line`` spells a command the engine words in its own options as the caller's
    command line takes it (:mod:`evenwhen.core.command_line`), None for a caller whose command
    line is the engine's. ``library`` is the library of standards a command reaches while it runs
    (:func:`~evenwhen.package.library.used`), and ``call_record`` the record of a run's calls
    (:func:`~evenwhen.package.call_record.used`), each None for a caller that supplies
    none. ``clients`` gives the model clients a command calls through, from how many times each
    call is sent; None for a caller whose commands call through the engine's own
    (:class:`~evenwhen.jobs.direct_clients.DirectClients`)."""

    simulated_user: SimulatedUserOf
    judge: JudgeOf
    estimates: EstimatesOf
    model_cost: Callable[[Path], Mapping[str, Any]]
    simulated_caller: SimulatedCallerOf | None = None
    judging_cost: Callable[[Sequence[tuple[Path, Mapping[str, Any]]]],
                           Mapping[str, Any] | None] | None = None
    grants: Grants | None = None
    answers: Callable[..., Any] | None = None
    reading_pages: Callable[..., Mapping[str, Any]] | None = None
    rate_card: Callable[[], Rates] | None = None
    charged: Callable[[str], Sequence[Mapping[str, Any]]] | None = None
    command_line: Spelling | None = None
    library: Library | None = None
    call_record: CallRecordOf | None = None
    clients: Callable[[Callable[[], int]], ModelClients] | None = None

    def grants_for(self, grant: str | None) -> Grants:
        """The grants a command naming ``grant`` is held to; refused where it names one and the
        caller holds no grants."""
        if self.grants is not None:
            return self.grants
        if grant:
            raise Refusal(f"a budget is named ({grant}), but this install holds no budgets",
                          ": drop --budget. Evenwhen's service holds the run to its ceiling")
        return NoGrants()
