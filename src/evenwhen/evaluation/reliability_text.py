"""How far two passes agree, and how answers vary between plays of one scenario, as text to read
(:func:`render_reliability`)."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from evenwhen.core.report_format import counted, plain_table
from evenwhen.evaluation.calibration_text import kappa_said, not_scored_lines, system_lines
from evenwhen.evaluation.report_text import setup_name
from evenwhen.runs import code_revision, code_revision_text


def _reliability_lines(held: Mapping[str, Any]) -> list[str]:
    def changed(count: int, share: float | None) -> str:
        return f"{share:.0%} ({count}/{held['pairs']})" if held["pairs"] else "not measured (0/0)"

    return ["## Reliability", "", "The same inputs judged twice, over the pairs a model answered "
            "both times.", "", *plain_table(
                ("Pairs judged twice", "A model answered both", "Left out: code decided one",
                 "Left out: the system failed on one", "Judged only once"),
                [(held["judged_twice"], held["pairs"], held["left_out"]["decided_by_code"],
                  held["left_out"]["system_failed"], held["held_once"])]), "",
            "Agreement between the two passes, over the five answers and over flag against no "
            "flag, where every answer but a breach is no flag.", "", *plain_table(
                ("Over", "Answers changed", "Cohen's κ"),
                [("The five answers", changed(held["changed"], held["share_changed"]),
                  kappa_said(held["kappa"])),
                 ("Flag against no flag", changed(held["flag_changed"], held["share_flag_changed"]),
                  kappa_said(held["flag_kappa"]))]), ""]


def _asked_again_lines(held: Mapping[str, Any]) -> list[str]:
    """The rules whose answers changed when their prompts were asked again."""
    if not held["pairs"]:
        return []
    if not held["by_rule"]:
        return ["No rule's answer changed when its prompt was asked again.", ""]
    return ["Rules whose answers changed when the same prompt was asked again:", "", *plain_table(
        ("Rule", "Asked twice", "Answers changed", "Flag changed"),
        [(one["requirement"], one["pairs"], one["changed"], one["flag_changed"])
         for one in held["by_rule"]]), ""]


def _played_again_lines(held: Mapping[str, Any]) -> list[str]:
    """The rules whose answers differ between plays of one scenario."""
    rows = held["played_again"]
    lines = ["## Played again", ""]
    if not rows:
        return [*lines, "No scenario was played more than once, so this shows nothing about "
                        "answers changing between plays.", ""]
    differ = [one for one in rows if one["differ"]]
    if not differ:
        return [*lines, f"Each of the {counted(len(rows), 'rule')} came to the same answer on "
                        "every play of each scenario played more than once.", ""]
    return [*lines, "Rules whose answers differ between plays of the same scenario. Each play is a "
            "new conversation, so a difference can come from the agent behaving differently or "
            "from how the rule is read. Read the conversations to tell which.", "", *plain_table(
                ("Rule", "Scenarios played more than once", "Answers differ",
                 "Flagged on only some plays"),
                [(one["requirement"], one["scenarios"], one["differ"], one["flagged_on_some"])
                 for one in differ]), ""]


def render_reliability(entries: Sequence[Mapping[str, Any]], held_out: Mapping[str, Any], *,
                       command: str, customer: bool = False) -> str:
    """Two passes' agreement in the form every measurement is reported in, each judging
    setup's sections in turn, ``held_out`` the runs named that hold no whole report, said as a
    ``customer``'s copy says them or not, a customer's copy showing no command that reproduces
    it. Where a single pass is named, what it shows of plays of one scenario, alone."""
    lines = ["# Reliability: whether answers change when asked or played again", "",
             "A pair is one rule on one conversation.", "",
             *not_scored_lines(held_out, "compared", customer=customer)]
    for entry in entries:
        lines += [f"Judge configuration: {setup_name(entry)}.", "", *system_lines(entry),
                  *((*_reliability_lines(entry), *_asked_again_lines(entry),
                     f"First judged: {', '.join(entry['runs']['first']) or 'no run'}. Judged "
                     f"again: {', '.join(entry['runs']['second']) or 'no run'}.", "")
                    if entry["runs"]["second"] else ()),
                  *_played_again_lines(entry)]
    shown = [] if customer else ["```", command, "```", ""]
    lines += ["## Reproduce", "", *shown, *plain_table(
        ("What", "Digest"),
        [("This code", code_revision_text.commit_said(code_revision.capture_code_revision()))]),
        ""]
    return "\n".join(lines).rstrip() + "\n"
