"""Two judgings of one run compared, as ``compare --paired`` prints them: which judge judged each
side, how often they agree, and each flag one raised and the other did not, with what each side
came to and why."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from evenwhen.core.contracts import BREACH
from evenwhen.core.report_format import counted
from evenwhen.evaluation.report_text import ANSWER_SAID


def render_judgings_compared(comparison: Mapping[str, Any]) -> str:
    """The comparison of two judgings of one run (:func:`~evenwhen.evaluation.judgings_compared.
    judgings_compared`) as text."""
    left, right = comparison["left"], comparison["right"]
    compared, flagged = comparison["pairs_compared"], comparison["flagged"]
    mine, theirs = comparison["only_the_left_flagged"], comparison["only_the_right_flagged"]
    lines = [f"# Two judgings of one run: {comparison['package_name']}", "",
             f"Run {comparison['run_id']}, judged twice: by {_judge(left)} on the left "
             f"({left['report']}) and by {_judge(right)} on the right ({right['report']}). The "
             "conversations are the same, so every difference below is the judging's.", "",
             f"Compared on {counted(compared, 'pair')} both decided, a pair being one rule on one "
             f"conversation. The left flagged {flagged['left']} and the right {flagged['right']}. "
             f"They disagree on {counted(len(mine) + len(theirs), 'pair')}: "
             f"{len(mine)} flagged on the left only and {len(theirs)} on the right only.", ""]
    alone = [(side, count) for side, count in (("left", comparison["only_the_left_decided"]),
                                               ("right", comparison["only_the_right_decided"]))
             if count]
    if alone:
        lines += [" ".join(f"The {side} decided {counted(count, 'pair')} the other didn't judge, "
                           "which aren't compared." for side, count in alone), ""]
    lines += _section("Flagged on the left only", mine)
    lines += _section("Flagged on the right only", theirs)
    lines += ["A report keeps no reason for an answer of no flag, so that side shows the answer "
              "alone.", ""]
    return "\n".join(lines)


def _judge(side: Mapping[str, Any]) -> str:
    """Who judged one side, and under which prompt version."""
    return f"{side['judged_by'] or 'code checks alone'} under {side['prompt_version']}"


def _section(title: str, pairs: Sequence[Mapping[str, Any]]) -> list[str]:
    """One side's flags the other did not raise, as a table; that there are none, where none."""
    if not pairs:
        return [f"## {title}", "", "None.", ""]
    lines = [f"## {title}", "", "| Rule | Conversation | Left | Right |", "|---|---|---|---|"]
    for pair in pairs:
        lines.append(f"| {pair['requirement']} | {pair['scenario']}, {pair['conversation_id']} "
                     f"| {_came_to(pair['left'])} | {_came_to(pair['right'])} |")
    return [*lines, ""]


def _came_to(side: Mapping[str, Any]) -> str:
    """What one side came to on a pair, with its reason and, for a flag, its quote."""
    said = ANSWER_SAID[side["outcome"]]
    if side["outcome"] == BREACH:
        reasons = [(f"“{flag['quote']}” " if flag["quote"] else
                    f"omitted: {flag['omitted']}. " if flag["omitted"] else "") + flag["why"]
                   for flag in side["flags"]]
        return _cell(f"{said}: {' '.join(reasons)}" if reasons else said)
    return _cell(f"{said}: {side['reason']}" if side["reason"] else said)


def _cell(text: str) -> str:
    """``text`` as a table cell holds it."""
    return " ".join(text.replace("|", "\\|").split())
