"""The rules a package takes from a standard by name, run in the engine's process: each bound to
its standard's code and the values the package sets, run on a conversation as recorded, and,
where its code leaves it open, put to the judge with the moments it handed on.

A judging pass, an estimate and the library's dry run reach them through here; a package names
them (:class:`~evenwhen.package.library.TakenRule`), and its host (`package/host.py`) runs none
of their code.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace

from evenwhen.authoring.words import Requirement
from evenwhen.evaluation.judge_interface import (
    TAKEN_READ_ALONE,
    MomentToJudge,
    RuleToJudge,
    TakenRun,
)
from evenwhen.package.host import value_from_json
from evenwhen.package.library import TakenRule
from evenwhen.package.loaded import RequirementData
from evenwhen.package.outcomes import alone, read_alone, settled
from evenwhen.package.recorded import Recorded
from evenwhen.package.running import Fault, Run, run_of
from evenwhen.standards.catalog import find
from evenwhen.standards.standard import bound


def taken_of(requirements: Sequence[RequirementData]) -> dict[str, TakenRule]:
    """Each of ``requirements`` taken from a standard by name, by its name."""
    return {one.name: one.taken for one in requirements if one.taken is not None}


def requirement_of(rule: TakenRule) -> Requirement:
    """``rule`` as a requirement whose function is its standard's code bound to the values the
    package sets; a rule no standard Evenwhen publishes holds is refused, as a ValueError."""
    standard = find(rule.standard, rule.version)
    one = next((held for held in standard.rules if held.name == rule.name),
               None) if standard is not None else None
    if one is None:
        raise ValueError(f"{rule.standard}, version {rule.version}, has no rule {rule.name}")
    return Requirement(rule.name, "", bound(one, value_from_json(dict(rule.values))))


def taken_run(rule: TakenRule, recorded: Recorded) -> Run | Fault:
    """What ``rule``'s code met on the conversation ``recorded`` holds, or the fault it raised."""
    return run_of(requirement_of(rule), recorded)


def opened(rules: Sequence[RuleToJudge], recorded: Recorded,
           taken: Mapping[str, TakenRule]) -> tuple[tuple[RuleToJudge, ...], tuple[TakenRun, ...]]:
    """Of ``rules``, those the judge is asked on the conversation ``recorded`` holds, in order,
    and what the code of each taken by name met there. A rule of the package's own is asked as
    it is. A rule taken by name, by ``taken``, has its code run first: it is asked, with the
    moments its code handed on, where its code leaves it open, or, read alone, whatever its code
    decides, with none where its code faults."""
    asked: list[RuleToJudge] = []
    ran: list[TakenRun] = []
    for rule in rules:
        if not rule.taken:
            asked.append(rule)
            continue
        found = taken_run(taken[rule.name], recorded)
        if isinstance(found, Fault):
            ran.append(TakenRun(rule.name, fault=found))
            if rule.taken == TAKEN_READ_ALONE:
                asked.append(rule)
            continue
        ran.append(TakenRun(rule.name, run=found))
        if rule.taken == TAKEN_READ_ALONE or isinstance(settled(rule.name, found), Run):
            asked.append(replace(rule, moments=tuple(MomentToJudge(one.events, one.found)
                                                     for one in found.moments)))
    return tuple(asked), tuple(ran)


def alone_run(requirement: RequirementData, recorded: Recorded) -> Run:
    """The run a selection's page of ``requirement`` stands on, on the conversation ``recorded``
    holds (:func:`~evenwhen.package.outcomes.read_alone`): its code run here where it is taken by
    name, and by the package's host otherwise."""
    if requirement.taken is None:
        return read_alone(requirement, recorded)
    found = taken_run(requirement.taken, recorded)
    return alone(requirement.where, found if isinstance(found, Fault)
                 else settled(requirement.name, found))
