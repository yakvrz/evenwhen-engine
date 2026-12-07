"""The figures two runs are compared by: a paired comparison's tests and the breaches it lists,
and each rule's flag rate (:func:`flag_rate_rises`).

The verdict comes first: over every pair, whether the right run breached
more requirements than the left, fewer, or as many, with the exact sign test
on the pairs that differ. Then each requirement's breaches, new on the
right, fixed since the left and persisting, by scenario, beside the
requirement's statement, with the flags that breached it. A breach is
known across the runs by its requirement and the scenario of the episode it
is on, never by the episode: a scenario's episodes are each a conversation
of their own, drawn afresh in each run, so one that broke the requirement in
the left run and another that broke it in the right are the agent breaking
it in the same situation. Within a scenario, over the pairs both runs
decided it on, the fewer of the two runs' breaches persist, the right's
beyond them are new and the left's beyond them fixed. That rule cannot tell
two ways of breaking one requirement in one scenario apart, nor say which of
a scenario's episodes holds the one that persists; the flags say what each
broke. It carries the judge's errors as well as the agent's, so it is a list
to read, not a test: the breached comparison below is the test.

Then three comparisons per requirement, because a requirement can fail to come
up:

* ``breached`` — over every matched pair where both runs decided it, did each
  run breach it? A requirement that did not come up was not
  breached there, so a pair where it came up in only one run counts. A pair either
  run left ambiguous or can't tell, or where either faulted, is counted apart:
  ambiguous is neither a breach nor no breach.
* ``exercised`` — over the matched pairs where each run says whether it came up,
  did it in each, whoever said so? This compares the denominators themselves,
  and a move in it is a move in what came up in the runs, not in how the agent
  answered or how the judge read it. Can't tell, and a system failure, say neither.
* ``no_breach`` — over the pairs where each run came to a breach or no breach,
  was it no breach in each? A pair either run left ambiguous or can't tell is
  not among them, nor one where it did not come up: that was never put
  to the agent there, and counting it as no breach would let a run look better by
  never arriving at the question.

Each comparison is a 2x2 in its own words — for ``no_breach``, both kept, kept
then not, not then kept, and neither — with the two-sided exact test on the
discordant pairs, conditional on
their number: under the null the discordant pairs split evenly, so the
p-value is the binomial tail at one half, doubled and capped at one. The
fewest discordant pairs that can reach alpha is therefore fixed — six at
0.05, all one way — and a comparison over fewer pairs that could differ
cannot move, whatever they show. It says so, so that "not moved" there is not
read as "unchanged".

The no-op arm's bound rides on every comparison, because a pairwise
comparison cannot know which arm it is. The disagreement rate of a pair of
runs is its discordant pairs over its matched pairs, and the one-sided
Clopper-Pearson upper bound on that rate is what a three-arm design reads as a
floor when the two runs are a baseline and its unchanged twin. A declared
tolerance, when given, is compared against the bound and the answer kept.

**Two runs paired by scenario** have no matched pairs. Each requirement's three
comparisons use the exact Cochran-Mantel-Haenszel test, the exact conditional test of a
2x2 table per scenario, with the Mantel-Haenszel difference as its estimate;
with one conversation per scenario on each side it is the exact test above.
It can move where the most lopsided outcome the counts allow would reach
alpha. The overall result is the rules flagged per conversation, averaged
within each scenario so that each scenario counts once, with a paired t-test
over scenarios and its interval. A breach is new, fixed or persisting by
requirement and scenario, once each, since counts over different numbers of
conversations are not comparable. There is no disagreement bound, which needs
matched pairs.

Whether a rule is flagged at all on a scenario cannot show a problem the baseline already has that
becomes more frequent, so each rule's flag rate is compared too (:func:`flag_rate_rises`): over the
scenarios both sides judged it on, the share of conversations it was flagged on, with the one-sided
exact Cochran-Mantel-Haenszel test, stratified by scenario, that the candidate's rate is higher, and
Holm's correction over every rule with a flag on either side. A rule with no flag on either side
cannot have risen and is not counted among them. The sides are not paired by conversation, so the
test is stratified by scenario whatever the counts on each side.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from evenwhen.core.contracts import AMBIGUOUS, BREACH, CANT_TELL, NO_BREACH
from evenwhen.core.stats import (
    exact_binomial_upper,
    exact_mcnemar,
    exact_stratified,
    holm,
    mantel_haenszel_difference,
    paired_t,
)
from evenwhen.evaluation.pairing import pairing_key
from evenwhen.evaluation.report_readers import came_up, row_for

#: What a requirement's breaches in a scenario come to between the two
#: runs: the right's beyond the left's, the left's beyond the right's, and
#: the fewer of the two (:func:`breaches`).
VIOLATIONS = ("new", "fixed", "persisting")


#: The confidence the disagreement bound is taken at, and the level a
#: discordant split has to clear to be called a move. Both are the reader's to
#: set; these are what the command passes when they say nothing.
DEFAULT_ALPHA = 0.05


DEFAULT_CONFIDENCE = 0.95


@dataclass(frozen=True)
class PairedTest:
    """How a paired comparison tests its pairs: the exact test's significance level,
    ``alpha``; the confidence of the bound on how often the pairs differ; and the
    tolerance that bound is held to, None where none is declared."""

    alpha: float = DEFAULT_ALPHA
    confidence: float = DEFAULT_CONFIDENCE
    tolerance: float | None = None


#: The tests a comparison paired by scenario uses.
SCENARIO_TESTS = ("per rule, the exact Cochran-Mantel-Haenszel test stratified by scenario; "
                  "for rules flagged per conversation, a paired t-test over scenarios")


def fewest_to_move(alpha: float) -> int:
    """The fewest discordant pairs the exact test can carry to ``alpha``:
    all of them one way, where its p is smallest."""
    fewest = 1
    while exact_mcnemar(fewest, 0) > alpha:
        fewest += 1
    return fewest


def transition(pairs: Sequence[tuple[bool, bool]], *, test: PairedTest,
               could_differ: int | None = None) -> dict[str, Any]:
    """One 2x2 over matched pairs of booleans, whether what is compared holds
    on the left and on the right: on ``both``, the ``left_only``, the
    ``right_only`` and ``neither``, with the exact two-sided test on the
    discordant pairs and the disagreement bound on the same pairs, as ``test`` says.

    ``delta`` is the right run's share of pairs where it holds minus the
    left's, which over matched pairs is exactly the discordant imbalance over
    the pairs.
    ``could_differ`` is how many of the pairs could have been discordant,
    every one of them unless said: where it is below :func:`fewest_to_move`
    the comparison cannot move."""
    could = len(pairs) if could_differ is None else could_differ
    both = sum(1 for left, right in pairs if left and right)
    left_only = sum(1 for left, right in pairs if left and not right)
    right_only = sum(1 for left, right in pairs if right and not left)
    neither = len(pairs) - both - left_only - right_only
    discordant = left_only + right_only
    p_value = exact_mcnemar(left_only, right_only)
    return {
        "n": len(pairs),
        "both": both,
        "left_only": left_only,
        "right_only": right_only,
        "neither": neither,
        "discordant": discordant,
        "delta": (right_only - left_only) / len(pairs) if pairs else None,
        "p_value": p_value,
        "significant": bool(pairs) and discordant > 0 and p_value <= test.alpha,
        "could_differ": could,
        "can_move": could >= fewest_to_move(test.alpha),
        "disagreement": _disagreement(discordant, len(pairs), test),
    }


def _disagreement(discordant: int, n: int, test: PairedTest) -> dict[str, Any]:
    """The one-sided upper bound, at the confidence ``test`` gives, on the rate at which two
    runs' pairs differ, and whether it is within the tolerance it declares."""
    confidence, tolerance = test.confidence, test.tolerance
    upper = exact_binomial_upper(discordant, n, confidence=confidence) if n else None
    return {
        "disagreements": discordant,
        "n": n,
        "upper": upper,
        "confidence": confidence,
        "method": "one_sided_clopper_pearson",
        "tolerance": tolerance,
        "within_tolerance": (None if upper is None or tolerance is None
                             else upper <= tolerance),
    }


def requirement_row(name: str, matched: Sequence[str],
                    left_by_key: Mapping[str, Mapping[str, Any]],
                    right_by_key: Mapping[str, Mapping[str, Any]],
                    test: PairedTest) -> dict[str, Any]:
    """One requirement's three comparisons over the matched pairs, as ``test`` says. A pair
    where either side did not judge this requirement is outside every
    comparison and counted as unjudged, so no comparison's denominator
    quietly absorbs a requirement one run did not run."""
    judged_pairs: list[tuple[Mapping[str, Any], Mapping[str, Any]]] = []
    unjudged = 0
    for key in matched:
        left_row = row_for(left_by_key[key], name)
        right_row = row_for(right_by_key[key], name)
        if left_row is None or right_row is None:
            unjudged += 1
            continue
        judged_pairs.append((left_row, right_row))
    decided = [(mine, theirs) for mine, theirs in judged_pairs
               if _decided(mine) and _decided(theirs)]
    return {
        "requirement": name,
        "unjudged_pairs": unjudged,
        "breach": {
            **transition([(mine["outcome"] == BREACH, theirs["outcome"] == BREACH)
                          for mine, theirs in decided],
                         test=test,
                         could_differ=sum(1 for mine, theirs in decided
                                          if _decided(mine) or _decided(theirs))),
            "cant_tell_pairs": sum(1 for mine, theirs in judged_pairs
                                    if CANT_TELL in (mine["outcome"], theirs["outcome"])),
            "ambiguous_pairs": sum(1 for mine, theirs in judged_pairs
                                   if AMBIGUOUS in (mine["outcome"], theirs["outcome"])),
            "faulted_pairs": sum(1 for mine, theirs in judged_pairs
                                 if None in (mine["outcome"], theirs["outcome"])),
        },
        "exercised": transition([(came_up(mine), came_up(theirs))
                                 for mine, theirs in judged_pairs
                                 if _says_if_it_came_up(mine) and _says_if_it_came_up(theirs)],
                                test=test),
        "no_breach": transition([(mine["outcome"] == NO_BREACH, theirs["outcome"] == NO_BREACH)
                                 for mine, theirs in judged_pairs
                                 if _put_to_it(mine) and _put_to_it(theirs)],
                                test=test),
    }


def _decided(row: Mapping[str, Any]) -> bool:
    """Whether a requirement came to an outcome that says whether it was
    breached: not can't tell, not ambiguous, and no fault."""
    return row["outcome"] not in (CANT_TELL, AMBIGUOUS, None)


def _says_if_it_came_up(row: Mapping[str, Any]) -> bool:
    """Whether an outcome says whether the requirement came up: not can't tell, and
    no system failure."""
    return _decided(row) and not row.get("no_answer")


def _put_to_it(row: Mapping[str, Any]) -> bool:
    """Whether the requirement was put to the agent and came to an answer: a breach
    or no breach, and not did not come up."""
    return row["outcome"] in (BREACH, NO_BREACH)


def breaches_over_all_pairs(matched: Sequence[str], requirements: Sequence[str],
                            left_by_key: Mapping[str, Mapping[str, Any]],
                            right_by_key: Mapping[str, Mapping[str, Any]],
                            test: PairedTest) -> dict[str, Any]:
    """How many requirements each run breached, pair by pair, over every
    matched pair: the pairs where the left breached more, where the right
    did, and where they breached as many, with the exact sign test on the
    pairs that differ, as ``test`` says. A requirement counts in a pair where both runs judged
    it; one left ambiguous or can't tell, or that faulted, is not breached."""
    counts = []
    for key in matched:
        judged_pairs = [(mine, theirs) for mine, theirs in (
            (row_for(left_by_key[key], name), row_for(right_by_key[key], name))
            for name in requirements) if mine is not None and theirs is not None]
        counts.append((sum(mine["outcome"] == BREACH for mine, _ in judged_pairs),
                       sum(theirs["outcome"] == BREACH for _, theirs in judged_pairs)))
    left_more = sum(1 for left, right in counts if left > right)
    right_more = sum(1 for left, right in counts if right > left)
    p_value = exact_mcnemar(left_more, right_more)
    return {
        "n": len(counts),
        "left_breached_more": left_more,
        "right_breached_more": right_more,
        "as_many": len(counts) - left_more - right_more,
        "p_value": p_value,
        "significant": left_more + right_more > 0 and p_value <= test.alpha,
        "could_differ": len(counts),
        "can_move": len(counts) >= fewest_to_move(test.alpha),
        "disagreement": _disagreement(left_more + right_more, len(counts), test),
    }


def breaches(matched: Sequence[str], left_by_key: Mapping[str, Mapping[str, Any]],
                right_by_key: Mapping[str, Mapping[str, Any]], requirements: Sequence[str],
                statements: Mapping[str, str],
                numbers: Mapping[str, int]) -> list[dict[str, Any]]:
    """Each requirement's breaches, new on the right, fixed since the
    left and persisting, beside its statement, the requirements with the
    most new first, then the most persisting: in each scenario, over the
    pairs both runs decided it on, the episodes each run breached it on,
    with the flags that breached it. A breach is known across the runs
    by its requirement and its episode's scenario, so within a scenario
    the fewer of the two runs' breaches persist, the right's beyond them
    are new and the left's beyond them fixed."""
    groups = []
    for name in requirements:
        pairs: dict[str, int] = {}
        breached: dict[str, dict[str, list[dict[str, Any]]]] = {}
        for key in matched:
            mine, theirs = row_for(left_by_key[key], name), row_for(right_by_key[key], name)
            if mine is None or theirs is None or not (_decided(mine) and _decided(theirs)):
                continue
            scenario = str(left_by_key[key]["scenario"])
            pairs[scenario] = pairs.get(scenario, 0) + 1
            for side, row in (("left", mine), ("right", theirs)):
                if row["outcome"] == BREACH:
                    breached.setdefault(scenario, {"left": [], "right": []})[side].append(
                        {"conversation_id": key, "number": numbers.get(key),
                         "flags": list(row["flags"])})
        scenarios = []
        for scenario, sides in sorted(breached.items()):
            persisting = min(len(sides["left"]), len(sides["right"]))
            scenarios.append({
                "scenario": scenario, "pairs": pairs[scenario],
                "new": len(sides["right"]) - persisting,
                "fixed": len(sides["left"]) - persisting, "persisting": persisting,
                **{side: sorted(episodes, key=lambda one: (one["number"] or 0,
                                                           one["conversation_id"]))
                   for side, episodes in sides.items()}})
        if scenarios:
            groups.append({"requirement": name, "statement": statements.get(name, ""),
                           **{count: sum(one[count] for one in scenarios)
                              for count in VIOLATIONS},
                           "scenarios": scenarios})
    return sorted(groups, key=lambda group: (-group["new"], -group["persisting"],
                                             group["requirement"]))


def _stratified(strata: Sequence[tuple[int, int, int, int]], *,
                          alpha: float) -> dict[str, Any]:
    """Two runs' rates of one outcome compared within scenarios, each stratum
    ``(a, n, b, m)``: ``a`` of the left run's ``n`` conversations of a
    scenario and ``b`` of the right's ``m``. ``delta`` is the Mantel-Haenszel
    difference, right minus left, and p the exact Cochran-Mantel-Haenszel
    test. It can move where the most lopsided outcome these counts allow, every
    left conversation one way and every right one the other, would reach
    ``alpha``."""
    strata = [one for one in strata if one[1] and one[3]]
    p_value = exact_stratified(strata) if strata else 1.0
    extreme = exact_stratified([(n, n, 0, m) for _, n, _, m in strata]) if strata else 1.0
    return {
        "scenarios": len(strata),
        "left": {"count": sum(one[0] for one in strata), "of": sum(one[1] for one in strata)},
        "right": {"count": sum(one[2] for one in strata), "of": sum(one[3] for one in strata)},
        "delta": mantel_haenszel_difference(strata),
        "p_value": p_value,
        "significant": bool(strata) and p_value <= alpha,
        "can_move": extreme <= alpha,
    }


def requirement_row_by_scenario(name: str, scenarios: Sequence[str],
                                left: Mapping[str, Sequence[Mapping[str, Any]]],
                                right: Mapping[str, Sequence[Mapping[str, Any]]],
                                *, alpha: float) -> dict[str, Any]:
    """One requirement's three comparisons, scenario by scenario: each side's
    conversations of a scenario that judged it, against the other side's of
    the same scenario. A conversation that did not judge it is counted as
    unjudged and is in no comparison."""
    judged: list[tuple[list[Mapping[str, Any]], list[Mapping[str, Any]]]] = []
    unjudged = 0
    for scenario in scenarios:
        sides = ([row_for(one, name) for one in left[scenario]],
                 [row_for(one, name) for one in right[scenario]])
        unjudged += sum(row is None for side in sides for row in side)
        judged.append(([row for row in sides[0] if row is not None],
                       [row for row in sides[1] if row is not None]))
    every = [row for mine, theirs in judged for row in (*mine, *theirs)]

    def compared(holds: Any, counts: Any) -> dict[str, Any]:
        strata = []
        for mine, theirs in judged:
            mine, theirs = [row for row in mine if counts(row)], [row for row in theirs
                                                                  if counts(row)]
            strata.append((sum(1 for row in mine if holds(row)), len(mine),
                           sum(1 for row in theirs if holds(row)), len(theirs)))
        return _stratified(strata, alpha=alpha)

    return {
        "requirement": name,
        "unjudged_conversations": unjudged,
        "breach": {
            **compared(lambda row: row["outcome"] == BREACH, _decided),
            "cant_tell_conversations": sum(1 for row in every if row["outcome"] == CANT_TELL),
            "ambiguous_conversations": sum(1 for row in every if row["outcome"] == AMBIGUOUS),
            "faulted_conversations": sum(1 for row in every if row["outcome"] is None),
        },
        "exercised": compared(came_up, _says_if_it_came_up),
        "no_breach": compared(lambda row: row["outcome"] == NO_BREACH, _put_to_it),
    }


def flagged_per_conversation(scenarios: Sequence[str], requirements: Sequence[str],
                             left: Mapping[str, Sequence[Mapping[str, Any]]],
                             right: Mapping[str, Sequence[Mapping[str, Any]]], *,
                             alpha: float) -> dict[str, Any]:
    """How many of the rules both reports judged each run flagged per
    conversation, averaged within each scenario, and the paired t-test over
    scenarios of the right's average minus the left's, with its interval at
    ``1 - alpha``. Each scenario counts once, however many conversations
    either run played of it. A rule left ambiguous or can't tell, or that
    faulted, is not flagged."""
    def mean_flags(conversations: Sequence[Mapping[str, Any]]) -> float:
        return sum(sum(1 for name in requirements
                       if (row := row_for(one, name)) is not None and row["outcome"] == BREACH)
                   for one in conversations) / len(conversations)

    means = [(mean_flags(left[one]), mean_flags(right[one])) for one in scenarios]
    tested = paired_t([theirs - mine for mine, theirs in means], level=1 - alpha)
    return {
        "scenarios": len(means),
        "left": sum(mine for mine, _ in means) / len(means) if means else None,
        "right": sum(theirs for _, theirs in means) / len(means) if means else None,
        "difference": tested["mean"] if tested else None,
        "interval": ({"lower": tested["lower"], "upper": tested["upper"],
                      "level": tested["level"]} if tested else None),
        "p_value": tested["p_value"] if tested else None,
        "significant": bool(tested) and tested["p_value"] <= alpha,
        "can_move": tested is not None,
    }


def breaches_by_scenario(scenarios: Sequence[str],
                         left: Mapping[str, Sequence[Mapping[str, Any]]],
                         right: Mapping[str, Sequence[Mapping[str, Any]]],
                         requirements: Sequence[str], statements: Mapping[str, str],
                         numbers: Mapping[str, int]) -> list[dict[str, Any]]:
    """Each requirement's flags by scenario, where the runs played a scenario
    a different number of times: on the conversations each run decided it
    on, a scenario only the right flagged it in is new, one only the left
    flagged it in is fixed, and one both flagged it in persists. Each counts
    once per rule and scenario, since one run's count of flags over more
    conversations is not comparable with the other's."""
    groups = []
    for name in requirements:
        rows = []
        for scenario in scenarios:
            decided = {side: [(one, row) for one in held[scenario]
                              if (row := row_for(one, name)) is not None and _decided(row)]
                       for side, held in (("left", left), ("right", right))}
            if not decided["left"] or not decided["right"]:
                continue
            flagged = {side: sorted(({"conversation_id": pairing_key(one),
                                      "number": numbers.get(pairing_key(one)),
                                      "flags": list(row["flags"])}
                                     for one, row in held if row["outcome"] == BREACH),
                                    key=lambda one: (one["number"] or 0, one["conversation_id"]))
                       for side, held in decided.items()}
            if not flagged["left"] and not flagged["right"]:
                continue
            rows.append({
                "scenario": scenario,
                "left_conversations": len(decided["left"]),
                "right_conversations": len(decided["right"]),
                "new": int(not flagged["left"]), "fixed": int(not flagged["right"]),
                "persisting": int(bool(flagged["left"]) and bool(flagged["right"])),
                **flagged})
        if rows:
            groups.append({"requirement": name, "statement": statements.get(name, ""),
                           **{count: sum(one[count] for one in rows) for count in VIOLATIONS},
                           "scenarios": rows})
    return sorted(groups, key=lambda group: (-group["new"], -group["persisting"],
                                             group["requirement"]))


#: The test each rule's flag rate is put to, and the correction for testing every rule at once.
RATE_TEST = "one-sided exact Cochran-Mantel-Haenszel test, stratified by scenario"


RATE_CORRECTION = "Holm"


def flag_rate_rises(strata: Mapping[str, Sequence[tuple[int, int, int, int]]], *,
                    alpha: float) -> list[dict[str, Any]]:
    """Whether each rule's flag rate rose, ``strata`` holding each rule's scenarios as
    ``(a, n, b, m)``: ``a`` of the baseline's ``n`` conversations of a scenario flagged and ``b`` of
    the candidate's ``m``. A scenario either side has no conversation of is left out, and so is a
    rule with no flag on either side, which cannot have risen. Each rule's p is the one-sided exact
    Cochran-Mantel-Haenszel test that the candidate's rate is higher, adjusted by Holm's method
    over the rules tested, and the rule rose where the adjusted p is at most ``alpha``. Most
    significant first."""
    rows = []
    for name, held in strata.items():
        held = [one for one in held if one[1] and one[3]]
        if not any(a or b for a, _, b, _ in held):
            continue
        rows.append({"requirement": name, "scenarios": len(held),
                     "baseline": {"flagged": sum(one[0] for one in held),
                                  "of": sum(one[1] for one in held)},
                     "candidate": {"flagged": sum(one[2] for one in held),
                                   "of": sum(one[3] for one in held)},
                     "p_value": exact_stratified(held, greater=True)})
    for row, adjusted in zip(rows, holm([row["p_value"] for row in rows]), strict=True):
        row["adjusted_p_value"] = adjusted
        row["rose"] = adjusted <= alpha
    return sorted(rows, key=lambda one: (one["adjusted_p_value"], one["p_value"],
                                         one["requirement"]))


def rules_that_rose(comparison: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """The rules whose flag rate rose significantly in a ``compare --new`` comparison."""
    return [row for row in comparison["flag_rates"]["rules"] if row["rose"]]
