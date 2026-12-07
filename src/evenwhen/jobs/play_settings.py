"""What a run is played and judged under, as a caller names it, and what playing it comes to."""
from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from evenwhen.authoring.reply import Variables
from evenwhen.core.model_clients import DEFAULT_VOICE, ModelClients
from evenwhen.core.observer import Observer
from evenwhen.core.pricing import Rates
from evenwhen.core.refusal import Refusal
from evenwhen.core.unfinished import Unfinished
from evenwhen.episodes.deadline import Deadline
from evenwhen.episodes.receiver import DEFAULT_WAIT_SECONDS, SpanReceiver
from evenwhen.episodes.settings import DEFAULT_MAX_CALL_SECONDS, default_counterpart_attempts
from evenwhen.evaluation.judging import JUDGED_AT_ONCE
from evenwhen.evaluation.package_records import PackageRecords
from evenwhen.jobs.models import (
    DEFAULT_API_BASE_URL,
    DEFAULT_API_KEY_ENV,
    DEFAULT_COUNTERPART_REASONING_EFFORT,
    DEFAULT_MODEL,
    DEFAULT_TRANSCRIBER_MODEL,
    Judges,
)
from evenwhen.jobs.services import Grants, Services
from evenwhen.package.loader import DEFAULT_LOADING, PackageLoading

#: The turns a text conversation may take, the conversations played at once, and the tokens a
#: simulated user's turn may take, where a run names none.
DEFAULT_MAX_TURNS = 32
DEFAULT_MAX_PARALLELISM = 24
DEFAULT_COUNTERPART_MAX_TOKENS = 700
DEFAULT_COUNTERPART_TIMEOUT_SECONDS = 120


@dataclass(frozen=True)
class PlaySettings(Judges):
    """What a run is played and judged under: the package it plays, by its directory, None for
    the one a run resumed played; the scenarios it plays, None for every one, and how many times
    each; the agent's version and the origin it is reached at, None for the one its registration
    gives; the mutant it is declared to be, and the rules that mutant breaks; the simulated user's
    model and how it is reached and called, ``counterpart_by_default`` where none is named;
    whether it plays spoken conversations, its transcriber and its voice; its limits; how long
    it waits for a conversation's spans, and whether it plays on where none came; whether it
    judges, resumes a run that stopped, or replaces what stands in its directory; whether a run
    resumed with nothing left to play and not judged is judged, ``finish``, where the command line
    says how to judge it instead; whether a run
    resumed may call its models at other addresses than it recorded, ``moved_routes``, each
    route still speaking the dialect it recorded, where the command line holds a resume to the
    addresses too; and how many times the simulated user's model is asked for one turn, asked
    as each turn begins.

    ``chosen`` names the settings the caller chose; a run resumed takes every other one from the
    run's lineage. ``unchosen_route`` is a route the simulated user of a text run is refused at
    unless its route is chosen, None for none."""

    package: str | None = None
    scenarios: Sequence[str] | None = None
    per_scenario: int = 1
    agent_version: str | None = None
    origin: str | None = None
    mutant_of: str | None = None
    breaks: Sequence[str] | None = None
    counterpart_model: str | None = None
    counterpart_api_key_env: str = DEFAULT_API_KEY_ENV
    counterpart_api_base_url: str = DEFAULT_API_BASE_URL
    counterpart_route_dialect: str | None = None
    counterpart_temperature: float | None = None
    counterpart_max_tokens: int = DEFAULT_COUNTERPART_MAX_TOKENS
    counterpart_reasoning_effort: str = DEFAULT_COUNTERPART_REASONING_EFFORT
    counterpart_timeout_seconds: float = DEFAULT_COUNTERPART_TIMEOUT_SECONDS
    counterpart_by_default: str = DEFAULT_MODEL
    spoken: bool = False
    transcriber_model: str = DEFAULT_TRANSCRIBER_MODEL
    transcriber_api_key_env: str = DEFAULT_API_KEY_ENV
    transcriber_api_base_url: str = DEFAULT_API_BASE_URL
    voice: str = DEFAULT_VOICE
    max_call_seconds: float = DEFAULT_MAX_CALL_SECONDS
    max_turns: int = DEFAULT_MAX_TURNS
    max_parallelism: int = DEFAULT_MAX_PARALLELISM
    judging_max_parallelism: int = JUDGED_AT_ONCE
    spans_wait_seconds: float = DEFAULT_WAIT_SECONDS
    allow_no_spans: bool = False
    no_judge: bool = False
    resume: bool = False
    finish: bool = False
    moved_routes: bool = False
    force: bool = False
    chosen: frozenset[str] = frozenset()
    unchosen_route: str | None = None
    counterpart_attempts: Callable[[], int] = default_counterpart_attempts


@dataclass(frozen=True)
class RunControls:
    """What a caller holds a run to as it is played and judged, or judged again: the most the
    job may be charged, in dollars, what it adds to the customer's price of the run
    (:func:`~evenwhen.core.pricing.charged_by_the_pass`), None for no limit; and the rate card it
    is charged at, None for the one the run records, or for a new run the default card; and what
    is called with the run's directory, the run's lock held, each time the directory holds a run
    that can be finished from it: once its conversations are recorded, before they are judged,
    and once the job is over, however it ended. A job whose fee can come to more than its
    limit is refused before any model is called, and one whose next charge would take it over
    the limit stops before it, to be resumed (`core/price_limit.py`)."""

    price_limit_usd: float | None = None
    rates: Rates | None = None
    checkpoint: Callable[[Path], None] | None = None

    def __post_init__(self) -> None:
        limit = self.price_limit_usd
        if limit is not None and not (isinstance(limit, int | float) and math.isfinite(limit)
                                      and limit >= 0):
            raise Refusal(f"a price limit is a finite number of dollars, 0 or more, not {limit!r}")


@dataclass(frozen=True)
class PlayRequest:
    """A run to play and judge: its settings; its directory; where the package's records are
    kept, the table of readings its judging appends its answers to among them, given the
    package's directory; the folder of recorded runs its estimate learns from, None for none;
    the value of each variable the package names, its agent's address and its credentials,
    None where there is none; the grant it is played under, None
    for none; the clients of every model it calls; where it says what it does; what starts the
    receiver of the agent's spans, given how long it waits for a conversation's spans; its
    deadline; whether it only says what it would cost; how the package is loaded
    (:class:`~evenwhen.package.loader.PackageLoading`); what the caller holds it to; and what
    the caller supplies of Evenwhen's side (:class:`~evenwhen.jobs.services.Services`)."""

    settings: PlaySettings
    run_dir: Path
    records: Callable[[str], PackageRecords]
    recorded_runs: Path | None
    variables: Variables
    grant: str | None
    clients: ModelClients
    observer: Observer
    spans: Callable[[float], SpanReceiver]
    deadline: Deadline
    estimate_only: bool = False
    loading: PackageLoading = DEFAULT_LOADING
    controls: RunControls = RunControls()
    services: Services = field(kw_only=True)

    @property
    def grants(self) -> Grants:
        """The grants it is held to (:meth:`~evenwhen.jobs.services.Services.grants_for`)."""
        return self.services.grants_for(self.grant)


@dataclass(frozen=True)
class PlayResult:
    """What a run came to: its directory; its estimate, and where its grant stands for it,
    where only that was asked; its summary, where it played; whether it stopped short or
    measured nothing; and what this job is charged, in dollars, as its report and its second
    pass's state it under ``charged`` (:func:`~evenwhen.core.pricing.charged_by_the_pass`),
    nothing where it wrote no report; the report files it wrote, by their paths, its second
    pass's among them, none where it wrote none; and, where it stopped short of its report and
    can be finished from its files, what stopped it and how it is finished, None where it didn't
    stop short or can't be finished."""

    run_dir: Path
    estimate: Mapping[str, Any] | None = None
    standing: tuple[Mapping[str, Any], str] | None = None
    summary: Mapping[str, Any] | None = field(default=None)
    failed: bool = False
    charged_usd: float = 0.0
    reports: tuple[Path, ...] = ()
    unfinished: Unfinished | None = None


class NoAgentVersion(Refusal):
    """A run that names no version of the agent it plays: the run records which one it
    played."""

    def __init__(self) -> None:
        super().__init__("the run names no version of the agent: it records which version of "
                         "the agent it played against",
                         "pass --agent-version <name>: the run records which version of the "
                         "agent it played against", cli_statement="")
