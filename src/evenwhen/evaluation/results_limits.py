"""What limits the results report: what was not tested or could not be decided, how far to trust the
flags, and the limitations.

**What the limitations say** is generated from the run's numbers and facts alone, each only where
it's true. They state no cause."""
from __future__ import annotations

import shlex
from collections.abc import Mapping, Sequence
from typing import Any

from evenwhen.core.endings import TOOLS_ADDED, how
from evenwhen.core.report_format import counted, listed
from evenwhen.episodes.reported_system import NO_SPANS_EXPORTED
from evenwhen.evaluation import untested
from evenwhen.evaluation.document import (
    Caption,
    Code,
    Column,
    Items,
    Opens,
    Para,
    Strong,
    Table,
    Words,
)
from evenwhen.evaluation.judge_setup import reader_name, reasoning_not_reported
from evenwhen.evaluation.new_flags import ADVISED_PER_SCENARIO
from evenwhen.evaluation.report_readers import judge_answered
from evenwhen.evaluation.report_text import approval_said
from evenwhen.evaluation.results_by_rule import AMBIGUOUS_COLUMNS, ambiguous_row
from evenwhen.evaluation.results_figures import (
    NEARLY_EVERY,
    ambiguous_groups,
    applied_count,
    cant_tell_answers,
    code_errors,
    nearly_every,
    not_played_planned,
    pending_answers,
    rules_scenarios_missed,
    scenario_counts,
    truncated_undecided,
)
from evenwhen.evaluation.results_format import (
    Labels,
    code_words,
    of,
    pct,
    per_scenario,
    sentence,
    without_who,
)
from evenwhen.evaluation.results_head import judged_by
from evenwhen.evaluation.results_run import Run
from evenwhen.package.metrics import faults_counted

#: Below this many conversations, a rule's interval is too wide to read much from.
THIN = 5


def _spans(text: str) -> list[Any]:
    """``text`` as words, each stretch between backticks a :class:`Code`."""
    return [Code(part) if at % 2 else part for at, part in enumerate(text.split("`")) if part]


def _ambiguous_group_row(group: Sequence[tuple[Mapping[str, Any], Mapping[str, Any]]]
                         ) -> list[Words]:
    """One set of ambiguous answers on the same words: the rule, how many, the conversations and,
    as the first of them gives them, the words and the two interpretations."""
    first, *_ = [ambiguous_row(episode, row) for episode, row in group]
    opens: list[Any] = []
    for at, (episode, _) in enumerate(group):
        opens += [*([", "] if at else []),
                  Opens(str(episode["scenario"]), str(episode["conversation_id"]))]
    return [[Code(group[0][1]["requirement"])], first[1], f"{len(group)}", opens, *first[2:]]


def undecided(ran: Run, labels: Labels) -> list[Any]:
    report = ran.report
    blocks: list[Any] = [labels.heading("Not tested and could not decide")]
    left = untested.of_run(ran.run, report, (ran.lineage or {}).get("run_id"))
    if ran.customer is not None:
        left = left.without_commands()
    blocks += [labels.sub(untested.HEADING),
               Items([_spans(line.removeprefix("- "))
                      for line in (left.lines()[:-1] if left.played else left.lines())]),
               *([Para(_spans(left.played["said"]))] if left.played else [])]
    blocks += _missed(ran, left, labels)
    blocks += _ambiguous(report, labels)
    blocks += _cant_tell(report, labels)
    blocks += _truncated(report, labels)
    blocks += _errors(report, labels)
    blocks += _waiting(report, labels)
    unplayed = not_played_planned(report)
    if unplayed:
        blocks += [labels.sub("Conversations not played"), *not_played_table(unplayed, labels)]
    return blocks


def _missed(ran: Run, left: untested.Untested, labels: Labels) -> list[Any]:
    """The rules their scenarios mostly didn't test, leaving out those ``left`` lists as applying
    to no conversation."""
    missed = rules_scenarios_missed(ran, [one["requirement"] for one in left.items
                                          if one["kind"] == untested.RULE_NOT_APPLIED])
    if not missed:
        return []
    return [labels.sub("Rules their scenarios mostly didn't test"),
            Para("Each of these has scenarios written to test it, and applied to fewer than "
                 "half of their conversations. If the rule forbids something, that can just "
                 "mean the agent stayed away from it. If the rule is a duty, the scenario "
                 "isn't reaching the situation the duty is about, so rewrite the scenario."),
            Table([Column("Rule", name=True), Column("Applied on its scenarios", True),
                   Column("Applied overall", True)],
                  [[[Code(name)], of(covered["came_up"], covered["conversations"]),
                    of(applied_count(rule), rule["played"])] for name, covered in missed
                   for rule in [ran.now.rules[name]]]),
            Caption(labels.table(), "Rules that mostly didn't apply where they were meant "
                                    "to be tested.")]


def _ambiguous(report: Mapping[str, Any], labels: Labels) -> list[Any]:
    ambiguous = ambiguous_groups(report)
    if not ambiguous:
        return []
    return [labels.sub("Ambiguous answers"),
            Para("The LLM judge could read the rule two ways, and the answer depends on "
                 "which is meant. Answers on the same words of the same rule are one row, "
                 "with the most answers first, and rewriting those words settles them all. "
                 "Pick one interpretation and rewrite the rule's statement to say it."),
            Table([Column("Rule", name=True), Column("The words"), Column("Answers", True),
                   Column("Scenarios"), *AMBIGUOUS_COLUMNS[2:]],
                  [_ambiguous_group_row(group) for group in ambiguous]),
            Caption(labels.table(), "Words of a rule that leave its answer open. Each "
                                    "rule's section has every answer's interpretations.")]


def _cant_tell(report: Mapping[str, Any], labels: Labels) -> list[Any]:
    cant_tell = cant_tell_answers(report)
    if not cant_tell:
        return []
    return [labels.sub("Can't tell"),
            Para("Nothing the run recorded settles these."),
            Table([Column("Rule", name=True), Column("Scenario", name=True),
                   Column("Why")],
                  [[[Code(row["requirement"])],
                    [Opens(str(episode["scenario"]), str(episode["conversation_id"]))],
                    without_who(str(row.get("reason") or ""))]
                   for episode, row in cant_tell]),
            Caption(labels.table(), "Answers nothing could settle.")]


def _truncated(report: Mapping[str, Any], labels: Labels) -> list[Any]:
    cut = truncated_undecided(report)
    if not any(rules for _, rules in cut):
        return []
    return [labels.sub("Truncated conversations"),
            Para("The test stopped these before they ended. The rest of the conversation "
                 "might have changed these answers, so they are left undecided."),
            Table([Column("Scenario", name=True), Column("How it was stopped"),
                   Column("Rules left undecided")],
                  [[[Opens(str(episode["scenario"]), str(episode["conversation_id"]))],
                    sentence(how(episode["truncated"])), code_words(rules)]
                   for episode, rules in cut if rules]),
            Caption(labels.table(), "Rules a truncated conversation left undecided.")]


def _errors(report: Mapping[str, Any], labels: Labels) -> list[Any]:
    errors = code_errors(report)
    if not errors:
        return []
    return [labels.sub("Errors in the package's code"),
            Table([Column("Rule"), Column("Scenario"), Column("Where"), Column("Error")],
                  [[[Code(row["requirement"])],
                    [Opens(str(episode["scenario"]), str(episode["conversation_id"]))],
                    [Code(str(row["fault"].get("where") or "?"))],
                    str(row["fault"]["error"])] for episode, row in errors]),
            Caption(labels.table(), "Rules whose code raised an error.")]


def _waiting(report: Mapping[str, Any], labels: Labels) -> list[Any]:
    waiting = pending_answers(report)
    if not waiting:
        return []
    return [labels.sub("Still waiting for an answer"),
            Table([Column("Rule"), Column("Scenario")],
                  [[[Code(row["requirement"])],
                    [Opens(str(episode["scenario"]), str(episode["conversation_id"]))]]
                   for episode, row in waiting]),
            Caption(labels.table(), "Rules whose prompts haven't been answered yet.")]


def not_played_table(unplayed: Sequence[Mapping[str, Any]], labels: Labels) -> list[Any]:
    """The planned conversations ``unplayed``, each with why."""
    return [Table([Column("Scenario"), Column("Why")],
                  [[[Code(str(one["scenario"]))],
                    sentence(str(one["why"]).removeprefix("not played: "))]
                   for one in unplayed]),
            Caption(labels.table(), "Conversations the run planned and didn't play.")]


def _calibrate_command(ran: Run) -> str:
    package = (ran.report.get("package") or {}).get("path") or "<package>"
    return (f"evenwhen calibrate --package {shlex.quote(str(package))} "
            f"--run {shlex.quote(str(ran.run))}")


def _recall_row(name: str, held: Mapping[str, Any]) -> list[Words]:
    if not held.get("of"):
        return [name, "Not measured", "No injected fault triggered where this could detect it"]
    interval = held.get("interval")
    bounds = (f", 95% CI {pct(interval['lower'])} to {pct(interval['upper'])}"
              if interval else "")
    result = (f"{held['detected']} of {held['of']}"
              + (f" ({pct(held['rate'])}{bounds})" if held.get("rate") is not None else ""))
    return [name, result,
            f"{counted(held['faults'], 'fault')}, {counted(held['scenarios'], 'scenario')}"]


def _agreement_rows(one: Mapping[str, Any]) -> list[list[Words]]:
    def row(name: str, held: Mapping[str, Any], basis: str) -> list[Words]:
        if not held.get("of"):
            return [name, "Not measured", basis]
        interval = held.get("interval")
        bounds = (f", 95% CI {pct(interval['lower'])} to {pct(interval['upper'])}"
                  if interval else "")
        return [name, f"{pct(held['rate'])} ({held['count']} of {held['of']}{bounds})", basis]

    reader = one["annotator"]
    rows = [row(f"Agreement with {reader} on flags", one["flags"],
                f"{counted(one['flags_not_labelled'], 'flag')} not labelled"),
            row(f"Agreement with {reader} on non-flags", one["non_flags"], "Labelled sample")]
    if one.get("kappa") is not None:
        rows.append([f"Cohen's kappa with {reader}", f"{one['kappa']:.2f}",
                     "Over the five answers"])
    return rows


def trust(ran: Run, labels: Labels) -> list[Any]:
    figures = ran.report.get("judging_error")
    blocks: list[Any] = [labels.heading("How far to trust the flags")]
    if not figures:
        measures: list[Any] = (["A calibration"] if ran.customer is not None
                               else [Code(_calibrate_command(ran))])
        blocks += [Para(["Recall and agreement with an annotator haven't been measured for this "
                         "package version under this judge. ", *measures,
                         " measures them, over runs of the agent and of versions with injected "
                         "faults."])]
    else:
        score = figures["mutation_score"]
        blocks += [Para(f"Measured for this package version under "
                        f"{reader_name(figures)} before this run was judged."),
                   Table([Column("Measure"), Column("Result", True), Column("Basis")],
                         [_recall_row("Recall on injected faults, code checks", score["code"]),
                          _recall_row("Recall on injected faults, LLM judge", score["judge"]),
                          *(row for one in figures.get("agreement") or ()
                            for row in _agreement_rows(one))]),
                   Caption(labels.table(), "Recall covers the faults that were injected, not every "
                                           "way the agent could break a rule. An annotator is a "
                                           "reference and not ground truth.")]
    approval = ran.report.get("approval")
    blocks.append(Para(f"This package version is {approval_said(approval)}."
                       if approval is not None else
                       "No one has approved this package version. Approval is optional and "
                       "blocks nothing." if ran.customer is not None else
                       ["No one has approved this package version with ",
                        Code("evenwhen approve"), ". Approval is optional and blocks nothing."]))
    return blocks


def limitations(ran: Run, labels: Labels) -> list[Any]:
    """Facts about this run that limit what it can show, each only where it's true."""
    report = ran.report
    items: list[Words] = []

    def add(lead: str, *words: Any) -> None:
        items.append([Strong(lead), " ", *words])

    counts = scenario_counts(report)
    if counts:
        add("Small sample.", f"This version has {per_scenario(counts)}, so a problem that shows "
                             "only some of the time can be missed.")
    add("Simulated conversations.", "Flag rates describe these scenarios and the simulated user "
                                    "playing them, not your production traffic.")
    thin_rules = [name for name, rule in ran.now.rules.items() if 0 < applied_count(rule) < THIN]
    if thin_rules:
        add("Thin rules.", f"{counted(len(thin_rules), 'rule')} applied to fewer than {THIN} "
                           "conversations, so their rates are imprecise.")
    _second_pass_limitations(ran, add)
    if report.get("sample"):
        add("A sample of pairs.", f"Only the pairs of sample {report['sample']} were asked, and "
                                  "no code check ran on them.")
    if report.get(TOOLS_ADDED):
        add("Tool descriptions.", "Every prompt gave the LLM judge the tools' descriptions.")
    if ran.comparison is not None:
        _comparison_limitations(ran, add)
    played = (report["run_summary"]["played"] if report.get("run_summary")
              else len(report["conversations"]))
    planned = report["run_summary"]["planned"] if report.get("run_summary") else played
    if played < planned:
        add("Conversations not played.", f"{played} of the {planned} planned conversations were "
                                         "played.")
    cut = (report.get("truncated") or {})
    truncated = sum(cut.values()) if cut else 0
    if truncated:
        add("Truncated conversations.", f"{counted(truncated, 'conversation')} stopped before "
                                        "ending and were judged on what came before the stop.")
    brief = report.get("brief_check")
    if brief is None:
        add("No brief check.", "Nothing checked that the simulated user kept to its brief.")
    elif brief["not_followed"] or brief["undecided"]:
        add("Simulated users off brief.",
            f"The brief check found the simulated user left its brief on "
            f"{counted(brief['not_followed'], 'conversation')} and couldn't tell on "
            f"{brief['undecided']}.")
    mutant = report.get("mutant") or {}
    for one in mutant.get("not_decided") or ():
        add("Could hide a flag.", f"{_hidden_where(one)}: {one['why']}.")
    system = report.get("system_under_test") or {}
    if system.get("why") == NO_SPANS_EXPORTED:
        add("No spans.", "The agent exported no spans, so ",
            *([Code("--agent-version")] if ran.customer is None
              else ["the version named for the run"]),
            " is the only record of what it runs.")
    for judge in reasoning_not_reported(report.get("cost") or {}):
        add("No reasoning reported.", f"{judge} was asked to reason, but its calls reported no "
                                      "reasoning, so the model may not reason.")
    if nearly_every(ran):
        add("Rules that apply to nearly every conversation.",
            f"The mark rests on these {counted(ran.now.conversations, 'conversation')}. On a small "
            f"run a narrower rule can reach {NEARLY_EVERY}%, and a rule near that line can change "
            "between runs.")
    faulted = faults_counted(report.get("metrics"))
    if faulted:
        add("Errors in metrics.", f"The code of {faulted} raised an error on some conversations, "
                                  "so those conversations aren't in its figures.")
    if ran.lineage.get("carried"):
        add("Conversations recorded elsewhere.",
            f"These conversations were played in run {ran.lineage['carried'].get('run_id')} and "
            "judged here, so the model cost doesn't include playing them.")
    return [labels.heading("Limitations"), Items(items)]


def _second_pass_limitations(ran: Run, add: Any) -> None:
    report = ran.report
    if ran.kept_by is None:
        if ran.annotators:
            add("Two second passes.", f"This run has second passes by "
                                      f"{listed(list(ran.annotators))}, so these figures count "
                                      "every first-pass flag.",
                *([" ", Code("evenwhen report --second-pass"), " names the one to read through."]
                  if ran.customer is None else []))
        elif not report.get("sample") and judge_answered(report):
            add("No second pass.", "Each flag from the LLM judge rests on one read of the "
                                   "conversation.")
    else:
        add("The second pass reads flags only.", "It re-read the LLM judge's flags and nothing the "
                                                 "judge didn't flag, so it can remove a false flag "
                                                 "but can't find one the first pass missed.")
        if ran.now.not_re_read:
            add("Flags not re-read.", f"The second pass didn't re-read "
                                      f"{counted(ran.now.not_re_read, 'flag')}. They count as "
                                      "flags.")


def _hidden_where(one: Mapping[str, Any]) -> str:
    """What leaves a fault's rule undecided, by its rule and its conversation's scenario."""
    return " on ".join(str(one[key]) for key in ("requirement", "scenario") if key in one)


def _comparison_limitations(ran: Run, add: Any) -> None:
    held = ran.comparison
    behind = held["baseline"]["conversations"]
    if behind and max(behind.values()) < ADVISED_PER_SCENARIO:
        add("Thin earlier version.", f"The earlier version has only {per_scenario(behind)}, so a "
                                     "problem that shows only some of the time can be missing "
                                     "from it and look new here. Play about "
                                     f"{ADVISED_PER_SCENARIO} per scenario on it.")
    add("Many tests at once.", f"The rule-level tests aren't corrected for testing "
                               f"{counted(len(ran.now.rules), 'rule')} at once, so about 1 in 20 "
                               "can reach p < 0.05 by chance.")
    now, was = held["candidate"]["judged_by"], held["baseline"]["judged_by"]
    if now != was:
        def who(names: Sequence[str]) -> str:
            return listed([judged_by(one) for one in names]) or "code checks alone"

        add("Different judges.", f"This version was judged by {who(now)} and the earlier version "
                                 f"by {who(was)}, so a change can come from the judge and not the "
                                 "agent.")
    protocols = {str(report.get("prompt_version")) for _, _, report in ran.was.judged}
    protocols.add(str(ran.report.get("prompt_version")))
    if len(protocols) > 1:
        add("Different prompts.", f"The two versions were judged under different prompt versions, "
                                  f"{listed(sorted(protocols))}, so a change can come from the "
                                  "prompt and not the agent.")
    apart = list(dict.fromkeys(one["requirement"] for one in held["left_out"]))
    if apart:
        add("Rules on one side.", *code_words(apart), " exist on one version only, so they "
            "aren't compared.")
    if held["baseline_scenarios_not_played"]:
        unplayed = counted(len(held["baseline_scenarios_not_played"]), "scenario")
        add("Scenarios not replayed.", f"This version didn't play {unplayed} the earlier version "
                                       "did.")
