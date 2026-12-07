"""How far two passes over the same inputs agree (:func:`reliability`), as ``compare
--reliability`` reports it.

``compare --reliability`` is given exactly the runs it compares and scores nothing. It counts only
what a model answered on both passes: what code decided on a pass cannot change, so it would raise
the agreement with no measurement behind it.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from evenwhen.core.contracts import BREACH
from evenwhen.core.refusal import RefusedValue
from evenwhen.evaluation.agreement import kappa
from evenwhen.evaluation.judge_setup import setup_key, setup_of, setup_parts
from evenwhen.evaluation.judged_pairs import SYSTEM_FAILED, judged_pairs, verdict_of
from evenwhen.evaluation.report_text import setup_name
from evenwhen.evaluation.scored_runs import system
from evenwhen.package.outcomes import CODE


def _one_pass(judged: Sequence[tuple[str, Path, Mapping[str, Any]]]) -> dict[tuple[Any, ...],
                                                                             dict[str, Any]]:
    """What one pass, ``judged``, holds under each judge configuration: its reports and each pair's
    row. A run gives one pass of a pair: two of its own reports may rest on one kept answer, so
    its first stands. Two runs of the pass holding one pair are refused, since which of them it
    came to would rest on the order they are read in."""
    setups: dict[tuple[Any, ...], dict[str, Any]] = {}
    for _, run, report in judged:
        held = setup_of(report)
        entry = setups.setdefault(setup_key(held), {"setup": held, "reports": [], "pairs": {}})
        entry["reports"].append((run, report))
        for pair in judged_pairs(run, report):
            there = entry["pairs"].setdefault((pair.conversation, pair.requirement),
                                              (run, pair.row, pair.episode["scenario"]))[0]
            if there != run:
                raise RefusedValue(f"{there} and {run} are in the same pass and both have "
                                   f"conversation {pair.conversation[:12]} on rule "
                                   f"{pair.row['requirement']} under {setup_name(held)}. A pass "
                                   "can have each pair only once")
    return setups


def _played_again(pairs: Mapping[tuple[str, str], tuple[Path, Mapping[str, Any], str]]
                  ) -> list[dict[str, Any]]:
    """Each rule's answers over ``pairs``, by the scenarios played more than once: how many such
    scenarios it was answered on, on how many its answers ``differ`` and on how many only some
    plays were flagged, most flagged first. A system failure is no answer. Only conversations that
    differ count as plays, so this says nothing where a scenario was played once."""
    answers: dict[tuple[str, str], list[str]] = {}
    for _, row, scenario in pairs.values():
        answer = verdict_of(row)
        if answer != SYSTEM_FAILED:
            answers.setdefault((row["requirement"], scenario), []).append(answer)
    rules: dict[str, dict[str, Any]] = {}
    for (name, _), held in answers.items():
        if len(held) < 2:
            continue
        rule = rules.setdefault(name, {"requirement": name, "scenarios": 0, "differ": 0,
                                       "flagged_on_some": 0})
        rule["scenarios"] += 1
        rule["differ"] += len(set(held)) > 1
        rule["flagged_on_some"] += BREACH in held and len(set(held)) > 1
    return sorted(rules.values(), key=lambda one: (-one["flagged_on_some"], -one["differ"],
                                                   one["requirement"]))


def reliability(first: Sequence[tuple[str, Path, Mapping[str, Any]]],
                second: Sequence[tuple[str, Path, Mapping[str, Any]]]) -> list[dict[str, Any]]:
    """How far two passes over the same inputs agree, ``first`` and ``second`` each ``(run_id,
    its directory, a whole report)``, one entry for each judge configuration either was judged
    under:
    the ``runs`` of each pass; the pairs both hold, ``judged_twice``; of those, the ``pairs`` a
    model answered on both, of which how many ``changed`` and their ``share_changed``, and
    Cohen's ``kappa``, both over the five answers; the same over flag against no flag, every
    answer but a breach no flag, ``flag_changed``, ``share_flag_changed`` and ``flag_kappa``;
    how many changed of each, by rule, ``by_rule``, for each rule with an answer that changed;
    what is ``left_out``, by whether code decided
    a pass or the system failed on one; how many pairs one pass alone holds, ``held_once``; and
    each rule's answers across plays of one scenario, ``played_again``
    (:func:`_played_again`), which needs no second pass."""
    passes = _one_pass(first), _one_pass(second)
    measured = []
    for key in dict.fromkeys([*passes[0], *passes[1]]):
        one, other = (each.get(key) or {"reports": [], "pairs": {}} for each in passes)
        setup = (passes[0].get(key) or passes[1][key])["setup"]
        both = one["pairs"].keys() & other["pairs"].keys()
        answered, by_code, failed = [], 0, 0
        by_rule: dict[str, dict[str, Any]] = {}
        for at in both:
            rows = one["pairs"][at][1], other["pairs"][at][1]
            verdicts = verdict_of(rows[0]), verdict_of(rows[1])
            if SYSTEM_FAILED in verdicts:
                failed += 1
            elif CODE in (rows[0].get("decided_by"), rows[1].get("decided_by")):
                by_code += 1
            else:
                answered.append(verdicts)
                rule = by_rule.setdefault(rows[0]["requirement"], {
                    "requirement": rows[0]["requirement"], "pairs": 0, "changed": 0,
                    "flag_changed": 0})
                rule["pairs"] += 1
                rule["changed"] += verdicts[0] != verdicts[1]
                rule["flag_changed"] += (verdicts[0] == BREACH) != (verdicts[1] == BREACH)
        changed = sum(a != b for a, b in answered)
        flagged = [(a == BREACH, b == BREACH) for a, b in answered]
        flag_changed = sum(a != b for a, b in flagged)
        measured.append({
            **setup_parts(setup),
            "system": system([*one["reports"], *other["reports"]], setup),
            "runs": {"first": list(dict.fromkeys(str(run) for run, _ in one["reports"])),
                     "second": list(dict.fromkeys(str(run) for run, _ in other["reports"]))},
            "judged_twice": len(both), "pairs": len(answered), "changed": changed,
            "share_changed": round(changed / len(answered), 4) if answered else None,
            "kappa": kappa(answered),
            "flag_changed": flag_changed,
            "share_flag_changed": round(flag_changed / len(answered), 4) if answered else None,
            "flag_kappa": kappa(flagged),
            "by_rule": sorted((rule for rule in by_rule.values() if rule["changed"]),
                              key=lambda rule: (-rule["changed"], rule["requirement"])),
            "left_out": {"decided_by_code": by_code, "system_failed": failed},
            "held_once": len(one["pairs"].keys() ^ other["pairs"].keys()),
            "played_again": _played_again({**other["pairs"], **one["pairs"]})})
    return measured
