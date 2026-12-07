"""The library of standards Evenwhen publishes, as the developer's side reaches it: an interface of
plain data, whose rules' code runs on Evenwhen's side.

Three calls cross it:

1. **The listing** (:meth:`Library.listing`): every standard, each version, its rules, their
   sentences, the values they leave open and their patterns, as plain data
   (`standards/listed.py`). A package's load checks the rules it takes by name against it and
   says their statements from it; ``evenwhen standards`` and the standards reference show it.
2. **A rule written out** (:meth:`Library.copied`): a rule of a standard as one of a package's
   own rules, its code with it, which the package's author asked for to change.
3. **The dry run of the rules a package takes by name** (:meth:`Library.dry_run`): each one run
   on the package's synthetic conversations, which the developer's side made and found whether
   each call succeeded on.

A judging pass runs the rules a package takes by name behind the judging interface
(`evaluation/judge_interface.py`), so no call here judges. The library in the engine's process is
:class:`~evenwhen.evaluation.library_in_process.InProcessLibrary`, and every value has a JSON form
(`package/library_json.py`). While a command runs, the engine reaches the library its caller
supplies (:func:`used`, :func:`library`).
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol

from evenwhen.core.supplied import Supplied
from evenwhen.package.running import Fault
from evenwhen.standards.listed import Listing
from evenwhen.standards.written import Copied


@dataclass(frozen=True)
class TakenRule:
    """A rule a package takes from a standard by name: the rule's ``name``, its standard's name
    and version, and the value the package sets for each of the rule's parameters, by name, as
    JSON carries it (:func:`~evenwhen.package.host.value_as_json`)."""

    name: str
    standard: str
    version: int
    values: Mapping[str, Any]


@dataclass(frozen=True)
class CopyAsked:
    """A rule to write out as a package's own: its standard's name and version and the rule's
    name; the value of each of its parameters, by name, as JSON carries it; the package's
    ``AGENT_NAME`` and ``SIMULATED_USER_NAME``; and the name each reference among the values is
    bound to in the package, by the reference's name."""

    standard: str
    version: int
    rule: str
    values: Mapping[str, Any]
    names: tuple[str, str]
    references: Mapping[str, str]


@dataclass(frozen=True)
class SyntheticRead:
    """One synthetic conversation as the rules a package takes by name read it: its turns, its
    snapshots, when it ended, None for a written one, and for each tool call, in order, whether
    it succeeded, or the fault the tool's ``succeeded_when`` raised."""

    turns: tuple[Mapping[str, Any], ...]
    snapshots: tuple[Any, ...]
    ended: float | None
    succeeded: tuple[bool | Fault, ...]


@dataclass(frozen=True)
class DryRunAsked:
    """The rules a package takes by name to run on its synthetic conversations: each rule;
    ``TOOLS`` without any ``succeeded_when`` and ``RECORDS``; the dry run's conversations; and
    the smallest ones, where the agent only says something, ``said``, and each where it only
    calls one tool, ``called``, which tell a rule with no condition beyond the agent having done
    something (`package/dry_run.py`)."""

    rules: tuple[TakenRule, ...]
    tools: Mapping[str, Mapping[str, Any]]
    records: Mapping[str, Any]
    conversations: tuple[SyntheticRead, ...]
    said: SyntheticRead
    called: tuple[SyntheticRead, ...]


@dataclass(frozen=True)
class TakenDryRun:
    """What the dry run found of one rule taken by name: the first fault its code met, with the
    place of the synthetic conversation it met it on, None where it met none; and whether it
    reached ``judge()`` on every conversation and no check on any, and reached it on the smallest
    ones too, so that it has no condition beyond the agent having done something."""

    name: str
    fault: Fault | None
    faulted_on: int | None
    unconditional: bool


class Library(Protocol):
    """The library a command reaches."""

    def listing(self) -> Listing:
        """Every standard Evenwhen publishes, each version, as plain data."""

    def copied(self, asked: CopyAsked) -> Copied:
        """The rule ``asked`` names written out as a package's own; a rule whose code reaches
        a name a package can't import raises :class:`~evenwhen.standards.written.NotCopied`."""

    def dry_run(self, asked: DryRunAsked) -> tuple[TakenDryRun, ...]:
        """Each rule of ``asked`` run on its synthetic conversations, in the order asked."""


_LIBRARY: Supplied[Library] = Supplied(
    "this install reaches no library of standards, which Evenwhen's service holds, so it can't "
    "list the standards, copy a rule or load a package that takes rules from one")

#: Reach a library while a block runs; the one reached before where it is None.
used = _LIBRARY.used


def library() -> Library:
    """The library the command reaches; refused where it reaches none."""
    return _LIBRARY.reached()
