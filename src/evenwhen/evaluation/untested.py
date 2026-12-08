"""What a run did not test: one list, each item with what deals with it.

The list is read from what the run already records, and no model is asked. It names:

- each rule judged on some conversation and applied on none
  (:func:`~evenwhen.evaluation.report_readers.rules_not_applied_in`): nothing tested it, and it
  needs a scenario that creates its situation. Where the run played only some of the package's
  scenarios, a rule is named only where a scenario it played covers it or no scenario of the
  package does; the rules only the other scenarios cover are said in one line beside the list
  (:attr:`Untested.played`);
- each conversation whose simulated user left its scenario and never reached the situation the
  scenario is about, as the brief check read it (a scenario's ``not_tested`` in the report),
  where that check ran: the scenario is played again.

``run``, ``judge``, ``show`` and the results report each show the list from here, as text and
in their JSON. Each item holds its ``kind``, what it is about, a sentence that says it, ``said``,
and what deals with it, ``do``. With nothing to list, the list is empty and its text is one line
that names everything that was looked at (:attr:`Untested.nothing`). A report of a second pass
re-reads flags only, and its list is left to the run's own report.
"""
from __future__ import annotations

import shlex
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from evenwhen.core.observer import Message
from evenwhen.core.report_format import counted, listed
from evenwhen.evaluation.report_readers import rules_not_applied_in

#: The kinds of item, in the order the list gives them.
RULE_NOT_APPLIED = "rule_not_applied"
LEFT_ITS_SCENARIO = "left_its_scenario"

#: The list's heading wherever it is shown.
HEADING = "Not tested"

#: What deals with an item, by its kind, where the item's ``do`` types a command: the same
#: thing said without one.
DO_WITHOUT_A_COMMAND = {
    LEFT_ITS_SCENARIO: "Play the scenario again, with the run's other settings.",
}


@dataclass
class Untested:
    """The list, ``items``; ``played``, where the runs played only some of the package's
    scenarios, how many of how many and the rules only the others cover, with the line that
    says it; and ``nothing``, the line shown where the list is empty."""

    items: list[dict[str, Any]]
    nothing: str
    played: dict[str, Any] | None = field(default=None)

    def lines(self) -> list[str]:
        """The list as Markdown lines, one item to a line, or the line :attr:`nothing` where it
        is empty, then the line of :attr:`played`, where there is one."""
        return [one.cli_text for one in self.messages()]

    def messages(self) -> list[Message]:
        """:meth:`lines`, each line in its parts: an item's statement is what it says and what
        deals with it, said without a command, and its advice what deals with it as the
        command line types it."""
        if not self.items:
            listed_here = [Message(self.nothing)]
        else:
            listed_here = [Message(f"- {one['said']}"
                                   + (f" {_without_a_command(one)}" if "do" in one else ""),
                                   f" {one['do']}" if "do" in one else "",
                                   cli_statement=f"- {one['said']}") for one in self.items]
        return [*listed_here, *([Message(self.played["said"])] if self.played else [])]

    def markdown(self) -> list[str]:
        """:meth:`lines` as a Markdown page holds them, the line of :attr:`played` a paragraph
        of its own."""
        held = self.lines()
        return [*held[:-1], "", held[-1]] if self.played else held

    def as_json(self) -> dict[str, Any]:
        """The list as the commands' JSON holds it: ``untested``, and ``scenarios_played`` where
        the runs played only some of the package's scenarios."""
        return {"untested": self.items,
                **({"scenarios_played": self.played} if self.played else {})}


def _without_a_command(item: Mapping[str, Any]) -> str:
    """What deals with ``item``, said without a command."""
    return DO_WITHOUT_A_COMMAND.get(item["kind"], item["do"])


def untested(reports: Sequence[tuple[str, Mapping[str, Any]]], package: str,
             scenarios: Mapping[str, Sequence[str]]) -> Untested:
    """The list over ``reports``, each ``(the directory of its run, a report)``, with the
    commands for the package at ``package``, whose scenarios ``scenarios`` gives in its order,
    each with the rules it covers."""
    held = [report for _, report in reports]
    played = list(dict.fromkeys(one["scenario"] for report in held
                                for one in report.get("scenarios") or ()))
    not_applied, only_others = [], []
    for name in rules_not_applied_in(held):
        by_played = [scenario for scenario in played if name in scenarios.get(scenario, ())]
        by_others = [scenario for scenario, covers in scenarios.items()
                     if scenario not in played and name in covers]
        if by_played or not by_others:
            not_applied.append(_not_applied(name, by_played))
        else:
            only_others.append(name)
    left = {(run, str(one["conversation_id"])): _left(run, scenario["scenario"], one, package)
            for run, report in reports for scenario in report.get("scenarios") or ()
            for one in scenario.get("not_tested") or ()}
    return Untested([*not_applied, *left.values()],
                    _nothing(held, partial=len(played) < len(scenarios)),
                    _played(len(reports), len(played), len(scenarios), only_others))


def of_run(run: str | Path, report: Mapping[str, Any]) -> Untested:
    """The list of one run's ``report``, the run at ``run``, with the commands for the package
    the report was judged under. A report of a second pass lists nothing."""
    if report.get("sample"):
        return Untested([], "Nothing to list here: this report re-reads a sample of flags. The "
                            "run's own report lists what it didn't test.")
    package = (report.get("package") or {}).get("path") or "<package>"
    return untested([(str(run), report)], package, scenarios_of(report))


def scenarios_of(report: Mapping[str, Any]) -> dict[str, list[str]]:
    """The package's scenarios as ``report`` names them, each with the rules it covers: those
    it played, then ``other_scenarios``."""
    held = {one["scenario"]: list(one.get("covers") or ())
            for one in report.get("scenarios") or ()}
    held.update({one["scenario"]: list(one["covers"])
                 for one in report.get("other_scenarios") or ()})
    return held


def _nothing(reports: Sequence[Mapping[str, Any]], *, partial: bool) -> str:
    """The one line that says there is nothing to list, naming what was looked at."""
    looked = [("every rule a scenario played covers" if partial else "every rule")
              + " applied to a conversation"]
    if any(report.get("brief_check") for report in reports):
        looked.append("every simulated user reached its scenario's situation")
    return f"Nothing to list: {listed(looked)}."


def _played(runs: int, played: int, scenarios: int,
            only_others: Sequence[str]) -> dict[str, Any] | None:
    """Where the runs played ``played`` of the package's ``scenarios``, fewer than all: the line
    that says so, naming the rules ``only_others`` cover."""
    if played >= scenarios:
        return None
    whose = "The run" if runs == 1 else "The runs"
    said = f"{whose} played {played} of the package's {counted(scenarios, 'scenario')}."
    if only_others:
        names = listed([f"`{one}`" for one in only_others])
        said += (f" Only the others cover {names}, so "
                 + ("it isn't" if len(only_others) == 1 else "they aren't") + " listed.")
    return {"played": played, "scenarios": scenarios, "only_others_cover": list(only_others),
            "said": said}


def _not_applied(name: str, covered_by: Sequence[str]) -> dict[str, Any]:
    held = {"kind": RULE_NOT_APPLIED, "requirement": name, "covered_by": list(covered_by)}
    if not covered_by:
        return {**held,
                "said": f"`{name}` applied to no conversation, so nothing tested it.",
                "do": "Add a scenario that creates the situation it covers, with the rule in the "
                      "scenario's `covers`, and run it."}
    scenarios = listed([f"`{one}`" for one in covered_by])
    return {**held,
            "said": f"`{name}` applied to no conversation, so nothing tested it, though "
                    f"{scenarios} {'covers' if len(covered_by) == 1 else 'cover'} it.",
            "do": "Rewrite the scenario so it creates the situation the rule covers, or add one "
                  "that does, and run it."}


def _left(run: str, scenario: str, one: Mapping[str, Any], package: str) -> dict[str, Any]:
    quote = one.get("quote") or {}
    words = quote.get("words") if isinstance(quote, Mapping) else quote
    play = (f"`evenwhen run --package {shlex.quote(package)} --scenarios "
            f"{shlex.quote(scenario)} --out-dir <new run> --max-cost <usd>`")
    return {"kind": LEFT_ITS_SCENARIO, "run": run, "conversation_id": one["conversation_id"],
            "scenario": scenario, "quote": quote,
            "said": f"Conversation `{one['conversation_id']}` didn't test `{scenario}`: the "
                    f"simulated user left its scenario (“{words}”) and never reached "
                    "the situation it is about.",
            "do": f"Play the scenario again, with the run's other options: {play}."}
