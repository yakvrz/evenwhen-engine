"""The figures the results report states: counts and rates by rule and by scenario, the exact test
of a rule's change against an earlier version, the difference in flags per conversation, the rules
that apply to nearly every conversation, and the answers that couldn't be decided. Nothing here
words a figure.

**A rule that applies to nearly every conversation** is one with no condition in its code that
applied to at least :data:`NEARLY_EVERY` percent of them (:func:`nearly_every`). Both tests are
needed: how often a rule applied also picks concrete rules central to the agent's job, and its code
also picks narrower rules the judge rarely finds applying. Its flags keep counting in every figure,
and get a line of their own beside them."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from evenwhen.core.contracts import AMBIGUOUS, CANT_TELL
from evenwhen.core.quotes import folded_label
from evenwhen.core.stats import (
    DEFAULT_RESAMPLES,
    bootstrap_interval,
    fisher_exact,
    stratified_bootstrap,
    wilson_ci,
)
from evenwhen.evaluation.ambiguous_readings import interpretations_of
from evenwhen.evaluation.document import Point
from evenwhen.evaluation.report_readers import is_pending, system_failed
from evenwhen.evaluation.results_run import Run, Version
from evenwhen.package.call_record import measured_in
from evenwhen.package.metrics import pooled, unit_of
from evenwhen.package.outcomes import CODE
from evenwhen.package.speech_figures import FIGURES

#: The percentage of conversations a rule with no condition in code must apply to, to be marked as
#: applying to nearly every conversation.
NEARLY_EVERY = 90

#: The chance a rule's exact test has to fall under for the summary to call a change significant.
SIGNIFICANT = 0.05


def scenario_counts(report: Mapping[str, Any]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for episode in report["conversations"]:
        counts[episode["scenario"]] = counts.get(episode["scenario"], 0) + 1
    return counts


def rule_order(ran: Run) -> list[str]:
    """The rules that have something to read, those with the most first-pass flags and second-pass
    rejections first, then those with the most ambiguous answers."""
    rules = ran.now.rules

    def rejected(name: str) -> int:
        return (rules[name].get("second_pass") or {}).get("rejected", 0)

    named = [name for name, one in rules.items() if one["flags"] or one["ambiguous"]]
    return sorted(named, key=lambda name: (-rules[name]["flags"], -rejected(name),
                                           -rules[name]["ambiguous"], name))


def applied_count(rule: Mapping[str, Any]) -> int:
    return rule["came_up"]["by_code"] + rule["came_up"]["by_model"]


def counted_flags(rule: Mapping[str, Any]) -> int:
    """A rule's flags, leaving out any the second pass rejected and the audio judge's, which are
    experimental."""
    return (rule["flags"] - (rule.get("second_pass") or {}).get("rejected", 0)
            - rule.get("experimental", 0))


def nearly_every(ran: Run) -> list[str]:
    """The rules that apply to nearly every conversation, as the module says, in the order the
    report lists them. A report that doesn't say which rules have no condition in code marks
    none."""
    rules = ran.now.rules
    return [one["requirement"] for one in ran.report["requirements"]
            if one.get("unconditional") and one["requirement"] in rules
            and 100 * applied_count(rules[one["requirement"]])
            >= NEARLY_EVERY * rules[one["requirement"]]["played"]]


def flags_on(version: Version, names: Sequence[str]) -> int:
    """How many of ``version``'s flags are on the rules ``names``."""
    return sum(counted_flags(version.rules[name]) for name in names if name in version.rules)


def compared_rule(ran: Run, name: str) -> Mapping[str, Any] | None:
    """What the version compared with came to on a rule, where both have it in one wording."""
    if ran.was is None or ran.comparison is None:
        return None
    if any(one["requirement"] == name for one in ran.comparison["left_out"]):
        return None
    return ran.was.rules.get(name)


def rule_test(ran: Run, name: str) -> float | None:
    """The exact test of a rule's flag rate on the two versions; None where a side has no rate."""
    earlier, rule = compared_rule(ran, name), ran.now.rules.get(name)
    if earlier is None or rule is None or not applied_count(rule) or not applied_count(earlier):
        return None
    return fisher_exact(counted_flags(rule), applied_count(rule), counted_flags(earlier),
                        applied_count(earlier))


def flags_difference(ran: Run) -> tuple[float, float, float]:
    """How far this version's flags per conversation are from the version compared with, and the
    interval on it from resampling each version's conversations."""
    now, was = list(ran.now.tally["flags_on"].values()), list(ran.was.tally["flags_on"].values())
    replicates = stratified_bootstrap(
        [[[(0, float(one))] for one in now], [[(1, float(one))] for one in was]], 2,
        DEFAULT_RESAMPLES, "0")
    interval = bootstrap_interval([one[0] / len(now) - one[1] / len(was) for one in replicates])
    return (ran.now.per_conversation - ran.was.per_conversation, interval["lower"],
            interval["upper"])


def rule_changes(ran: Run) -> tuple[list[tuple[float, str, float, float]],
                                    list[tuple[float, str, float, float]]]:
    """The rules whose flag rate changed significantly, each as how far it moved, its name and its
    rate on the earlier version and on this one: those that fell, then those that rose."""
    fell, rose = [], []
    for name, rule in ran.now.rules.items():
        chance = rule_test(ran, name)
        if chance is None or chance >= SIGNIFICANT:
            continue
        earlier = compared_rule(ran, name)
        was, now = (counted_flags(earlier) / applied_count(earlier),
                    counted_flags(rule) / applied_count(rule))
        (fell if now < was else rose).append((abs(now - was), name, was, now))
    return fell, rose


def rate_rows(ran: Run) -> list[tuple[str, list[Point | None]]]:
    """Each rule with a flag on either version, and its flag rate on each, the earlier version's
    first where there is one; the highest rate on this version first."""
    rows = []
    for name, rule in ran.now.rules.items():
        earlier = compared_rule(ran, name)
        if not (counted_flags(rule) or (earlier is not None and counted_flags(earlier))):
            continue
        points = [point(counted_flags(rule), applied_count(rule))]
        if ran.was is not None:
            points.insert(0, point(counted_flags(earlier), applied_count(earlier))
                          if earlier is not None else None)
        rows.append((name, points))
    rows.sort(key=lambda one: (-(one[1][-1].rate if one[1][-1] else 0.0), one[0]))
    return rows


def flags_per_conversation(ran: Run) -> dict[str, int]:
    """How many flags that count each conversation has, by its ID."""
    flags: dict[str, int] = {}
    for one in ran.flags:
        flags[one.episode] = flags.get(one.episode, 0) + one.counts
    return flags


def earlier_metric_figures(ran: Run) -> list[Mapping[str, Any]] | None:
    """The run's metrics over the earlier version's conversations, where a page compares two
    versions and the earlier one's reports hold any; None otherwise."""
    if ran.was is None:
        return None
    reports = [report for _, _, report in ran.was.judged]
    units = {one["metric"]: unit_of(one) for report in reports
             for one in (report.get("metrics") or {}).get("figures") or ()}
    held = [one for report in reports for one in report["conversations"]]
    if not units:
        return None
    return pooled(held, units=list(units.items()), scenarios=(), manners=())["figures"]


def cant_tell_answers(report: Mapping[str, Any]
                      ) -> list[tuple[Mapping[str, Any], Mapping[str, Any]]]:
    """The answers nothing could settle, each with its conversation, leaving out those a truncated
    conversation set aside."""
    return [(episode, row) for episode in report["conversations"]
            for row in episode.get("requirements") or ()
            if row.get("outcome") == CANT_TELL and "set_aside" not in row]


def truncated_undecided(report: Mapping[str, Any]) -> list[tuple[Mapping[str, Any], list[str]]]:
    """Each truncated conversation, with the rules its truncation left undecided."""
    return [(episode, [row["requirement"] for row in episode.get("requirements") or ()
                       if "set_aside" in row]) for episode in report["conversations"]
            if episode.get("truncated") is not None]


def code_errors(report: Mapping[str, Any]) -> list[tuple[Mapping[str, Any], Mapping[str, Any]]]:
    """The answers left without an outcome because the rule's code raised an error, each with its
    conversation."""
    return [(episode, row) for episode in report["conversations"]
            for row in episode.get("requirements") or () if system_failed(row)
            and row.get("outcome") is None]


def pending_answers(report: Mapping[str, Any]
                    ) -> list[tuple[Mapping[str, Any], Mapping[str, Any]]]:
    """The answers still waiting on a prompt, each with its conversation."""
    return [(episode, row) for episode in report["conversations"]
            for row in episode.get("requirements") or () if is_pending(row)]


def not_played_planned(report: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """The conversations the run planned and didn't play, as the report's undecided list holds
    them."""
    return [one for one in report["not_decided"]
            if "requirement" not in one and "requirements" not in one]


def answers_undecided(report: Mapping[str, Any]) -> int:
    return sum(1 for episode in report["conversations"] for row in episode.get("requirements") or ()
               if row.get("outcome") in (AMBIGUOUS, CANT_TELL) or system_failed(row)
               or is_pending(row))


def point(flags: int, applied: int) -> Point | None:
    if not applied:
        return None
    interval = wilson_ci(flags, applied)
    return Point(flags, applied, interval["lower"], interval["upper"])


def checks_merged(flags: Sequence[Mapping[str, Any]]) -> list[tuple[Mapping[str, Any], int]]:
    """A rule's flags on one conversation, each with how many times it stands: a check code made
    is one line however many times it failed, with all it read."""
    merged: dict[Any, tuple[dict[str, Any], int]] = {}
    for flag in flags:
        if flag.get("decided_by") != CODE:
            merged[id(flag)] = (dict(flag), 1)
        elif flag["where"] in merged:
            held, times = merged[flag["where"]]
            held["reads"] = [*held.get("reads", ()), *flag.get("reads", ())]
            merged[flag["where"]] = (held, times + 1)
        else:
            merged[flag["where"]] = (dict(flag), 1)
    return list(merged.values())


def ambiguous_answers(report: Mapping[str, Any], rule: str | None = None
                      ) -> list[tuple[Mapping[str, Any], Mapping[str, Any]]]:
    return [(episode, row) for episode in report["conversations"]
            for row in episode.get("requirements") or ()
            if row.get("outcome") == AMBIGUOUS and rule in (None, row["requirement"])]


def ambiguous_groups(report: Mapping[str, Any]
                     ) -> list[list[tuple[Mapping[str, Any], Mapping[str, Any]]]]:
    """The ambiguous answers of ``report``, those resting on the same words, in the same place, for
    the same rule together, since rewriting those words settles them all; most answers first. An
    answer whose words its reason doesn't name stands alone."""
    groups: dict[tuple[str, ...], list[tuple[Mapping[str, Any], Mapping[str, Any]]]] = {}
    for episode, row in ambiguous_answers(report):
        held = interpretations_of(str(row.get("reason") or ""))
        key = ((row["requirement"], folded_label(held["label"]), " ".join(held["words"].split()))
               if held is not None else (row["requirement"], str(episode["conversation_id"])))
        groups.setdefault(key, []).append((episode, row))
    return sorted(groups.values(), key=lambda one: -len(one))


def rules_scenarios_missed(ran: Run, untested: Sequence[str]
                           ) -> list[tuple[str, Mapping[str, Any]]]:
    """Each rule that applied to fewer than half the conversations of the scenarios that cover it,
    as the report's ``covered`` says, least first, leaving out those ``untested`` lists, which
    applied to none at all."""
    missed = [(one["requirement"], one["covered"]) for one in ran.report["requirements"]
              if one["covered"]["conversations"] and one["requirement"] not in untested
              and 2 * one["covered"]["came_up"] < one["covered"]["conversations"]]
    return sorted(missed, key=lambda one: (one[1]["came_up"] / one[1]["conversations"], one[0]))


def measured(run: Path, rows: Sequence[Mapping[str, Any]],
             snapshot: Mapping[str, Any]) -> Mapping[str, Any] | None:
    spoken = [{"episode": row["episode"], "scenario": row["scenario"], "manner": row.get("manner"),
               "metrics": measured_in(run, row["speech"])} for row in rows if row.get("speech")]
    if not spoken:
        return None
    return pooled(spoken, units=FIGURES,
                  scenarios=[one["name"] for one in snapshot.get("scenarios") or ()],
                  manners=snapshot.get("manners") or ())
