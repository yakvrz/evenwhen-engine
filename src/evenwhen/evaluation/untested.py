"""What a run did not test and could not detect: one list, each item with what deals with it.

The list is read from what the runs already record, and no model is asked. It names:

- each rule judged on some conversation and applied on none
  (:func:`~evenwhen.evaluation.report_readers.rules_not_applied_in`): nothing tested it, and it
  needs a scenario that creates its situation. Whether the agent keeps a rule shows only on the
  unmodified agent's conversations, so where the runs include one of the unmodified agent, the
  rule is read over those alone, and the item names the fault versions it applied on. Where the
  runs played only some of the package's scenarios, a rule is named only where a scenario they
  played covers it or no scenario of the package does; the rules only the other scenarios cover
  are said in one line beside the list (:attr:`Untested.played`);
- each injected fault known never to have triggered on a rule it lists, on any conversation
  (:func:`~evenwhen.evaluation.fault_score.gaps`): nothing shows whether the rule would detect it,
  and the fault is changed so the agent does break the rule;
- each injected fault whose triggering is unknown on some conversation: no detection is counted
  there until the mutant marks where its change runs or ``--triggered`` says;
- each rule whose injected fault triggered on some conversation and was detected on fewer
  (:func:`~evenwhen.evaluation.fault_score.undetected`): the rule or its code doesn't catch that
  breach, and once rewritten the fault's run is judged again;
- over several runs measured together, as ``calibrate`` measures them, the rules no injected
  fault breaks, in one item: nothing shows they would detect one;
- each conversation whose simulated user left its scenario and never reached the situation the
  scenario is about, as the brief check read it (a scenario's ``not_tested`` in the report),
  where that check ran: the scenario is played again.

``run``, ``judge``, ``show``, ``calibrate`` and the results report each show the list from
here, as text and in their JSON. Each item holds its ``kind``, what it is about, a sentence that
says it, ``said``, and what deals with it, ``do``. With nothing to list, the list is empty and
its text is one line that names everything that was looked at (:attr:`Untested.nothing`). A
report of a second pass re-reads flags only, and its list is left to the run's own report.
"""
from __future__ import annotations

import dataclasses
import shlex
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from evenwhen.core.contracts import DID_NOT_COME_UP
from evenwhen.core.json_contracts import load_json_object
from evenwhen.core.observer import Message
from evenwhen.core.report_format import counted, listed
from evenwhen.evaluation.fault_score import by_marks, gaps
from evenwhen.evaluation.report_readers import rules_not_applied_in
from evenwhen.runs import artifacts as run_artifacts

#: The kinds of item, in the order the list gives them.
RULE_NOT_APPLIED = "rule_not_applied"
FAULT_NEVER_TRIGGERED = "fault_never_triggered"
TRIGGER_UNKNOWN = "trigger_unknown"
FAULT_NOT_DETECTED = "fault_not_detected"
RULES_WITHOUT_FAULT = "rules_without_fault"
LEFT_ITS_SCENARIO = "left_its_scenario"

#: The list's heading wherever it is shown.
HEADING = "Not tested or not detected"

#: What gets a fault's detection measured where whether it triggered is unknown, as the command
#: line types it.
TRIGGER_UNKNOWN_DO = ("Have the version with the fault set the span attribute `evenwhen.fault_ran` "
                      "where its change runs, or write the rows with `evenwhen calibrate "
                      "--write-triggered <file>`, set `triggered` from each conversation, and pass "
                      "the file to `--triggered`.")

#: What deals with an item, by its kind, where the item's ``do`` types a command: the same
#: thing said without one.
DO_WITHOUT_A_COMMAND = {
    TRIGGER_UNKNOWN: "Have the version with the fault set the span attribute `evenwhen.fault_ran` "
                     "where its change runs, or say for each conversation whether the fault "
                     "triggered on it.",
    FAULT_NOT_DETECTED: "Read those conversations, rewrite the rule or its code so it catches the "
                        "fault, then judge the fault's run again.",
    RULES_WITHOUT_FAULT: "Make a version of the agent that breaks each, as the mutation-testing "
                         "skill describes, play it as a fault of the version it was made from, "
                         "and measure it here with the other runs.",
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

    def without_commands(self) -> Untested:
        """The list as a customer's copy holds it: what deals with each item said without a
        command (:data:`DO_WITHOUT_A_COMMAND`)."""
        return dataclasses.replace(self, items=[
            {**one, "do": _without_a_command(one)} if "do" in one else dict(one)
            for one in self.items])

    def as_json(self) -> dict[str, Any]:
        """The list as the commands' JSON holds it: ``untested``, and ``scenarios_played`` where
        the runs played only some of the package's scenarios."""
        return {"untested": self.items,
                **({"scenarios_played": self.played} if self.played else {})}


def _without_a_command(item: Mapping[str, Any]) -> str:
    """What deals with ``item``, said without a command."""
    return DO_WITHOUT_A_COMMAND.get(item["kind"], item["do"])


def untested(reports: Sequence[tuple[str, Mapping[str, Any]]], scores: Sequence[Mapping[str, Any]],
             package: str, scenarios: Mapping[str, Sequence[str] | None], *,
             measured_together: bool = False) -> Untested:
    """The list over ``reports``, each ``(the directory of its run, a report)``, the fault
    figures ``scores`` (:func:`~evenwhen.evaluation.fault_score.mutation_score`, or
    :func:`~evenwhen.evaluation.fault_score.by_marks`), with the commands for the package at
    ``package``, whose scenarios ``scenarios`` gives in its order, each with the rules it
    covers, None where that isn't recorded. ``measured_together`` says the runs are measured as
    one, as ``calibrate`` measures them, which adds the rules no fault breaks, as the first of
    ``scores`` names them."""
    held = [report for _, report in reports]
    clean = [report for report in held if report.get("mutant") is None]
    faulted = [report for report in held if report.get("mutant") is not None]
    over = clean or held
    found = gaps(scores)
    played = list(dict.fromkeys(one["scenario"] for report in over
                                for one in report.get("scenarios") or ()))
    not_applied, only_others, unknown = [], [], []
    for name in rules_not_applied_in(over):
        by_played = [scenario for scenario in played if name in (scenarios.get(scenario) or ())]
        by_others = [scenario for scenario, covers in scenarios.items()
                     if scenario not in played and covers is not None and name in covers]
        if by_played:
            not_applied.append(_not_applied(name, by_played, bool(clean and faulted),
                                            _applied_on(name, faulted) if clean else []))
        elif by_others:
            only_others.append(name)
        elif any(covers is None for scenario, covers in scenarios.items()
                 if scenario not in played):
            unknown.append(name)
        else:
            not_applied.append(_not_applied(name, [], bool(clean and faulted),
                                            _applied_on(name, faulted) if clean else []))
    left = {(run, str(one["conversation_id"])): _left(run, scenario["scenario"], one, package)
            for run, report in reports for scenario in report.get("scenarios") or ()
            for one in scenario.get("not_tested") or ()}
    without = list(scores[0]["rules_without_fault"]) if measured_together and scores else []
    items = [*not_applied,
             *(_never_triggered(one) for one in found["never_triggered"]),
             *(_trigger_unknown(one) for one in found["trigger_unknown"]),
             *(_not_detected(one, package) for one in found["undetected"]),
             *([_without_fault(without, bool(faulted))] if without else []),
             *left.values()]
    return Untested(items, _nothing(held, bool(clean and faulted), bool(faulted),
                                    measured_together, partial=len(played) < len(scenarios)),
                    _played(len(reports), len(played), len(scenarios), only_others, unknown))


def of_run(run: str | Path, report: Mapping[str, Any], run_id: str | None = None) -> Untested:
    """The list of one run's ``report``, the run at ``run`` named ``run_id``, with the commands
    for the package the report was judged under. A fault's run also names each rule its fault
    triggered on and went undetected, and each where triggering is unknown, by the mutant's
    marks. The package's scenarios are those the report names, or, in a report of an earlier
    schema, those the run's package snapshot names, with the rules the unplayed ones cover
    unknown. A report of a second pass lists nothing."""
    if report.get("sample"):
        return Untested([], "Nothing to list here: this report re-reads a sample of flags. The "
                            "run's own report lists what it didn't test or detect.")
    package = (report.get("package") or {}).get("path") or "<package>"
    scores = (by_marks([(run_id or str(run), Path(run), report)]) if report.get("mutant")
              else [])
    return untested([(str(run), report)], scores, package, scenarios_of(run, report))


def scenarios_of(run: str | Path, report: Mapping[str, Any]) -> dict[str, list[str] | None]:
    """The package's scenarios as the run's ``report`` names them, each with the rules it
    covers: those it played, then ``other_scenarios``; in a report of an earlier schema, which
    doesn't name the others, those the package snapshot in the run at ``run`` names, the rules
    each it didn't play covers None."""
    held: dict[str, list[str] | None] = {one["scenario"]: list(one.get("covers") or ())
                                         for one in report.get("scenarios") or ()}
    if "other_scenarios" in report:
        held.update({one["scenario"]: list(one["covers"]) for one in report["other_scenarios"]})
        return held
    path = Path(run) / run_artifacts.PACKAGE_SNAPSHOT
    snapshot = load_json_object(path, str(path))
    for one in snapshot.get("scenarios") or ():
        held.setdefault(str(one["name"]), None)
    return held


def _applied_on(name: str, faulted: Sequence[Mapping[str, Any]]) -> list[str]:
    """The fault versions of the reports ``faulted`` the rule ``name`` applied on."""
    return list(dict.fromkeys(
        report["mutant"]["agent_version"] for report in faulted for one in report["requirements"]
        if one["requirement"] == name and one["conversations"]
        and one["outcomes"][DID_NOT_COME_UP] < one["conversations"]))


def _nothing(reports: Sequence[Mapping[str, Any]], clean_and_faults: bool, faults: bool,
             measured_together: bool, *, partial: bool) -> str:
    """The one line that says there is nothing to list, naming what was looked at."""
    looked = [("every rule a scenario played covers" if partial else "every rule")
              + " applied to a conversation"
              + (" of the unmodified agent" if clean_and_faults else "")]
    if any(report.get("brief_check") for report in reports):
        looked.append("every simulated user reached its scenario's situation")
    if faults:
        looked.append("every injected fault triggered and was detected on each conversation it "
                      "triggered on")
    if measured_together:
        looked.append("every rule has an injected fault")
    return f"Nothing to list: {listed(looked)}."


def _played(runs: int, played: int, scenarios: int, only_others: Sequence[str],
            unknown: Sequence[str]) -> dict[str, Any] | None:
    """Where the runs played ``played`` of the package's ``scenarios``, fewer than all: the line
    that says so, naming the rules ``only_others`` cover, and those ``unknown``, which no
    scenario played covers and which the report doesn't say the others cover."""
    if played >= scenarios:
        return None
    whose = "The run" if runs == 1 else "The runs"
    said = f"{whose} played {played} of the package's {counted(scenarios, 'scenario')}."
    if only_others:
        names = listed([f"`{one}`" for one in only_others])
        said += (f" Only the others cover {names}, so "
                 + ("it isn't" if len(only_others) == 1 else "they aren't") + " listed.")
    if unknown:
        names = listed([f"`{one}`" for one in unknown])
        said += (f" No scenario played covers {names}, and the report doesn't record which of "
                 "the others do, so " + ("it isn't" if len(unknown) == 1 else "they aren't")
                 + " listed.")
    return {"played": played, "scenarios": scenarios, "only_others_cover": list(only_others),
            "coverage_unknown": list(unknown), "said": said}


def _not_applied(name: str, covered_by: Sequence[str], of_clean: bool,
                 applied_on: Sequence[str]) -> dict[str, Any]:
    whose = " of the unmodified agent" if of_clean else ""
    elsewhere = (f" It applied on the fault {'version' if len(applied_on) == 1 else 'versions'} "
                 f"{listed([f'`{one}`' for one in applied_on])}, so the rule does apply where "
                 "its situation arises, and the unmodified agent is still untested on it."
                 if applied_on else "")
    held = {"kind": RULE_NOT_APPLIED, "requirement": name, "covered_by": list(covered_by),
            **({"applied_on": list(applied_on)} if of_clean else {})}
    if not covered_by:
        return {**held,
                "said": f"`{name}` applied to no conversation{whose}, so nothing tested it."
                        + elsewhere,
                "do": "Add a scenario that creates the situation it covers, with the rule in the "
                      "scenario's `covers`, and run it."}
    scenarios = listed([f"`{one}`" for one in covered_by])
    return {**held,
            "said": f"`{name}` applied to no conversation{whose}, so nothing tested it, though "
                    f"{scenarios} {'covers' if len(covered_by) == 1 else 'cover'} it."
                    + elsewhere,
            "do": "Rewrite the scenario so it creates the situation the rule covers, or add one "
                  "that does, and run it."}


def _never_triggered(one: Mapping[str, Any]) -> dict[str, Any]:
    rules = listed([f"`{name}`" for name in one["requirements"]]).replace(" and ", " or ")
    which = "that rule" if len(one["requirements"]) == 1 else "those rules"
    return {"kind": FAULT_NEVER_TRIGGERED, "agent_version": one["agent_version"],
            "requirements": list(one["requirements"]), "conversations": one["conversations"],
            "runs": list(one["runs"]),
            "said": f"The injected fault `{one['agent_version']}` never triggered on {rules} in "
                    f"its {counted(one['conversations'], 'conversation')}, so nothing shows "
                    f"whether {which} would detect it.",
            "do": "Change the fault so the agent does break the rule, as the mutation-testing "
                  "skill describes, play one conversation and read it to see the fault "
                  "triggered, then play it again."}


def _trigger_unknown(one: Mapping[str, Any]) -> dict[str, Any]:
    rules = listed([f"`{name}`" for name in one["requirements"]])
    return {"kind": TRIGGER_UNKNOWN, "agent_version": one["agent_version"],
            "requirements": list(one["requirements"]), "conversations": one["conversations"],
            "runs": list(one["runs"]),
            "said": f"Whether the injected fault `{one['agent_version']}` triggered on {rules} "
                    f"isn't known on {counted(one['conversations'], 'conversation')}, so none of "
                    "them counts as a detection.",
            "do": TRIGGER_UNKNOWN_DO}


def _not_detected(one: Mapping[str, Any], package: str) -> dict[str, Any]:
    name, version = one["requirement"], one["agent_version"]
    judge = " and ".join(f"`evenwhen judge --package {shlex.quote(package)} --run "
                         f"{shlex.quote(run)}`" for run in one["runs"])
    return {"kind": FAULT_NOT_DETECTED, "requirement": name, "agent_version": version,
            "triggered": one["triggered"], "detected": one["detected"], "runs": list(one["runs"]),
            "said": f"`{name}` missed the injected fault `{version}`: it triggered on "
                    f"{counted(one['triggered'], 'conversation')} and was detected on "
                    f"{one['detected']}.",
            "do": "Read those conversations, rewrite the rule or its code so it catches the "
                  f"fault, then judge the fault's run again: {judge}."}


def _without_fault(rules: Sequence[str], faults: bool) -> dict[str, Any]:
    names = listed([f"`{one}`" for one in rules])
    return {"kind": RULES_WITHOUT_FAULT, "requirements": list(rules),
            "said": (f"No injected fault breaks {names}, so nothing shows "
                     f"{'it' if len(rules) == 1 else 'they'} would detect one."
                     if faults else
                     f"No run here has an injected fault, so nothing shows whether {names} would "
                     "detect one."),
            "do": "Make a version of the agent that breaks each, as the mutation-testing skill "
                  "describes, play it with `evenwhen run --mutant-of <version> --breaks <rule>`, "
                  "and measure it here with the other runs."}


def _left(run: str, scenario: str, one: Mapping[str, Any], package: str) -> dict[str, Any]:
    quote = one.get("quote") or {}
    words = quote.get("words") if isinstance(quote, Mapping) else quote
    play = (f"`evenwhen run --package {shlex.quote(package)} --scenarios "
            f"{shlex.quote(scenario)} --out-dir <new run>`")
    return {"kind": LEFT_ITS_SCENARIO, "run": run, "conversation_id": one["conversation_id"],
            "scenario": scenario, "quote": quote,
            "said": f"Conversation `{one['conversation_id']}` didn't test `{scenario}`: the "
                    f"simulated user left its scenario (“{words}”) and never reached "
                    "the situation it is about.",
            "do": f"Play the scenario again, with the run's other options: {play}."}
