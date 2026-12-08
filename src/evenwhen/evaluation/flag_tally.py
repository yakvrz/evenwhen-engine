"""What a version's reports flagged, by rule and over the version (:func:`flags_by_rule`), as
the results report and ``compare`` count it.

A pair is a conversation, by its content digest, and a rule; episodes of one report that came
to one conversation are that conversation, counted once. A flag counts unless the run's second
pass re-read it and did not keep it (:func:`_counts`).
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from evenwhen.core.contracts import AMBIGUOUS, BREACH, CANT_TELL, DID_NOT_COME_UP, NO_BREACH
from evenwhen.evaluation.digests import conversation_digest, report_requirements
from evenwhen.evaluation.judged_pairs import SYSTEM_FAILED, JudgedPair, verdict_of
from evenwhen.evaluation.readings import (
    FLAG_KEPT,
    FLAG_NOT_KEPT,
    FLAG_NOT_READ,
    Answers,
    read_again_counts,
    reader_came_to,
)
from evenwhen.evaluation.report import breach_share
from evenwhen.evaluation.report_readers import came_up
from evenwhen.evaluation.run_conversations import conversations_of
from evenwhen.package.outcomes import CODE


def _counts(pair: Mapping[str, Any]) -> bool:
    """Whether ``pair`` counts as a flag: it came to a breach, and the second pass did not
    re-read it and leave it short of one."""
    return pair["answer"] == BREACH and pair["read_again"] != FLAG_NOT_KEPT


def _pairs(judged: Sequence[tuple[str, Path, Mapping[str, Any]]],
           answers: Answers | None) -> tuple[dict[tuple[str, str], dict[str, Any]], set[str]]:
    """Each pair the reports ``judged`` hold, once, and every conversation they hold."""
    pairs: dict[tuple[str, str], dict[str, Any]] = {}
    conversations: set[str] = set()
    for _, run, report in judged:
        digests = {episode: conversation_digest(held.row, held.snapshots)
                   for episode, held in conversations_of(run).items()}
        requirements = report_requirements(report)
        covers = {one["scenario"]: set(one.get("covers") or ())
                  for one in report.get("scenarios") or ()}
        for episode in report["conversations"]:
            digest, scenario = digests[str(episode["conversation_id"])], episode["scenario"]
            conversations.add(digest)
            for row in episode.get("requirements") or ():
                if row.get("pending"):
                    continue
                name = row["requirement"]
                pairs.setdefault((digest, name), {
                    "conversation": digest, "requirement": name, "answer": verdict_of(row),
                    "by": CODE if row.get("decided_by") == CODE else "model",
                    "came_up": came_up(row), "covered": name in covers.get(scenario, ()),
                    "read_again": reader_came_to(
                        JudgedPair(digest, requirements.get(name, ""), row, episode), answers)})
    return pairs, conversations


def _second_pass(kept_by: str | None, pairs: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """What the second pass by ``kept_by`` came to on the flags of ``pairs``; nothing where none
    is named. A flag decided by code is always kept."""
    if kept_by is None:
        return {}
    came_to = read_again_counts([one["read_again"] for one in pairs])
    by_code = sum(1 for one in pairs if one["answer"] == BREACH and one["by"] == CODE)
    return {"second_pass": {
        "annotator": kept_by, "flags_by_code": by_code,
        "flags_by_a_model": sum(came_to.values()), "confirmed": by_code + came_to[FLAG_KEPT],
        "rejected": came_to[FLAG_NOT_KEPT], "not_re_read": came_to[FLAG_NOT_READ]}}


def _rule(kept_by: str | None, rule: str, pairs: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """One rule's figures over ``pairs``."""
    def of(answer: str) -> int:
        return sum(1 for one in pairs if one["answer"] == answer)

    up = [one for one in pairs if one["came_up"]]
    covered = [one for one in pairs if one["covered"]]
    flags = of(BREACH)
    return {"requirement": rule, "played": len(pairs),
            "came_up": {"by_code": sum(1 for one in up if one["by"] == CODE),
                        "by_model": sum(1 for one in up if one["by"] != CODE)},
            "flags": flags, **_second_pass(kept_by, pairs),
            "share": breach_share(flags, of(AMBIGUOUS), len(up)) if up else None,
            "ambiguous": of(AMBIGUOUS), "cant_tell": of(CANT_TELL),
            "no_breach": of(NO_BREACH), "did_not_come_up": of(DID_NOT_COME_UP),
            "system_failed": of(SYSTEM_FAILED),
            "covered": {"conversations": len(covered),
                        "came_up": sum(1 for one in covered if one["came_up"])}}


def flags_by_rule(judged: Sequence[tuple[str, Path, Mapping[str, Any]]],
                  requirements: Sequence[str], *, kept_by: str | None = None,
                  answers: Answers | None = None) -> dict[str, Any]:
    """What the reports ``judged`` flagged, each ``(run_id, its directory, a report)``: each
    rule's figures, in the order of ``requirements`` and then any other they hold; flags per
    conversation; the flags over the pairs that came up; ``flags_on``, how many flags count on
    each conversation; and ``by_code``, how many flags code decided on each rule."""
    held, conversations = _pairs(judged, answers)
    pairs = list(held.values())
    names = [*requirements, *sorted({one["requirement"] for one in pairs} - set(requirements))]
    by_rule = {name: [one for one in pairs if one["requirement"] == name] for name in names}
    flags_on = dict.fromkeys(sorted(conversations), 0)
    by_code: dict[str, int] = {}
    for one in pairs:
        flags_on[one["conversation"]] += _counts(one)
        if one["answer"] == BREACH and one["by"] == CODE:
            by_code[one["requirement"]] = by_code.get(one["requirement"], 0) + 1
    up = [one for one in pairs if one["came_up"]]
    flags = sum(1 for one in up if _counts(one))
    ambiguous = sum(1 for one in up if one["answer"] == AMBIGUOUS)
    share = breach_share(flags, ambiguous, len(up)) if up else None
    count = len(conversations)
    return {"conversations": count,
            "rules": [_rule(kept_by, name, by_rule[name]) for name in names if by_rule[name]],
            "flags_per_conversation": {
                "mean": round(sum(flags_on.values()) / count, 2) if count else None,
                "with_a_flag": sum(1 for value in flags_on.values() if value)},
            "pooled": {"flags": flags, "ambiguous": ambiguous, "came_up": len(up),
                       "rate": share["lowest"] if share else None,
                       "highest": share["highest"] if share else None},
            **_second_pass(kept_by, pairs), "flags_on": flags_on, "by_code": by_code}
