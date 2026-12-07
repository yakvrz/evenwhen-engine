"""What a judging pass asks of the judge, built from the loaded package, the conversations as
they were recorded and what each rule's code met on them
(:class:`~evenwhen.evaluation.judge_interface.JudgingRequest`)."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from evenwhen.evaluation.judge_interface import (
    ConversationToJudge,
    MomentToJudge,
    PackageFacts,
    RuleToJudge,
)
from evenwhen.package.host import reference_as_json
from evenwhen.package.loaded import Package, RequirementData
from evenwhen.package.recorded import Recorded
from evenwhen.package.running import Moment


def package_facts(package: Package) -> PackageFacts:
    """What the judge reads of ``package`` (:func:`facts_of`)."""
    return facts_of(package.names, package.requirements, package.tools, package.records,
                    package.turn_silence)


def facts_of(names: tuple[str, str], requirements: Sequence[RequirementData],
             tools: Mapping[str, Mapping[str, Any]], records: Mapping[str, Any],
             turn_silence: float | None) -> PackageFacts:
    """What the judge reads of a package of ``requirements``: its ``names``, ``TOOLS``,
    ``RECORDS``, the silence that ends an utterance, the documents its rules name, the first of
    each name in the order of its rules, whether any rule is given the agent's instructions, and
    each rule it takes from a standard by name."""
    references: dict[str, Any] = {}
    for requirement in requirements:
        for one in requirement.references:
            references.setdefault(one.name, one)
    return PackageFacts(names, tools, records, turn_silence,
                        tuple(reference_as_json(one) for one in references.values()),
                        any(one.instructions for one in requirements),
                        tuple(one.taken for one in requirements if one.taken is not None))


def situation_of(package: Package, scenario: str) -> str | None:
    """The situation the scenario named ``scenario`` is built around, as
    ``package`` declares it; None where the package has no scenario of that
    name, as for a recorded episode whose scenario has since been renamed or
    removed."""
    return next((one.situation for one in package.scenarios if one.name == scenario), None)


def rule_to_judge(requirement: RequirementData, moments: Sequence[Moment],
                  taken: str = "") -> RuleToJudge:
    """``requirement`` as the judge is asked it, with the ``moments`` its code handed on; for a
    rule taken by name, put with none, how the judge's side runs its code first, ``taken``."""
    return RuleToJudge(requirement.name, requirement.statement,
                       tuple(one.name for one in requirement.references),
                       requirement.instructions, requirement.recording,
                       tuple(MomentToJudge(one.events, one.found) for one in moments), taken)


def conversation_to_judge(row: Mapping[str, Any], snapshots: Sequence[Any], recorded: Recorded,
                          rules: Sequence[RuleToJudge], *, brief: bool, situation: str | None,
                          given_recording: Sequence[bool]) -> ConversationToJudge:
    """The conversation ``row`` holds, with its ``snapshots``, as the judge is asked it: whether
    each call succeeded as the package's host read it of ``recorded``, the ``rules`` its code
    left open, whether its ``brief`` is checked and the ``situation`` its scenario is built
    around, and for each rule judged on it whether it is given the recording."""
    return ConversationToJudge(str(row["episode"]), dict(row), tuple(snapshots),
                               tuple(recorded.reads.of(()).succeeded), tuple(rules), brief,
                               situation, tuple(given_recording))
