"""Two runs side by side as text: which pass their flags are counted after, the audio judge's
flags, and the tables of outcomes, rules that applied and quality metrics."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from evenwhen.core.contracts import EXPERIMENTAL_MEANS
from evenwhen.core.report_format import listed
from evenwhen.evaluation.report import OUTCOMES
from evenwhen.evaluation.report_text import ANSWER_SAID
from evenwhen.package import metrics as quality_metrics


def flags_counted(second_pass: Mapping[str, Any] | None) -> str:
    """Which pass a comparison's flags come from, as a sentence: the second pass ``second_pass``
    names, with what it came to on each side's flags from the LLM judge, or the judge's own
    where there is none."""
    if second_pass is None:
        return "Flags are counted as the judge gave them, with no second pass."

    def side(came_to: Mapping[str, int]) -> str:
        return (f"{came_to['confirmed']} confirmed, {came_to['rejected']} rejected, "
                f"{came_to['not_re_read']} not re-read")

    return (f"Flags are counted after the second pass by {second_pass['annotator']}: a flag from "
            "the LLM judge counts if the second pass confirmed it or hasn't re-read it, and takes "
            "the second pass's answer if it rejected it. A flag from a code check always counts. "
            f"Left: {side(second_pass['left'])}. Right: {side(second_pass['right'])}.")


def models_differ_said(differ: Sequence[Mapping[str, Any]]) -> list[str]:
    """The lines a comparison opens with where its two sides were judged on different models
    (:func:`~evenwhen.evaluation.models_run_on.models_differ`), saying which stages differ and on
    which models; nothing where none does."""
    if not differ:
        return []
    stages = listed([f"the {one['stage']} is {one['left'] or 'none'} on the left and "
                     f"{one['right'] or 'none'} on the right" for one in differ])
    return [f"Not like for like: these were judged on different models. {stages[0].upper()}"
            f"{stages[1:]}. A difference below may come from the models rather than the agent.",
            ""]


def experimental_sides_said(experimental: Mapping[str, int]) -> list[str]:
    """The line a comparison prints of each side's flags from the audio judge, which it counts as
    can't tell; nothing where neither side has one."""
    if not any(experimental.values()):
        return []
    return [f"Flags from the audio judge are experimental, so this comparison counts them as "
            f"can't tell: {experimental['left']} on the left, {experimental['right']} on the "
            f"right. {EXPERIMENTAL_MEANS}"]


def render_comparison(comparison: Mapping[str, Any]) -> str:
    """Two runs side by side, as ``compare`` prints them: how many answers each left undecided,
    how its flags were counted, which run's agent has a fault injected, each rule's answers and
    each scenario's rules that applied on each side, and each side's quality metrics."""
    answers = " / ".join([*(ANSWER_SAID[one] for one in OUTCOMES), "system failed"])

    lines = [f"# Two runs side by side: {comparison['left']['package_name']}", "",
             *models_differ_said(comparison["models_differ"]),
             f"Undecided: {comparison['left']['not_decided']} on the left, "
             f"{comparison['right']['not_decided']} on the right.", "",
             flags_counted(comparison.get("second_pass")),
             *experimental_sides_said(comparison.get("experimental") or {}), ""]
    for side in ("left", "right"):
        mutant = comparison[side]["mutant"]
        if mutant is not None:
            lines += [f"The {side} run's agent, {mutant['agent_version']}, is a copy of "
                      f"{mutant['of']} with a fault injected on purpose to break "
                      f"{listed(mutant['breaks'])}.", ""]
    lines += [f"| Rule | Left: {answers} | Right: {answers} |", "|---|---|---|"]

    def cell(value: Mapping[str, int] | None) -> str:
        return "—" if value is None else " / ".join(
            str(value[one]) for one in [*OUTCOMES, "system failed"])

    for row in comparison["requirements"]:
        lines.append(f"| {row['requirement']} | {cell(row['left'])} | {cell(row['right'])} |")
    lines += ["", "| Scenario | Rules that applied, left | Rules that applied, right |",
              "|---|---|---|"]

    def rules(value: Sequence[str] | None) -> str:
        return "—" if value is None else (", ".join(value) or "none")

    for row in comparison["scenarios"]:
        lines.append(f"| {row['scenario']} | {rules(row['left'])} | {rules(row['right'])} |")
    lines += _compared_measures(comparison.get("metrics"))
    lines += ["", "This lists what differs. Open both reports to decide whether a difference is "
              "a regression.", ""]
    return "\n".join(lines)


def _compared_measures(measures: Sequence[Mapping[str, Any]] | None) -> list[str]:
    """Each run's quality metrics, figure by figure, side by side: each side's mean, median, 90th
    percentile and maximum, over how many conversations; a dash on a side with none."""
    if not measures:
        return []

    def cell(figure: Mapping[str, Any] | None) -> str:
        if figure is None:
            return "—"
        return (" / ".join(quality_metrics.shown_figure(figure.get(key))
                           for key in ("mean", "median", "p90", "max"))
                + f" over {figure['conversations']}")

    said = "mean / median / 90th percentile / maximum over conversations"
    lines = ["", f"| Metric | Unit | Left: {said} | Right: {said} |", "|---|---|---|---|"]
    for row in measures:
        lines.append(f"| `{row['metric']}` | {row['unit']} | "
                     f"{cell(row['left'])} | {cell(row['right'])} |")
    return lines
