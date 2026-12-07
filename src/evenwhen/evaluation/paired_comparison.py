"""Two runs paired episode by episode, or scenario by scenario, and compared requirement by
requirement (:func:`paired_comparison`). Whether and how two runs pair is in
`evaluation/pairing.py`, and the tests and figures the comparison holds in
`evaluation/comparison_stats.py`.

A pair whose conversation was truncated on either side is compared as its
report judged it, on what came before the stop (`core/endings.py`): a
breach found before it counts, and what the cut left not decided counts as
an outcome of can't tell does.

Both reports are counted the way the run's own report counts flags before they are compared
(:func:`through_second_pass`): a flag from the audio judge is experimental and counted as can't
tell, and a flag decided by a model that the second pass rejected takes that pass's answer.
"""
from __future__ import annotations

import json
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from evenwhen.core.contracts import BREACH, CANT_TELL, COMPARISON_SCHEMA, EXPERIMENTAL
from evenwhen.core.refusal import RefusedValue
from evenwhen.evaluation import comparison_stats
from evenwhen.evaluation.comparison_stats import PairedTest
from evenwhen.evaluation.judged_pairs import judged_pairs
from evenwhen.evaluation.pairing import (
    BY_CONVERSATION,
    DIFFER,
    NOT_OBSERVED,
    by_scenario,
    episode_ids,
    episodes_by_key,
    first_states_compared,
    how_they_pair,
    in_scenarios,
    played,
    require_one_judge,
    require_one_judging_package,
    require_the_same_play,
    require_their_runs,
    require_this_schema,
)
from evenwhen.evaluation.readings import FLAG_NOT_KEPT, Answers, read_again_counts, reader_came_to
from evenwhen.evaluation.report_readers import refuse_partial
from evenwhen.runs.lineage_schema import CURRENT_LINEAGE_SCHEMAS, LINEAGE_SCHEMA


@dataclass(frozen=True)
class ComparedRun:
    """One side of a paired comparison: the run's report; its own ``lineage.json``, whose
    package fingerprint and episodes establish that an id both runs hold denotes the same
    episode played; its own ``package_snapshot.json``, the package as it played it, read
    where the runs played two packages, None where it is not read; and its
    :func:`~evenwhen.evaluation.pairing.first_states`, which the comparison shows pair by
    pair, None where there are none."""

    report: Mapping[str, Any]
    lineage: Mapping[str, Any]
    package: Mapping[str, Any] | None = None
    first_states: Mapping[str, Mapping[str, Any]] | None = None


def paired_comparison(left: ComparedRun, right: ComparedRun, *, test: PairedTest,
                      second_pass: Mapping[str, Any] | None = None,
                      experimental: Mapping[str, int] | None = None) -> dict[str, Any]:
    """The reports of two runs, ``left`` and ``right``, matched by episode id, read per
    requirement, their pairs tested as ``test`` says.

    ``second_pass`` names the second pass both reports were counted after
    (:func:`through_second_pass`), with what it came to on each side, or None
    where their flags are the judge's own; ``experimental``, how many flags from the audio judge
    each side's report holds, which they were counted after as can't tell
    (:func:`experimental_flags`)."""
    ids, pairing, shared, judged_under, judged_by = _require_comparable(left, right, test)
    left_lineage, right_lineage = left.lineage, right.lineage
    played_by_both = played(left_lineage) & played(right_lineage)
    firsts = first_states_compared(played_by_both, left.first_states or {},
                                   right.first_states or {})

    left_by_key = in_scenarios(episodes_by_key(left.report, "left"), shared)
    right_by_key = in_scenarios(episodes_by_key(right.report, "right"), shared)
    left_out = {side: sorted({one for _, one, _ in played(held)} - set(shared))
                for side, held in (("left", left_lineage), ("right", right_lineage))}
    requirements = sorted(_requirement_names(left.report) & _requirement_names(right.report))
    numbers = {episode: number for episode, _, number
               in played(left_lineage) | played(right_lineage)}
    statements = {row["requirement"]: str(row.get("statement") or "")
                  for row in left.report["requirements"]}
    if pairing == BY_CONVERSATION:
        rows, breaches, analysis, counts, result = _by_conversation(
            left_by_key, right_by_key, requirements, statements, numbers, shared, left_out,
            left_lineage, right_lineage, test)
    else:
        rows, breaches, analysis, counts, result = _by_scenario(
            left_by_key, right_by_key, requirements, statements, numbers, left_out,
            alpha=test.alpha)
    return {
        "schema": COMPARISON_SCHEMA,
        "package_name": left.report["package_name"],
        "analysis": {"alpha": test.alpha, "confidence": test.confidence,
                     "tolerance": test.tolerance, **analysis, "pairing": pairing},
        "inputs": {"played_under": {"left": left_lineage["package"]["sha256"],
                                    "right": right_lineage["package"]["sha256"]},
                   "judged_under": judged_under,
                   **judged_by,
                   "conversations": ids},
        "summary": _summary(left.report, right.report, counts, rows, firsts, breaches),
        "second_pass": None if second_pass is None else dict(second_pass),
        "experimental": dict(experimental or {"left": 0, "right": 0}),
        **result,
        "breaches": breaches,
        "requirements": rows,
        "first_states": firsts,
    }


def _require_comparable(left_run: ComparedRun, right_run: ComparedRun, test: PairedTest
                        ) -> tuple[list[str], str, list[str], str, dict[str, str]]:
    """Refuse two runs a paired comparison can't read, or a test it can't make, and otherwise
    every conversation either run played, how the two runs pair, the scenarios both played,
    the package both reports were judged under, and the judge."""
    if not 0 < test.alpha < 1:
        raise RefusedValue("alpha must be between 0 and 1")
    if not 0 < test.confidence < 1:
        raise RefusedValue("the bound's confidence must be between 0 and 1")
    if test.tolerance is not None and not 0 <= test.tolerance < 1:
        raise RefusedValue("the tolerance must be at least 0 and below 1")
    left, right = left_run.report, right_run.report
    left_lineage, right_lineage = left_run.lineage, right_run.lineage
    require_this_schema(left, right)
    for side, report in (("left", left), ("right", right)):
        refuse_partial(report, f"the {side} report")
    for side, held in (("left", left_lineage), ("right", right_lineage)):
        if held.get("schema") not in CURRENT_LINEAGE_SCHEMAS:
            raise RefusedValue(f"the {side} run's lineage is {held.get('schema')!r}; this "
                             f"comparison reads {LINEAGE_SCHEMA}")
    require_their_runs(left, right, left_lineage, right_lineage)
    ids, pairing, shared = how_they_pair(left_lineage, right_lineage)
    require_the_same_play(shared, left_lineage, right_lineage, left_run.package,
                          right_run.package)
    judged_under = require_one_judging_package(left, right)
    judged_by = require_one_judge(left, right)
    return ids, pairing, shared, judged_under, judged_by


def _by_conversation(left_by_key: Mapping[str, Mapping[str, Any]],
                     right_by_key: Mapping[str, Mapping[str, Any]], requirements: Sequence[str],
                     statements: Mapping[str, str], numbers: Mapping[str, int],
                     shared: Sequence[str], left_out: Mapping[str, list[str]],
                     left_lineage: Mapping[str, Any], right_lineage: Mapping[str, Any],
                     test: PairedTest
                     ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any],
                                dict[str, Any], dict[str, Any]]:
    """Two runs paired conversation by conversation: each requirement's comparisons, its
    breaches, the test, the counts and the breaches over all pairs."""
    matched = sorted(set(left_by_key) & set(right_by_key))
    rows = [comparison_stats.requirement_row(name, matched, left_by_key, right_by_key, test)
            for name in requirements]
    breaches = comparison_stats.breaches(matched, left_by_key, right_by_key, requirements,
                                         statements, numbers)
    analysis = {"test": "two-sided exact test on the discordant pairs",
                "fewest_discordant_pairs_to_move": comparison_stats.fewest_to_move(test.alpha)}
    counts = {"matched_conversations": len(matched),
              "conversations_played": {
                  side: len(episode_ids(held, side))
                  for side, held in (("left", left_lineage), ("right", right_lineage))},
              "scenarios_compared": len(shared),
              "only_in_the_left": sorted(set(left_by_key) - set(right_by_key)),
              "only_in_the_right": sorted(set(right_by_key) - set(left_by_key)),
              "scenarios_only_in_the_left": left_out["left"],
              "scenarios_only_in_the_right": left_out["right"]}
    result = {"breaches_over_all_pairs": comparison_stats.breaches_over_all_pairs(
        matched, requirements, left_by_key, right_by_key, test)}
    return rows, breaches, analysis, counts, result


def _by_scenario(left_by_key: Mapping[str, Mapping[str, Any]],
                 right_by_key: Mapping[str, Mapping[str, Any]], requirements: Sequence[str],
                 statements: Mapping[str, str], numbers: Mapping[str, int],
                 left_out: Mapping[str, list[str]], *, alpha: float
                 ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any],
                            dict[str, Any], dict[str, Any]]:
    """Two runs paired scenario by scenario: each requirement's comparisons, its breaches, the
    tests, the counts and the rules flagged per conversation."""
    mine, theirs = by_scenario(left_by_key), by_scenario(right_by_key)
    scenarios = sorted(set(mine) & set(theirs))
    rows = [comparison_stats.requirement_row_by_scenario(name, scenarios, mine, theirs,
                                                         alpha=alpha)
            for name in requirements]
    breaches = comparison_stats.breaches_by_scenario(scenarios, mine, theirs, requirements,
                                                     statements, numbers)
    analysis = {"test": comparison_stats.SCENARIO_TESTS}
    counts = {"scenarios_compared": len(scenarios),
              "conversations": {"left": sum(len(mine[one]) for one in scenarios),
                                "right": sum(len(theirs[one]) for one in scenarios)},
              "scenarios_only_in_the_left": sorted(set(left_out["left"])
                                                   | (set(mine) - set(theirs))),
              "scenarios_only_in_the_right": sorted(set(left_out["right"])
                                                    | (set(theirs) - set(mine)))}
    result = {"flagged_per_conversation": comparison_stats.flagged_per_conversation(
        scenarios, requirements, mine, theirs, alpha=alpha)}
    return rows, breaches, analysis, counts, result


def _summary(left: Mapping[str, Any], right: Mapping[str, Any], counts: Mapping[str, Any],
             rows: Sequence[Mapping[str, Any]], firsts: Sequence[Mapping[str, Any]],
             breaches: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """The comparison's summary: its counts, the rules only one report judged, the rules whose
    comparisons moved, the pairs whose start snapshots differ or weren't observed, and the
    breaches new, fixed and persisting."""
    return {
        **counts,
        "requirements_compared": len(rows),
        "only_the_left_judged": sorted(_requirement_names(left)
                                       - _requirement_names(right)),
        "only_the_right_judged": sorted(_requirement_names(right)
                                        - _requirement_names(left)),
        "requirements_whose_breach_moved": [
            row["requirement"] for row in rows if row["breach"]["significant"]],
        "requirements_whose_outcome_moved": [
            row["requirement"] for row in rows if row["no_breach"]["significant"]],
        "requirements_whose_exercise_moved": [
            row["requirement"] for row in rows if row["exercised"]["significant"]],
        "pairs_whose_first_states_differ": [
            one["conversation_id"] for one in firsts if one["first_states"] == DIFFER],
        "pairs_whose_first_state_was_not_observed": [
            one["conversation_id"] for one in firsts if one["first_states"] == NOT_OBSERVED],
        "breaches": {count: sum(group[count] for group in breaches)
                     for count in comparison_stats.VIOLATIONS},
    }


def through_second_pass(run: Path, report: Mapping[str, Any],
                        answers: Answers | None) -> dict[str, Any]:
    """``report``, of the run ``run``, counted the way the run's own report counts flags: a flag
    the audio judge decided is experimental and counted apart, so it is taken as can't tell, with
    no flags (:func:`experimental_flags`); a flag decided by a model that the second pass
    answering ``answers`` rejected takes that pass's answer, with no flags; and its rule's counts
    of outcomes follow. A flag decided by code, and one the second pass hasn't re-read, stand."""
    held = json.loads(json.dumps(report))
    rules = {one["requirement"]: one for one in held.get("requirements") or ()}
    for pair in judged_pairs(run, held):
        if pair.row["outcome"] == BREACH and pair.row.get(EXPERIMENTAL) is True:
            value = CANT_TELL
        elif answers is None or reader_came_to(pair, answers) != FLAG_NOT_KEPT:
            continue
        else:
            value = answers[(pair.conversation, pair.requirement)]["value"]
        pair.row["outcome"], pair.row["flags"] = value, []
        outcomes = rules[pair.row["requirement"]]["outcomes"]
        outcomes[BREACH] -= 1
        outcomes[value] += 1
    return held


def experimental_flags(report: Mapping[str, Any]) -> int:
    """How many of ``report``'s flags the audio judge decided: experimental, and counted apart."""
    return sum(1 for episode in report.get("conversations") or ()
               for row in episode.get("requirements") or ()
               if row.get("outcome") == BREACH and row.get(EXPERIMENTAL) is True)


def second_pass_came_to(run: Path, report: Mapping[str, Any], answers: Answers,
                        scenarios: Collection[str] | None = None) -> dict[str, int]:
    """How many of ``report``'s flags from the LLM judge the second pass answering ``answers``
    confirmed, rejected and didn't re-read, on the conversations of ``scenarios`` where it is
    given, or on every conversation."""
    return read_again_counts([reader_came_to(pair, answers)
                              for pair in judged_pairs(run, report)
                              if pair.row["outcome"] == BREACH
                              and pair.row.get(EXPERIMENTAL) is not True
                              and (scenarios is None or pair.episode.get("scenario") in scenarios)])


def _requirement_names(report: Mapping[str, Any]) -> set[str]:
    return {row["requirement"] for row in report.get("requirements") or ()}
