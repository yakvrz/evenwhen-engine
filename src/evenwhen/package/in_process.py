"""A package's own Python run in the engine's own process: the host a package is loaded into by
default (`package/host.py`), and what serves the operations of a child process too
(`package/child.py`).

The host holds the package's functions as its load imported them (:class:`Code`). It alone, of
the hosts, also serves ``agent.py``'s ``reply`` and ``environment.py``'s ``create_account``,
``snapshot`` and ``delete_account`` (:class:`Environment`), which a package with no registration
reaches its agent and its systems by.
"""
from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from functools import partial
from pathlib import Path
from typing import Any

from evenwhen.authoring.scenario import Brief, Scenario, briefed
from evenwhen.authoring.words import Metric, Requirement
from evenwhen.core.json_contracts import strict_json_loads
from evenwhen.package.fetched_readings import FetchedReadings, ReadingsOf, readings_in
from evenwhen.package.host import CodeFaulted, Reading
from evenwhen.package.loaded import (
    Package,
    StepFailed,
    allowed_at_the_start,
    carried,
    package_from_json,
)
from evenwhen.package.recorded import Recorded, as_recorded
from evenwhen.package.running import fault_of, metric_value, run_of, succeeded_on


@dataclass(frozen=True)
class Code:
    """A package's own Python, as its load imported it: its requirements, its own and those it
    adopts; its scenarios; its quality metrics; ``TOOLS``, each tool with its
    ``succeeded_when``; ``agent.py``'s ``reply``, None where it declares none; and
    ``environment.py``'s ``create_account``, ``snapshot`` and ``delete_account``, None where the
    package has a registration, and ``delete_account`` where it declares none."""

    requirements: tuple[Requirement, ...] = ()
    scenarios: tuple[Scenario, ...] = ()
    metrics: tuple[Metric, ...] = ()
    tools: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    reply: Callable[..., Any] | None = None
    create_account: Callable[..., Any] | None = None
    reader: Callable[[Any], Any] | None = None
    remover: Callable[[Any], Any] | None = None


#: The function of ``environment.py`` that removes an account.
DELETE_ACCOUNT = "delete_account"


@dataclass(frozen=True)
class Environment:
    """``environment.py``, loaded: ``create_account``, ``snapshot``, the
    records at the start checked against ``RECORDS``, and ``delete_account``, ``remover``, None
    where it declares none."""

    create_account: Callable[..., Any]
    reader: Callable[[Any], Any]
    records: Mapping[str, Any]
    remover: Callable[[Any], Any] | None = None

    @property
    def removed_by(self) -> str | None:
        """What removes an account, as a message names it; None where nothing does."""
        return None if self.remover is None else DELETE_ACCOUNT

    def account(self, session_id: str, seed: int, scenario: Any) -> Any:
        """A fresh account, which ``create_account`` makes for one attempt at an
        episode of ``scenario``, under its session id and the episode's seed: a
        value JSON carries (:func:`~evenwhen.package.loaded.carried`)."""
        try:
            account = self.create_account(session_id, seed)
        except Exception as error:
            raise StepFailed(f"create_account raised {type(error).__name__}: {error}") \
                from error
        carried(account, "create_account returned")
        return account

    def snapshot(self, account: Any, session_id: str) -> dict[str, Any]:
        """The records ``snapshot`` reads from ``account``, as JSON carries
        them, checked against ``RECORDS``: the records at the start, which the
        package set up before the agent acted."""
        return allowed_at_the_start(self.read(account, session_id), self.records,
                                    "snapshot returned")

    def read(self, account: Any, session_id: str) -> dict[str, Any]:
        """The records ``snapshot`` reads from ``account``, as JSON carries
        them, whatever ``RECORDS`` allows: the records after the agent acted,
        which hold what it did, in whatever shape it left them."""
        try:
            state = self.reader(account)
        except Exception as error:
            raise StepFailed(f"snapshot raised {type(error).__name__}: {error}") from error
        try:
            state = strict_json_loads(json.dumps(state, allow_nan=False))
        except (TypeError, ValueError) as error:
            raise StepFailed(f"snapshot returned values JSON can't represent: {error}") from error
        if not isinstance(state, dict):
            raise StepFailed(f"snapshot returned {type(state).__name__}, and the records must be "
                             "an object")
        return state

    def tear_down(self, account: Any, session_id: str) -> None:
        """Remove ``account`` with ``delete_account``, where the package declares it; a run
        leaves the account in the operator's systems otherwise."""
        if self.remover is None:
            return
        try:
            self.remover(account)
        except Exception as error:
            raise StepFailed(f"{DELETE_ACCOUNT} raised {type(error).__name__}: {error}") \
                from error


class InProcess:
    """The host that runs ``code``, a package's Python, in this process, the package's
    ``RECORDS`` being ``records`` and the silence that ends an utterance of its spoken episodes
    ``turn_silence``. What a rule's code reads from a call's recording comes from
    ``readings_of``, the record of calls the command reaches by default, the first time it is
    read (`package/fetched_readings.py`)."""

    def __init__(self, code: Code, records: Mapping[str, Any], turn_silence: float | None,
                 readings_of: ReadingsOf = readings_in) -> None:
        self.code = code
        self.records = records
        self.turn_silence = turn_silence
        self.readings_of = readings_of
        self._requirements = {one.name: one for one in code.requirements}
        self._scenarios = {one.name: one for one in code.scenarios}
        #: ``agent.py``'s ``reply``, called here; None where it declares none.
        self.reply: Callable[..., Any] | None = None if code.reply is None else self._reply

    def read(self, conversation: Mapping[str, Any], rules: Sequence[str]) -> Reading:
        """Each of ``rules`` and every metric run on ``conversation``, and whether each of its
        calls succeeded (:meth:`~evenwhen.package.host.PackageHost.read`)."""
        recorded = self._recorded(conversation)
        runs = {name: run_of(self._requirements[name], recorded) for name in rules}
        metrics = {one.name: metric_value(one, recorded) for one in self.code.metrics}
        return Reading(runs, metrics, succeeded_on(recorded))

    def set_up(self, scenario: str, account: Any, names: tuple[str, str],
               manners: Sequence[str], speaks: bool) -> tuple[Brief, Any]:
        """The scenario's body run on ``account``, which it changes in place
        (:meth:`~evenwhen.package.host.PackageHost.set_up`)."""
        try:
            brief = briefed(self._scenarios[scenario], account, names, manners, speaks)
        except Exception as error:
            raise CodeFaulted(fault_of(scenario, error)) from error
        return brief, account

    @property
    def environment(self) -> Environment | None:
        """``environment.py``'s ``create_account``, ``snapshot`` and ``delete_account``; None
        where the package has a registration."""
        if self.code.create_account is None or self.code.reader is None:
            return None
        return Environment(create_account=self.code.create_account, reader=self.code.reader,
                           records=self.records, remover=self.code.remover)

    def _reply(self, messages: Sequence[Mapping[str, str]], session_id: str, account: Any,
               traceparent: str) -> Any:
        assert self.code.reply is not None
        return self.code.reply(messages, session_id, account, traceparent)

    def _recorded(self, conversation: Mapping[str, Any]) -> Recorded:
        """``conversation`` as the package's code reads it, each tool with its
        ``succeeded_when``; a call of a run with what is read from its recording, fetched when
        first read."""
        if "row" in conversation:
            run, row = conversation["run"], conversation["row"]
            recorded = as_recorded(row, conversation["snapshots"], self.code.tools,
                                   self.records, run=None if run is None else Path(run),
                                   turn_silence=self.turn_silence)
            if row.get("speech") and run is not None:
                recorded.readings = FetchedReadings(partial(
                    self.readings_of, Path(run), row["speech"], recorded.turn_silence,
                    recorded.cut_off))
            return recorded
        return Recorded(conversation["turns"], conversation["snapshots"], self.code.tools,
                        self.records, ended=conversation["ended"])


def hosted(package: Package, code: Code) -> Package:
    """``package``, read back as JSON carries it (:meth:`~evenwhen.package.loaded.Package.as_json`),
    so it holds what a child process would give, with ``code`` run in this process as its
    host."""
    held = package_from_json(package.as_json())
    return replace(held, host=InProcess(code, held.records, held.turn_silence))
