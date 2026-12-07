"""Two judgings of one run compared conversation by conversation (`compare --paired` on two
reports of the same run judged by different judges): the same conversations judged twice, so
every difference between them is the judging's. Each pair is one rule on one conversation that
both reports decided; a flag is an outcome of breach. The comparison names every flag one judging
raised and the other did not, with the rule, the conversation, and what each side came to and why,
as far as its report records why: a flag's reason and quote, and the reason a rule did not apply,
was ambiguous or couldn't be told. A report keeps no reason for an answer of no breach."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from evenwhen.core.contracts import BREACH, JUDGINGS_COMPARED_SCHEMA
from evenwhen.core.refusal import RefusedValue
from evenwhen.evaluation.judge_setup import judges
from evenwhen.evaluation.report_readers import is_pending, refuse_partial


def judgings_compared(left: Mapping[str, Any], right: Mapping[str, Any],
                      named: tuple[str, str]) -> dict[str, Any]:
    """The two reports ``left`` and ``right`` of one run, which ``named`` gives the file names
    of, compared pair by pair. Refused where they are of two runs."""
    run = (left.get("run") or {}).get("run_id")
    if run != (right.get("run") or {}).get("run_id"):
        raise RefusedValue("comparing two judgings needs two reports of the same run")
    for side, report in (("left", left), ("right", right)):
        refuse_partial(report, f"the {side} report")
    sides = {side: {"report": name, "judged_by": " and ".join(judges(report)) or None,
                    "prompt_version": report.get("prompt_version")}
             for side, name, report in (("left", named[0], left), ("right", named[1], right))}
    mine, theirs = _decided(left), _decided(right)
    both = [key for key in mine if key in theirs]
    only = {"left": [], "right": []}
    for key in both:
        flagged = (mine[key][1]["outcome"] == BREACH, theirs[key][1]["outcome"] == BREACH)
        if flagged[0] != flagged[1]:
            only["left" if flagged[0] else "right"].append(
                _pair(key, mine[key], theirs[key]))
    return {"schema": JUDGINGS_COMPARED_SCHEMA, "package_name": left["package_name"],
            "run_id": run, **sides,
            "pairs_compared": len(both),
            "flagged": {"left": sum(1 for key in both if mine[key][1]["outcome"] == BREACH),
                        "right": sum(1 for key in both if theirs[key][1]["outcome"] == BREACH)},
            "only_the_left_flagged": only["left"], "only_the_right_flagged": only["right"],
            "only_the_left_decided": sum(1 for key in mine if key not in theirs),
            "only_the_right_decided": sum(1 for key in theirs if key not in mine)}


def _decided(report: Mapping[str, Any]
             ) -> dict[tuple[str, str], tuple[Mapping[str, Any], Mapping[str, Any]]]:
    """Each pair ``report`` decided, by its conversation and rule, in the report's order: the
    conversation and the rule's row. A pair left pending or on a fault is not decided."""
    return {(str(episode["conversation_id"]), str(row["requirement"])): (episode, row)
            for episode in report.get("conversations") or ()
            for row in episode.get("requirements") or ()
            if row.get("outcome") is not None and not is_pending(row)}


def _pair(key: tuple[str, str], mine: tuple[Mapping[str, Any], Mapping[str, Any]],
          theirs: tuple[Mapping[str, Any], Mapping[str, Any]]) -> dict[str, Any]:
    """One pair the two judgings disagree on whether to flag: its rule and conversation, and
    what each side came to."""
    return {"requirement": key[1], "conversation_id": key[0],
            "scenario": mine[0].get("scenario"), "left": _came_to(mine[1]),
            "right": _came_to(theirs[1])}


def _came_to(row: Mapping[str, Any]) -> dict[str, Any]:
    """What one side came to on a pair: its outcome, who decided it, the reason its report gives,
    and each flag's reason, quote and whose words it quotes."""
    return {"outcome": row["outcome"], "decided_by": row.get("decided_by"),
            "reason": row.get("reason") or "",
            "flags": [{"why": flag.get("why") or "",
                       "quote": (flag.get("quote") or {}).get("words") or "",
                       "omitted": flag.get("omitted") or "",
                       "said_by": flag.get("said_by")}
                      for flag in row.get("flags") or ()]}
