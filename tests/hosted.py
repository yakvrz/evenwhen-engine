"""Packages the tests build from code written in the test, hosted in this process as a loaded
package's code is (`package/in_process.py`), and loaded packages with some of their code replaced.
"""
from __future__ import annotations

import copy
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

from evenwhen.authoring.scenario import Scenario
from evenwhen.authoring.words import Metric, Requirement
from evenwhen.package.host import Reads
from evenwhen.package.in_process import Code, InProcess, hosted
from evenwhen.package.loaded import MetricData, Package
from evenwhen.package.loader import requirement_data, scenario_data, tools_as_data
from evenwhen.package.outcomes import Outcome, by_code
from evenwhen.package.recorded import Recorded
from evenwhen.package.running import Fault, Run
from evenwhen.package.synthetic import named_by

#: The records of a package that declares none of its own.
NO_RECORDS: Mapping[str, Any] = {"type": "object", "properties": {}}


def package_of(*, requirements: Sequence[Requirement] = (), scenarios: Sequence[Scenario] = (),
               metrics: Sequence[Metric] = (), tools: Mapping[str, Mapping[str, Any]] | None = None,
               records: Mapping[str, Any] = NO_RECORDS,
               names: tuple[str, str] = ("the agent", "the customer"),
               **fields: Any) -> Package:
    """A package of ``requirements``, ``scenarios``, ``metrics``, ``tools`` and ``records``, its
    code hosted in this process; ``fields`` set any other of the package's fields."""
    tools = dict(tools or {})
    package = Package(name=fields.pop("name", "package"), path=fields.pop("path", Path(".")),
                      tools=tools_as_data(tools), agent_name=names[0],
                      simulated_user_name=names[1], records=records,
                      requirements=tuple(requirement_data(one) for one in requirements),
                      scenarios=tuple(scenario_data(one) for one in scenarios),
                      warnings=(), notes=(),
                      metrics=tuple(MetricData(one.name, one.unit) for one in metrics),
                      succeeded_when_names=named_by(tools), **fields)
    return hosted(package, Code(tuple(requirements), tuple(scenarios), tuple(metrics), tools))


def with_code(package: Package, *, scenarios: Sequence[Scenario] | None = None,
              create_account: Callable[..., Any] | None = None,
              reader: Callable[[Any], Any] | None = None,
              remover: Callable[[Any], Any] | None = None,
              reply: Callable[..., Any] | None = None,
              tools: Mapping[str, Mapping[str, Any]] | None = None,
              requirements: Sequence[Requirement] | None = None) -> Package:
    """``package``, loaded in this process, with the code given in place of its own: its
    scenarios, ``create_account``, ``snapshot``, ``delete_account``, ``reply``, ``TOOLS`` or
    requirements."""
    code = package.host.code
    changed = replace(code, **{name: value for name, value in (
        ("scenarios", None if scenarios is None else tuple(scenarios)),
        ("create_account", create_account), ("reader", reader), ("remover", remover),
        ("reply", reply),
        ("tools", None if tools is None else dict(tools)),
        ("requirements", None if requirements is None else tuple(requirements)))
        if value is not None})
    if scenarios is not None:
        package = replace(package, scenarios=tuple(scenario_data(one) for one in scenarios))
    if requirements is not None:
        package = replace(package, requirements=tuple(requirement_data(one)
                                                      for one in requirements))
    if tools is not None:
        package = replace(package, tools=tools_as_data(tools), succeeded_when_names=named_by(tools))
    return hosted(package, changed)


def on(recorded: Recorded, *requirements: Requirement, metrics: Sequence[Metric] = ()) -> Recorded:
    """``recorded``, a conversation a test built, its tools those the package declares, with what
    the code of ``requirements`` and ``metrics`` reads of it read by a host in this process, as a
    loaded package's code reads a conversation it built."""
    recorded.reads = Reads(_On(recorded, Code(tuple(requirements), (), tuple(metrics),
                                              recorded.tools)), {})
    return recorded


def by_code_on(requirement: Requirement, recorded: Recorded) -> Outcome | Fault | Run:
    """What ``requirement``'s code decides on ``recorded``, a conversation a test built
    (:func:`~evenwhen.package.outcomes.by_code`), run by a host in this process (:func:`on`)."""
    return by_code(requirement, on(recorded, requirement))


class _On(InProcess):
    """A host that runs its code on a copy of the very conversation a test built."""

    def __init__(self, recorded: Recorded, code: Code) -> None:
        super().__init__(code, recorded.schema, recorded.turn_silence)
        self.recorded = recorded

    def _recorded(self, conversation: Mapping[str, Any]) -> Recorded:
        held = copy.copy(self.recorded)
        held.reads = None
        return held
