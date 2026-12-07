"""Where a package's own Python runs, and the data that crosses to and from it.

A loaded package is plain data (:class:`~evenwhen.package.loaded.Package`) and a handle on its
host, which runs the package's Python. Three operations cross between them:

1. **Loading**: the package's directory in; the package as plain data out, with what its dry run
   found, or the reasons the load refuses it (:func:`~evenwhen.package.loader.load`).
2. **Reading one conversation** (:meth:`PackageHost.read`): the conversation, as a run's row and
   its snapshots, where its recording's tracks are found, or as a synthetic one's turns, and the
   rules to run; each rule's run, each metric's value and whether each call succeeded out
   (:class:`Reading`). The local speech models run on the host's side, since a rule's code calls
   them.
3. **A scenario's set-up** (:meth:`PackageHost.set_up`): the scenario, the account and what its
   body is run under in; the brief it handed and the account as it left it out.

Everything that crosses is JSON, as this module writes it and reads it back. Two hosts serve
them: the engine's own process (`package/in_process.py`), the default, and a child process the
engine starts and talks to in lines of JSON (`package/child_process.py`).

Creating an account, reading the records and the agent's reply don't cross: with a
``registration.json`` they are calls the engine makes over HTTPS, and without one they are
functions of the package's own, which only the engine's own process serves
(:attr:`PackageHost.reply`, :attr:`PackageHost.environment`).
"""
from __future__ import annotations

import threading
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from evenwhen.authoring.reading import Where
from evenwhen.authoring.scenario import Brief
from evenwhen.authoring.words import Reference
from evenwhen.package.running import Check, Fault, Moment, Read, Run

#: How a value the JSON this module writes can't hold as itself is marked: a tuple, a
#: reference, and a mapping that has a key of one of these marks itself.
_TUPLE, _REFERENCE, _MAPPING = "evenwhen:tuple", "evenwhen:reference", "evenwhen:mapping"


@dataclass(frozen=True)
class Reading:
    """What a package's code read of one conversation: each rule's run, or the fault its code
    raised, by the rule's name; each metric's value, None where it doesn't apply, or the fault its
    code raised, by the metric's name; and, for each call of the conversation, in order, whether it
    succeeded, or the fault the tool's ``succeeded_when`` raised."""

    runs: Mapping[str, Run | Fault]
    metrics: Mapping[str, int | float | Fault | None]
    succeeded: tuple[bool | Fault, ...]


class CodeFaulted(Exception):
    """An error the package's code raised, as its host found it: ``fault`` says what it was and
    where, the rule or scenario it names empty where it ran for neither."""

    def __init__(self, fault: Fault) -> None:
        super().__init__(fault.error)
        self.fault = fault


class PackageHost(Protocol):
    """Where a loaded package's Python runs."""

    def read(self, conversation: Mapping[str, Any], rules: Sequence[str]) -> Reading:
        """What the package's code reads of ``conversation``: ``{"row", "snapshots", "run"}``,
        a run's row of the episode, its snapshots in the order taken and the run's directory,
        where its recording's tracks are, None where there is none; or ``{"turns",
        "snapshots", "ended"}``, a synthetic conversation's. Each of ``rules`` is run, by name,
        and every metric. A missing ``voice`` extra is raised."""

    def set_up(self, scenario: str, account: Any, names: tuple[str, str],
               manners: Sequence[str], speaks: bool) -> tuple[Brief, Any]:
        """The scenario named ``scenario``'s body run on ``account``, under ``names``, ``MANNERS``
        and whether the package ``speaks`` (:func:`~evenwhen.authoring.scenario.briefed`): the
        brief it handed, and the account as it left it. An error in the body raises
        :class:`CodeFaulted`."""

    @property
    def reply(self) -> Callable[..., Any] | None:
        """``agent.py``'s ``reply``; None where it declares none, or where the host doesn't
        serve it."""

    @property
    def environment(self) -> Any:
        """``environment.py``'s ``create_account`` and ``snapshot``; None where the package
        has a registration, or where the host doesn't serve them."""


class Reads:
    """What the package's code reads of one conversation, asked of ``host`` once for the rules
    first asked, and again only for a rule asked later: each rule's run, every metric and whether
    each call succeeded, kept. Safe to use from many threads; one asks the host at a time."""

    def __init__(self, host: PackageHost, conversation: Mapping[str, Any]) -> None:
        self.host = host
        self.conversation = conversation
        self._runs: dict[str, Run | Fault] = {}
        self._read: Reading | None = None
        self._lock = threading.Lock()

    def of(self, rules: Iterable[str]) -> Reading:
        """What the package's code read of the conversation, each of ``rules`` run among it."""
        with self._lock:
            missing = [one for one in dict.fromkeys(rules) if one not in self._runs]
            if missing or self._read is None:
                found = self.host.read(self.conversation, missing)
                self._runs.update(found.runs)
                self._read = found
            return Reading(dict(self._runs), self._read.metrics, self._read.succeeded)

    def succeeded(self) -> tuple[bool | CodeFaulted, ...]:
        """For each call of the conversation, in order, whether it succeeded, or the error its
        tool's ``succeeded_when`` raised, as :class:`CodeFaulted`."""
        return tuple(CodeFaulted(one) if isinstance(one, Fault) else one
                     for one in self.of(()).succeeded)


class Succeeded:
    """Whether each call of a conversation succeeded, as read before, ``succeeded``: what a
    conversation built where no package's code runs, as on the judge's side, reads in place of
    :class:`Reads`."""

    def __init__(self, succeeded: Sequence[bool | Fault]) -> None:
        self._succeeded = tuple(CodeFaulted(one) if isinstance(one, Fault) else one
                                for one in succeeded)

    def succeeded(self) -> tuple[bool | CodeFaulted, ...]:
        return self._succeeded


def value_as_json(value: Any) -> Any:
    """A value a package declares as JSON holds it: a tuple and a reference marked, so
    :func:`value_from_json` gives the value back as it was. A value of any other kind JSON can't
    hold is refused."""
    if isinstance(value, Reference):
        return {_REFERENCE: reference_as_json(value)}
    if isinstance(value, (str, int, float)) or value is None:
        return value
    if isinstance(value, tuple):
        return {_TUPLE: [value_as_json(one) for one in value]}
    if isinstance(value, list):
        return [value_as_json(one) for one in value]
    if isinstance(value, Mapping):
        if not all(isinstance(key, str) for key in value):
            raise TypeError(f"a mapping with keys that aren't texts can't cross to or from the "
                            f"package's process: {list(value)!r}")
        held = {key: value_as_json(one) for key, one in value.items()}
        return {_MAPPING: held} if any(key.startswith("evenwhen:") for key in value) else held
    raise TypeError(f"a {type(value).__name__} can't cross to or from the package's process")


@dataclass(frozen=True)
class Uncarried:
    """A place in a value that :func:`value_as_json` can't hold: ``where`` it is, named as
    :func:`uncarried` was told followed by each key and index on the way, and what is there,
    ``held``, a key of a mapping where ``is_key``."""

    where: str
    held: Any
    is_key: bool


def uncarried(value: Any, where: str) -> list[Uncarried]:
    """Each place in ``value``, named ``where``, that :func:`value_as_json` can't hold."""
    if isinstance(value, (str, int, float)) or value is None:
        return []
    if isinstance(value, (list, tuple)):
        return [found for at, one in enumerate(value)
                for found in uncarried(one, f"{where}[{at}]")]
    if isinstance(value, Mapping):
        found: list[Uncarried] = []
        for key, one in value.items():
            if isinstance(key, str):
                found += uncarried(one, f"{where}.{key}")
            else:
                found.append(Uncarried(where, key, True))
        return found
    return [Uncarried(where, value, False)]


def value_from_json(held: Any) -> Any:
    """The value :func:`value_as_json` wrote."""
    if isinstance(held, list):
        return [value_from_json(one) for one in held]
    if not isinstance(held, dict):
        return held
    if len(held) == 1 and _TUPLE in held:
        return tuple(value_from_json(one) for one in held[_TUPLE])
    if len(held) == 1 and _REFERENCE in held:
        return reference_from_json(held[_REFERENCE])
    if len(held) == 1 and _MAPPING in held:
        held = held[_MAPPING]
    return {key: value_from_json(one) for key, one in held.items()}


def reference_as_json(reference: Reference) -> dict[str, Any]:
    """A reference as JSON holds it: its text, name, file and where it is declared."""
    return {"text": str(reference), "name": reference.name, "path": reference.path,
            "where": list(reference.where)}


def reference_from_json(held: Mapping[str, Any]) -> Reference:
    """The reference :func:`reference_as_json` wrote."""
    return Reference(held["text"], name=held["name"], path=held["path"],
                     where=Where(*held["where"]))


def fault_as_json(fault: Fault) -> dict[str, str]:
    """A fault as JSON holds it."""
    return {"requirement": fault.requirement, "error": fault.error, "where": fault.where}


def fault_from_json(held: Mapping[str, Any]) -> Fault:
    """The fault :func:`fault_as_json` wrote."""
    return Fault(held["requirement"], held["error"], held["where"])


def reading_as_json(reading: Reading) -> dict[str, Any]:
    """A reading as JSON holds it."""
    return {"runs": {name: ({"fault": fault_as_json(one)} if isinstance(one, Fault)
                            else {"run": _run_as_json(one)})
                     for name, one in reading.runs.items()},
            "metrics": {name: ({"fault": fault_as_json(one)} if isinstance(one, Fault)
                               else {"value": one})
                        for name, one in reading.metrics.items()},
            "succeeded": [{"fault": fault_as_json(one)} if isinstance(one, Fault) else one
                          for one in reading.succeeded]}


def reading_from_json(held: Mapping[str, Any]) -> Reading:
    """The reading :func:`reading_as_json` wrote."""
    return Reading(
        {name: (fault_from_json(one["fault"]) if "fault" in one else _run_from_json(one["run"]))
         for name, one in held["runs"].items()},
        {name: fault_from_json(one["fault"]) if "fault" in one else one["value"]
         for name, one in held["metrics"].items()},
        tuple(fault_from_json(one["fault"]) if isinstance(one, dict) else one
              for one in held["succeeded"]))


def brief_as_json(brief: Brief) -> dict[str, Any]:
    """A brief as JSON holds it."""
    return {"text": brief.text, "given": dict(brief.given), "manners": list(brief.manners),
            "interrupts": brief.interrupts, "pauses": brief.pauses}


def brief_from_json(held: Mapping[str, Any]) -> Brief:
    """The brief :func:`brief_as_json` wrote."""
    return Brief(held["text"], dict(held["given"]), tuple(held["manners"]), held["interrupts"],
                 held["pauses"])


def _run_as_json(run: Run) -> dict[str, Any]:
    return {"checks": [{"holds": one.holds, "reads": [_read_as_json(read) for read in one.reads],
                        "where": list(one.where)} for one in run.checks],
            "judged": [list(one) for one in run.judged], "stopped": run.stopped,
            "moments": [{"events": list(one.events), "found": one.found,
                         "reads": [_read_as_json(read) for read in one.reads],
                         "where": list(one.where)} for one in run.moments]}


def _run_from_json(held: Mapping[str, Any]) -> Run:
    return Run(tuple(Check(one["holds"], tuple(_read_from_json(read) for read in one["reads"]),
                           Where(*one["where"])) for one in held["checks"]),
               tuple(Where(*one) for one in held["judged"]), held["stopped"],
               tuple(Moment(tuple(one["events"]), one["found"],
                            tuple(_read_from_json(read) for read in one["reads"]),
                            Where(*one["where"])) for one in held["moments"]))


def _read_as_json(read: Read) -> dict[str, Any]:
    return {"subject": read.subject, "path": list(read.path), "value": read.value,
            "missing": read.missing, "items": read.items, "fields": read.fields}


def _read_from_json(held: Mapping[str, Any]) -> Read:
    return Read(held["subject"], tuple(held["path"]), held["value"], held["missing"],
                held["items"], held["fields"])
