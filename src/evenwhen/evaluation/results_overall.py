"""The Results section of the results report: the overall figures, the flag rate by rule, the flags
new against an earlier version, the answers changed since the last judging, and the quality
metrics."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from evenwhen.core.report_format import counted
from evenwhen.evaluation.document import (
    Break,
    Caption,
    Code,
    Column,
    Figure,
    Fold,
    Heading,
    Opens,
    Para,
    Series,
    Table,
    Words,
)
from evenwhen.evaluation.new_flags import (
    ADVISED_PER_SCENARIO,
    NEVER_PLAYED,
    NO_CALL,
    REFUSED,
    WENT_THROUGH,
)
from evenwhen.evaluation.report_readers import judge_answered
from evenwhen.evaluation.results_by_rule import by_rule, evidence
from evenwhen.evaluation.results_figures import (
    NEARLY_EVERY,
    earlier_metric_figures,
    flags_on,
    nearly_every,
    rate_rows,
)
from evenwhen.evaluation.results_format import ANSWERS, Labels, code_words, of, per_scenario
from evenwhen.evaluation.results_run import Run
from evenwhen.package.metrics import FAULTS_SAID, figure_rows, said_of
from evenwhen.package.outcomes import CODE

#: Whether the tool call a flag rests on went through, as the New flags table says it.
_WENT_THROUGH = {WENT_THROUGH: "Yes", REFUSED: "No", NO_CALL: "Doesn't apply"}

#: The words a figure names its two sides by.
EARLIER, THIS = "Earlier version", "This version"


def _overall_row(name: str, ran: Run, field: Any) -> list[Words]:
    return [name, *([field(ran.was)] if ran.was is not None else []), field(ran.now)]


def _overall(ran: Run, labels: Labels) -> list[Any]:
    columns = [Column("Measure"), *([Column(EARLIER, True)] if ran.was is not None else []),
               Column(THIS, True)]
    two_passes = ran.kept_by is not None
    rows = [_overall_row("Flags per conversation", ran, lambda one: f"{one.per_conversation:.2f}"),
            _overall_row("Conversations with no flag", ran,
                         lambda one: of(one.no_flag, one.conversations)),
            _overall_row("Flag rate, two-pass and code" if two_passes else "Flag rate", ran,
                         lambda one: of(one.flags, one.applied, 1)),
            *([_overall_row("Flag rate, first pass and code", ran,
                            lambda one: of(one.first_pass, one.applied, 1))]
              if two_passes else []),
            _overall_row("Flags from code checks", ran, lambda one: f"{one.by_code:,}"),
            *([_overall_row("First-pass flags rejected by the second pass", ran,
                            lambda one: f"{one.rejected:,}")] if two_passes else []),
            *([_overall_row("First-pass flags not re-read", ran,
                            lambda one: f"{one.not_re_read:,}")]
              if ran.now.not_re_read or (ran.was and ran.was.not_re_read) else []),
            *([_overall_row("Flags from the audio judge, experimental and not counted", ran,
                            lambda one: f"{one.experimental:,}")]
              if ran.now.experimental or (ran.was and ran.was.experimental) else [])]
    marked = nearly_every(ran)
    if marked:
        rows.append(_overall_row("Flags on rules that apply to nearly every conversation", ran,
                                 lambda one: of(flags_on(one, marked), one.flags)))
    if ran.comparison is not None:
        rows.append(["Words the agent says per conversation",
                     f"{ran.comparison['baseline']['agent_words_per_conversation']:,}",
                     f"{ran.comparison['candidate']['agent_words_per_conversation']:,}"])
    caption = "Overall figures for this version."
    if ran.comparison is not None:
        now, was = (set(ran.comparison["candidate"]["conversations"]),
                    set(ran.comparison["baseline"]["conversations"]))
        caption = ("This version and the earlier version, on the same "
                   f"{counted(len(now), 'scenario')}." if now == was
                   else f"This version on {counted(len(now), 'scenario')} and the earlier "
                        f"version on {counted(len(was), 'scenario')}, {len(now & was)} of them "
                        "shared.")
    return [labels.sub("Overall"), Table(columns, rows), Caption(labels.table(), caption),
            *([_nearly_every_said(ran, marked)] if marked else [])]


def _nearly_every_said(ran: Run, marked: Sequence[str]) -> Para:
    """Which rules apply to nearly every conversation, what makes them so, and that their flags
    still count."""
    one = len(marked) == 1
    whose = "its" if one else "each rule's"
    return Para([*code_words(marked), f" {'applies' if one else 'apply'} to nearly every "
                 f"conversation: {whose} code has no condition "
                 "beyond the agent saying something or calling a tool, and "
                 f"{'it' if one else 'each'} applied to at least {NEARLY_EVERY}% of the "
                 "conversations. A rule like this is a catch-all: its flags can be about anything "
                 "the agent says, and "
                 "they tend to rise the more it says. They still count in every figure above."
                 + (" Compare the words per conversation before reading a change in them as a "
                    "change in the agent." if ran.comparison is not None else "")])


def _rates(ran: Run, labels: Labels) -> list[Any]:
    series = [*([Series(EARLIER, "first")] if ran.was is not None else []),
              Series(THIS, "second")]
    rows = rate_rows(ran)
    if not rows:
        return [labels.sub("Flag rate by rule"), Para("No rule has a flag.")]
    second = "after the second pass " if ran.kept_by else ""
    return [labels.sub("Flag rate by rule"),
            Figure(series, rows, f"Flag rate {second}by rule, with 95 percent Wilson intervals. "
                                 "The data is in the appendix.", "With 95% Wilson CI"),
            Caption(labels.figure(), f"Flag rate {second}by rule, as a share of the conversations "
                                     "where the rule applied. Rules with no flags are left out. "
                                     "The data is in the appendix.")]


def _opens(flag: Mapping[str, Any]) -> Opens:
    return Opens(str(flag["scenario"]), str(flag["conversation_id"]))


def _new_flags(ran: Run, labels: Labels) -> list[Any]:
    held = ran.comparison
    new = [*held["new_code_flags"], *held["new_flags"]]
    columns = [Column("Rule", name=True), Column("Scenario", name=True), Column("Found by"),
               Column("Tool call went through")]

    def rows(flags: Sequence[Mapping[str, Any]]) -> list[list[Words]]:
        return [[[Code(one["requirement"])], [_opens(one)],
                 "Code check" if one["decided_by"] == CODE else "LLM judge",
                 _WENT_THROUGH[one["tool_call"]]] for one in flags]

    behind = held["baseline"]["conversations"]
    thin = behind and max(behind.values()) < ADVISED_PER_SCENARIO
    blocks: list[Any] = [labels.sub("New flags")]
    if new:
        blocks.append(Para(f"{counted(len(new), 'flag is', 'flags are')} on a rule and scenario "
                           "where the earlier version had none."
                           + (f" With only {per_scenario(behind)} on the earlier version, some "
                              "of these may be existing behaviour that didn't happen to appear "
                              f"before: about {ADVISED_PER_SCENARIO} per scenario makes that "
                              "less likely." if thin else "")))
        blocks += [Table(columns, rows(new)),
                   Caption(labels.table(), "Flags on a rule and scenario with none on the earlier "
                                           "version. A code-check flag is compared with the "
                                           "earlier version's code-check flags alone. The last "
                                           "column is from the recorded result of the tool call "
                                           "the flag rests on, and doesn't apply to a flag on "
                                           "anything else, such as what the agent said or the "
                                           "records at the end. Each flag's evidence is under "
                                           "its rule below.")]
    else:
        blocks.append(Para("No flag is new: each is on a rule and scenario where the earlier "
                           "version also had one."))
    if held["no_baseline"]:
        unplayed = sum(1 for one in held["no_baseline"] if one["why"] == NEVER_PLAYED)
        blocks += [Para(f"{counted(len(held['no_baseline']), 'more flag is', 'more flags are')} "
                        f"on a rule and scenario the earlier version has nothing on, so they can't "
                        "be called new" + (f": it never played {unplayed} of them." if unplayed
                                        else ".")),
                   Table(columns, rows(held["no_baseline"])),
                   Caption(labels.table(), "Flags with nothing on the earlier version to compare "
                                           "them with.")]
    return blocks


def _changed(ran: Run, labels: Labels) -> list[Any]:
    changed = ran.report.get("changed")
    if not changed or not changed["outcomes"]:
        return []

    def side(held: Mapping[str, Any]) -> list[Any]:
        words: list[Any] = [ANSWERS.get(held["outcome"], str(held["outcome"]))]
        for flag in held["flags"][:1]:
            words += [Break(), *evidence(flag)]
        return words

    return [labels.sub("Changes since this run was last judged"),
            Para(f"{counted(len(changed['outcomes']), 'answer')} "
                 f"{'differs' if len(changed['outcomes']) == 1 else 'differ'} from "
                 f"{changed['from']} as "
                 "it stood before this judging. Check that each is a change the rewrite was meant "
                 "to make: a change elsewhere means the new wording reaches further than "
                 "intended."),
            Table([Column("Rule", name=True), Column("Scenario", name=True), Column("Before"),
                   Column("Now")],
                  [[[Code(one["requirement"])], [_opens(one)], side(one["before"]),
                    side(one["after"])] for one in changed["outcomes"]]),
            Caption(labels.table(), "Answers that differ from the last judging.")]


_METRIC_COLUMNS = (Column("Metric"), Column("Unit"), Column("Mean", True), Column("Median", True),
                   Column("90th percentile", True), Column("Maximum", True),
                   Column("Conversations", True), Column("Items", True))


def _metric_table(figures: Sequence[Mapping[str, Any]]) -> Table:
    return Table(_METRIC_COLUMNS, [[[Code(metric)], unit, *rest]
                                   for metric, unit, *rest in figure_rows(figures)])


def quality_metrics(found: Mapping[str, Any] | None, labels: Labels) -> list[Any]:
    """A run's quality metrics: each over the run, each metric whose code raised an error, then each
    by scenario and manner."""
    if not found:
        return []
    groups: list[Any] = []
    for key, name in (("scenario", "By scenario"), ("manner", "By manner")):
        for group in found.get(f"by_{key}") or ():
            groups += [Heading(4, f"{name}: {' '.join(str(group[key]).split())}"),
                       _metric_table(group["figures"])]
    faults = found.get("faults") or ()
    return [labels.sub("Quality metrics"), Para(said_of(found)), _metric_table(found["figures"]),
            Caption(labels.table(), "Quality metrics over the run."),
            *([Para(FAULTS_SAID),
               Table([Column("Metric"), Column("Where"), Column("Error"),
                      Column("Conversations", True)],
                     [[[Code(one["metric"])], [Code(one["where"])], one["error"],
                       str(one["conversations"])] for one in faults]),
               Caption(labels.table(), "Metrics whose code raised an error.")] if faults else []),
            *([Fold(3, "Quality metrics, by scenario and manner", groups)] if groups else [])]


def _earlier_metrics(ran: Run, labels: Labels) -> list[Any]:
    """The same metrics over the earlier version's conversations, where a page compares two
    versions and the earlier one's reports hold any."""
    figures = earlier_metric_figures(ran)
    if figures is None:
        return []
    return [_metric_table(figures),
            Caption(labels.table(), "The same metrics on the earlier version.")]


def results(ran: Run, labels: Labels) -> list[Any]:
    second = (" A flag from the LLM judge counts where the second pass confirmed it or hasn't "
              "re-read it." if ran.kept_by else "")
    compared = (" Rule-level p-values are two-sided Fisher exact tests, and the interval on flags "
                "per conversation comes from resampling conversations."
                if ran.comparison is not None else "")
    found_by = ("a code check or from the LLM judge" if judge_answered(ran.report)
                else "a code check")
    if any(one.experimental for one in ran.flags):
        found_by += (", or from the audio judge, whose flags are experimental and counted apart "
                     "from the others")
    return [labels.heading("Results"),
            Para("A flag means a rule looks broken in a conversation. It comes from "
                 f"{found_by}.{second} A flag rate is a share of the conversations "
                 f"where the rule applied.{compared}"),
            *_overall(ran, labels), *_rates(ran, labels),
            *(_new_flags(ran, labels) if ran.comparison is not None else []),
            *by_rule(ran, labels), *_changed(ran, labels),
            *quality_metrics(ran.report.get("metrics"), labels), *_earlier_metrics(ran, labels)]
