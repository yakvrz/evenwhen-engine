"""What a customer's copy of a run leaves out: every figure that states, in money, what the run's
model calls cost, and what Evenwhen paid them at. A customer is charged by use, which the report
states as each conversation's ``charge`` and the run's ``charges``; those stay, and so does
everything else an export holds, the token counts among them.

Each field is named by its path in its file, a key under the one before it, ``[]`` for each
item of a list:

- the cost the report and the lineage record (:data:`COST`): each priced line's ``usd`` and the
  ``why`` it is not known, where it came from (``billed_from``), and what the judging passes
  before cost (``earlier_usd``); and each conversation's ``agent`` priced at the rate table
  (:data:`REPORT`);
- in the lineage, the budget the run cited and its reconciliation (``grant``), and of the estimate
  it was started under, everything but the price it projected and the conversations it counted
  (:data:`ESTIMATE_KEPT`).

The files of a run that hold nothing else, the cost report and its rendering, what each budget
billed of the run and each judging pass's projection, are no part of what the lineage records,
and no copy of a run holds them.

A measurement of judged runs states what their judging cost each of its judge configurations
(:data:`MEASUREMENT`). A customer's copy of what a job gives names each run and package by the name
its caller gives it, never by a path of the machine the job ran on (:class:`CustomerCopy`).
"""
from __future__ import annotations

import copy
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

#: The fields of a run's ``cost`` that state money, as its report and its lineage record it.
COST = ("usd", "why", "billed_from", "earlier_usd",
        "models[].usd", "models[].why", "models[].billed_from",
        "simulated_user.usd", "simulated_user.why",
        "transcriber.usd", "transcriber.why",
        "agent.usd", "agent.why")
#: The fields of a report that state money: its cost's, and each conversation's agent priced.
REPORT = (*(f"cost.{field}" for field in COST),
          "conversations[].agent.usd", "conversations[].agent.why")
#: The fields of a lineage that state money, beside its estimate's.
LINEAGE = (*(f"cost.{field}" for field in COST), "grant")
#: What a customer's copy keeps of the estimate a run was started under: the price it projected
#: for the customer and how many conversations it counted.
ESTIMATE_KEPT = ("price", "conversations")
#: The fields of a measurement of judged runs that state what their judging cost, by judge
#: configuration (`evaluation/judging_cost.py`).
MEASUREMENT = ("setups[].cost",)
#: The fields of what a measurement or a comparison returns that name a form of a command: the
#: command that would count each run it left out.
INSTRUCTIONS = ("not_scored.runs[].fix", "not_compared.runs[].fix",
                "not_compared.baseline.runs[].fix", "not_compared.candidate.runs[].fix")


@dataclass(frozen=True)
class CustomerCopy:
    """A customer's copy of what a job gives: none of what the runs' model calls cost, no path
    of the machine the job ran on, and no instruction that names a form of a command. ``names``
    gives the name each run, report or package the caller passed is called in the copy, by the
    path it passed; anything beneath one of them is named from it."""

    names: Mapping[str, str] = field(default_factory=dict)

    def given(self, value: Mapping[str, Any]) -> dict[str, Any]:
        """``value``, what a job returns as JSON holds it, with none of :data:`MEASUREMENT` or
        :data:`INSTRUCTIONS`, and each path named (:meth:`named`)."""
        return self.named(_without(value, (*MEASUREMENT, *INSTRUCTIONS))[0])

    def named(self, value: Any) -> Any:
        """``value``, a text or what JSON holds, with each path ``names`` gives, as given or
        resolved, in its name's place."""
        swaps = sorted({(str(form), name) for given, name in self.names.items()
                        for form in (Path(given), Path(given).resolve())},
                       key=lambda one: -len(one[0]))
        return _named(value, swaps)

    def called(self, path: str, otherwise: str) -> str:
        """The path ``path`` by the name the copy gives it or a folder above it, and
        ``otherwise`` where it gives none."""
        named = self.named(path)
        return otherwise if named == path else named


def _named(value: Any, swaps: Sequence[tuple[str, str]]) -> Any:
    if isinstance(value, str):
        for path, name in swaps:
            value = value.replace(path, name)
        return value
    if isinstance(value, Mapping):
        return {_named(key, swaps): _named(one, swaps) for key, one in value.items()}
    if isinstance(value, list | tuple):
        return [_named(one, swaps) for one in value]
    return value




def cost_without_money(cost: Mapping[str, Any]) -> dict[str, Any]:
    """A run's ``cost`` with none of :data:`COST`: what its model calls took, by model, in calls
    and tokens, and nothing of what they cost."""
    return _without(cost, COST)[0]


def states_no_money(cost: Mapping[str, Any]) -> bool:
    """Whether ``cost``, a run's cost as its report records it, was given without what the
    model calls cost (:func:`cost_without_money`), as a service that charges by use gives it."""
    return bool(cost) and "usd" not in cost


def estimate_as_charged(estimate: Mapping[str, Any]) -> dict[str, Any]:
    """What a run charged by use prints and records of its ``estimate``: :data:`ESTIMATE_KEPT`,
    and the second pass's model and how hard it reasons, where it has one, which resuming the
    run holds the command line to."""
    held = {key: value for key, value in estimate.items() if key in ESTIMATE_KEPT}
    second = estimate.get("second_pass")
    if isinstance(second, Mapping):
        held["second_pass"] = {key: second[key] for key in ("model", "reasoning_effort")
                               if key in second}
    return held


def report_without_cost(report: Mapping[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """The report with none of :data:`REPORT`, and the fields it held of them."""
    return _without(report, REPORT)


def lineage_without_cost(lineage: Mapping[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """The lineage with none of :data:`LINEAGE`, its estimate holding only
    :data:`ESTIMATE_KEPT`; and the fields it held of them."""
    held, removed = _without(lineage, LINEAGE)
    estimate = (held.get("config") or {}).get("estimate")
    if isinstance(estimate, dict):
        removed += [f"config.estimate.{key}" for key in sorted(estimate)
                    if key not in ESTIMATE_KEPT]
        held["config"]["estimate"] = {key: value for key, value in estimate.items()
                                      if key in ESTIMATE_KEPT}
    return held, removed


def _without(value: Mapping[str, Any], fields: Iterable[str]
             ) -> tuple[dict[str, Any], list[str]]:
    """A copy of ``value`` with none of ``fields``, and those of them it held, in order."""
    held = copy.deepcopy(dict(value))
    removed: list[str] = []
    for one in fields:
        if _remove(held, one.replace("[]", ".[]").split(".")):
            removed.append(one)
    return held, removed


def _remove(value: Any, path: Sequence[str]) -> bool:
    """Remove the field at ``path`` from ``value``, in each item where the path goes through a
    list; whether any was there."""
    head, rest = path[0], path[1:]
    if head == "[]":
        found = [_remove(item, rest) for item in value] if isinstance(value, list) else []
        return any(found)
    if not isinstance(value, dict) or head not in value:
        return False
    if not rest:
        del value[head]
        return True
    return _remove(value[head], rest)
