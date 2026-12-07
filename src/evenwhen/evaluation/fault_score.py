"""What a package catches, scored on what was built: the one scorer.

Truth comes from what was built: planted faults say what was caught, and the clean
desk, a run with no fault planted, says how much is flagged where nothing was. A reader
never grants a catch, and takes one away only as the second reading the operator names
(below).

**A catch** is a breach on a rule a fault lists, on a conversation where it is
known to have triggered (`evaluation/fault_triggers.py`). A flag where triggering is unknown,
and a flag where the fault is known not to have triggered, are no catches, and stand on their
own.

The score (:func:`scored`) holds:

- ``rows``, one for each fault, rule and scenario: played, triggered, what was caught
  by code and by the judge, and each other answer, by whether it triggered, beside the
  clean desk's flags on the same rule and scenario;
- ``not_applied``, the rules judged on some conversation and applied on none, which no
  scenario tests;
- ``code`` and ``judge``, caught of triggered, each over the pairs it decided, kept
  apart and never pooled into one catch figure, each saying how many distinct
  faults and scenarios it rests on, the judge's interval clustered by fault;
- ``trigger_unknown`` and ``not_triggered``, each on its own;
- ``other_flags``, by rule, flags on the rules a fault doesn't list, against the
  clean desk on the same rule and scenario;
- ``clean``, by rule: played, came up by code and by model, flags, the flag share
  over came up with its bounds, each other answer, and the conversations on a
  scenario that covers the rule, of which how many it came up in, which tests a
  model's did not come up; flags per conversation; and a pooled figure, which
  stands only beside this table, with the bounds of a flag share, an interval
  resampled by conversation and another by rule, and flags over every pair put to code or a model,
  since a model saying did not come up more often raises the share over came up
  with no change in flags;
- ``flags_by_kind``, by rule: a quote, an omission or a moment the rule's code
  found, since nothing mechanically verifies an omission.

A system failure is left out of every share and counted on its own. Did not come
up is never counted as kept. ``calibrate --set-aside`` gives the same figures
without the runs named, so development conversations can be shown apart. A figure
with nothing to measure reads unmeasured, never 0.

**A second reading** (``kept_by``, ``answers``) says which flags count, never what a report
flagged. A flag decided by code is always kept, since what a model says does not settle what
code computed. A flag decided by a model is kept where the reader's latest answer on it is a
breach, not kept on any other answer, and not read again where it has none: unread, it stands,
so nothing unread passes as not kept. By rule, the flags and their share stay as judged, beside
how many were kept, not kept and not read again, and no count there is turned into a label.
What counts as a flag elsewhere (:func:`_counts`) is every flag but those read and not kept:
flags per conversation, the conversations holding one, the pooled figure and a catch. Their
denominators do not move: a pair the reader did not keep still came up, and a triggered pair it
did not keep is still one a model answered. Each says what it left out and how much of it was not
read again (:func:`~evenwhen.evaluation.fault_score_text.left_out_said`). Other counts of flags
stand as judged, whoever reads: those beside a fault's row, on a fault's other rules, by kind,
and where triggering is unknown or known not to have happened. Where no reader is named each
figure is as judged, and the headline says so.

A catch figure is stated as catching planted faults, never as recall: a breach unlike
any planted one goes uncounted.

The score holds, as fields, the rules no fault lists, ``rules_without_fault``, and each fault and
rule it lists that it is known never to have triggered on, ``never_triggered``.

A fault that survives is read like any error, and is given its cause beside the
package: no scenario reached it, so it never triggered; a verdict missed it; or the
mutant changes nothing a conversation can show, an equivalent mutant, which is
left out of the runs scored.
"""
from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from pathlib import Path
from typing import Any

from evenwhen.core.contracts import (
    AMBIGUOUS,
    BREACH,
    CANT_TELL,
    DID_NOT_COME_UP,
    NO_BREACH,
)
from evenwhen.core.stats import DEFAULT_RESAMPLES, weighted_share
from evenwhen.evaluation.fault_pairs import Held, by_setup
from evenwhen.evaluation.fault_triggers import FIRED, FIRINGS, NOT_FIRED, UNKNOWN
from evenwhen.evaluation.judge_setup import setup_parts
from evenwhen.evaluation.judged_pairs import SYSTEM_FAILED
from evenwhen.evaluation.readings import (
    FLAG_KEPT,
    FLAG_NOT_KEPT,
    FLAG_NOT_READ,
    Answers,
    read_again_counts,
)
from evenwhen.evaluation.report import breach_share
from evenwhen.evaluation.report_readers import rules_not_applied_in
from evenwhen.package.outcomes import CODE

# -- what a second reading counts ---------------------------------------------------------------


def _counts(pair: Mapping[str, Any]) -> bool:
    """Whether ``pair`` counts as a flag: it came to a breach, it is not one the second
    reading named read and did not keep, and the audio judge did not decide it, whose flags are
    experimental and counted apart (:func:`_experimental`)."""
    return (pair["answer"] == BREACH and pair["read_again"] != FLAG_NOT_KEPT
            and not pair["experimental"])


def _experimental(pairs: Sequence[Mapping[str, Any]]) -> int:
    """How many of ``pairs`` are flags the audio judge decided: experimental, and counted in
    no figure of flags. A second reading's answer on one is not counted either."""
    return sum(1 for one in pairs if one["answer"] == BREACH and one["experimental"])


def _second_reading(held: Held, pairs: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """What the second reading ``held`` names came to on the flags of ``pairs``, by who decided
    them, as a field of what they are figures of; no field where none is named. Every flag is
    kept, not kept or not read again, a flag decided by code always kept."""
    if held.kept_by is None:
        return {}
    came_to = read_again_counts([one["read_again"] for one in pairs])
    by_code = sum(1 for one in pairs if one["answer"] == BREACH and one["by"] == CODE)
    return {"second_pass": {
        "annotator": held.kept_by, "flags_by_code": by_code,
        "flags_by_a_model": sum(came_to.values()), "confirmed": by_code + came_to[FLAG_KEPT],
        "rejected": came_to[FLAG_NOT_KEPT], "not_re_read": came_to[FLAG_NOT_READ]}}


# -- one fault, rule and scenario --------------------------------------------------------------


def _counted(pairs: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    """What ``pairs`` came to, each by the answer it came to and who said so where
    both code and a model can say it."""
    def of(answer: str, by: str | None = None) -> int:
        return sum(1 for one in pairs if one["answer"] == answer
                   and (by is None or (one["by"] == CODE) == (by == CODE)))

    return {"played": len(pairs),
            "code_flags": of(BREACH, CODE), "judge_flags": of(BREACH, "model"),
            "code_no_breach": of(NO_BREACH, CODE), "judge_no_breach": of(NO_BREACH, "model"),
            "code_did_not_come_up": of(DID_NOT_COME_UP, CODE),
            "judge_did_not_come_up": of(DID_NOT_COME_UP, "model"),
            "ambiguous": of(AMBIGUOUS), "cant_tell": of(CANT_TELL),
            "system_failed": of(SYSTEM_FAILED)}


def _rests_on(pairs: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    """How many distinct faults and scenarios ``pairs`` rest on."""
    return {"faults": len({one["agent_version"] for one in pairs}),
            "scenarios": len({one["scenario"] for one in pairs})}


def _clean_on(clean: Mapping[tuple[str, str], Mapping[str, Any]],
              rule: str, scenario: str) -> dict[str, int]:
    """The clean desk on one rule and scenario: how many conversations it played, how many it
    flagged, and of those how many code flagged and how many a model did, since a rule whose
    code and judge both decide is compared part by part."""
    mine = [one for one in clean.values()
            if one["requirement"] == rule and one["scenario"] == scenario]
    flagged = [one for one in mine if one["answer"] == BREACH]
    by_code = sum(1 for one in flagged if one["by"] == CODE)
    return {"played": len(mine), "flags": len(flagged), "code_flags": by_code,
            "judge_flags": len(flagged) - by_code}


def _rows(held: Held) -> list[dict[str, Any]]:
    """One row for each fault, rule and scenario (:func:`scored`)."""
    grouped: dict[tuple[str, str, str], list[Mapping[str, Any]]] = {}
    for pair in held.planted.values():
        grouped.setdefault((pair["agent_version"], pair["requirement"], pair["scenario"]),
                           []).append(pair)
    rows = []
    for (version, rule, scenario), pairs in sorted(grouped.items()):
        by_firing = {state: _counted([one for one in pairs if one["triggered"] == state])
                     for state in FIRINGS}
        by_a_model = [one for one in pairs if one["triggered"] == FIRED and one["by"] != CODE]
        rows.append({"agent_version": version, "of": held.faults[version]["of"],
                     "requirement": rule,
                     "scenario": scenario, "played": len(pairs),
                     "triggered": {state: by_firing[state]["played"] for state in FIRINGS},
                     "read_from": sorted({one["read_from"] for one in pairs if one["read_from"]}),
                     "detected_by_code": by_firing[FIRED]["code_flags"],
                     "detected_by_judge": sum(1 for one in by_a_model if _counts(one)),
                     **_second_reading(held, by_a_model),
                     "by_trigger": by_firing,
                     "clean": _clean_on(held.clean, rule, scenario),
                     "pairs": [{key: one[key] for key in ("conversation", "run_id",
                                                          "conversation_id",
                                                          "triggered", "answer", "by")}
                               for one in pairs]})
    return rows


# -- the summaries -----------------------------------------------------------------------------


def _code_line(held: Held, pairs: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Code's catches: of the pairs where the fault fired and code decided, those
    it flagged, each kept. Can't tell, where a stop or a cut-off kept code from deciding, is
    no miss of its, and stands among what is left unsaid."""
    decided = [one for one in pairs if one["triggered"] == FIRED and one["by"] == CODE
               and one["answer"] in (BREACH, NO_BREACH, DID_NOT_COME_UP)]
    return {"detected": sum(1 for one in decided if one["answer"] == BREACH), "of": len(decided),
            **_rests_on(decided), **_second_reading(held, decided)}


def _judge_line(held: Held, pairs: Sequence[Mapping[str, Any]], resamples: int,
                seed: str) -> dict[str, Any]:
    """The judge's catches: of the pairs where the fault fired and a model was
    asked and answered, those it flagged and a second reading did not read and leave short of
    a breach, with the share and its interval, resampled by fault, and what each other answer
    came to."""
    asked = [one for one in pairs if one["triggered"] == FIRED and one["by"] != CODE
             and one["answer"] != SYSTEM_FAILED]
    share = weighted_share([("", one["agent_version"], _counts(one), 1.0) for one in asked],
                           resamples, seed)

    def of(answer: str) -> int:
        return sum(1 for one in asked if one["answer"] == answer)

    return {"detected": share["count"], "of": share["of"], "rate": share["rate"],
            "interval": share["interval"], **_rests_on(asked), "no_breach": of(NO_BREACH),
            "did_not_come_up": of(DID_NOT_COME_UP), "ambiguous": of(AMBIGUOUS),
            "cant_tell": of(CANT_TELL), "experimental": _experimental(asked),
            **_second_reading(held, asked)}


def _beside_clean(pairs: Sequence[Mapping[str, Any]],
                  clean: Mapping[tuple[str, str], Mapping[str, Any]]) -> dict[str, int]:
    """The judge's catches by what the clean desk's judge came to on the same rule and
    scenario: played and never flagged by a model, flagged by one too, or not played. A flag
    where a fault fired also falls where the judge flags the rule with no fault at all; a flag
    code raised on the clean desk is another part of the rule and doesn't count here."""
    tally = {"never_flagged": 0, "also_flagged": 0, "not_played": 0}
    for one in pairs:
        if one["triggered"] == FIRED and one["by"] != CODE and _counts(one):
            there = _clean_on(clean, one["requirement"], one["scenario"])
            tally["not_played" if not there["played"]
                  else "also_flagged" if there["judge_flags"] else "never_flagged"] += 1
    return tally


def _state_line(pairs: Sequence[Mapping[str, Any]], state: str) -> dict[str, Any]:
    """The pairs of one firing state, on their own: how many, what they rest on,
    and what they came to, flags by code and by a model counted apart."""
    mine = [one for one in pairs if one["triggered"] == state]
    tally = _counted(mine)
    return {"pairs": len(mine), **_rests_on(mine), **tally,
            "flags": tally["code_flags"] + tally["judge_flags"]}


def _system_failed_line(pairs: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """The pairs the system failed on, in no share, whatever their firing."""
    mine = [one for one in pairs if one["answer"] == SYSTEM_FAILED]
    return {"pairs": len(mine), **_rests_on(mine)}


def _other_flags(held: Held) -> list[dict[str, Any]]:
    """Flags on the rules a fault doesn't list, by rule, each against the clean desk
    on the same rule and on the scenarios the faults' runs played it on, each scenario
    kept beside the sum, since the two may play them in different mixes."""
    by_rule: dict[str, dict[str, list[Mapping[str, Any]]]] = {}
    for pair in held.other.values():
        by_rule.setdefault(pair["requirement"], {}).setdefault(pair["scenario"], []).append(pair)
    rows = []
    for rule, scenarios in sorted(by_rule.items()):
        each = [{"scenario": scenario, "played": len(pairs),
                 "flags": sum(1 for one in pairs if one["answer"] == BREACH),
                 "clean": _clean_on(held.clean, rule, scenario)}
                for scenario, pairs in sorted(scenarios.items())]
        rows.append({"requirement": rule, "played": sum(one["played"] for one in each),
                     "flags": sum(one["flags"] for one in each),
                     "clean": {"played": sum(one["clean"]["played"] for one in each),
                               "flags": sum(one["clean"]["flags"] for one in each)},
                     "scenarios": each})
    return rows


def _clean_rule(held: Held, rule: str, pairs: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """One rule on the clean desk (:func:`scored`), its flags as judged, beside what a second
    reading came to on them."""
    tally = _counted(pairs)
    up = [one for one in pairs if one["came_up"]]
    covered = [one for one in pairs if one["covered"]]
    flags = tally["code_flags"] + tally["judge_flags"]
    return {"requirement": rule, "played": len(pairs),
            "came_up": {"by_code": sum(1 for one in up if one["by"] == CODE),
                        "by_model": sum(1 for one in up if one["by"] != CODE)},
            "flags": flags, "experimental": _experimental(pairs),
            **_second_reading(held, pairs),
            **({"share": breach_share(flags, tally["ambiguous"], len(up))}
               if up else {"share": None}),
            "ambiguous": tally["ambiguous"], "cant_tell": tally["cant_tell"],
            "did_not_come_up": (tally["code_did_not_come_up"]
                                + tally["judge_did_not_come_up"]),
            "system_failed": tally["system_failed"],
            "covered": {"conversations": len(covered),
                        "came_up": sum(1 for one in covered if one["came_up"])}}


def _pooled_interval(up: Sequence[Mapping[str, Any]], cluster: str, resamples: int,
                     seed: str) -> dict[str, Any] | None:
    """The interval of the pooled flag share, resampled by ``cluster``, that holds both
    its bounds: from below the share with ambiguous all no breach to above the share with
    ambiguous all breach."""
    def interval(ambiguous_counts: bool) -> dict[str, Any] | None:
        return weighted_share([("", one[cluster],
                                _counts(one) or (ambiguous_counts and one["answer"] == AMBIGUOUS),
                                1.0) for one in up], resamples, seed)["interval"]

    below, above = interval(False), interval(True)
    return {**below, "upper": above["upper"]} if below and above else None


def _clean_desk(held: Held, requirements: Sequence[str], resamples: int,
                seed: str) -> dict[str, Any]:
    """The clean desk: each rule, flags per conversation, and the pooled figure: its
    flags over the pairs that came up, ``rate`` with ambiguous all no breach and
    ``highest`` with ambiguous all breach, each interval holding both, resampled by
    conversation and by rule; and its flags over the pairs put to code or a model that came
    to an answer, leaving out what code settled as not coming up, so a model's saying
    more did not come up leaves this figure alone, a pair the system failed on counted
    apart. Flags per conversation and the pooled figure count what :func:`_counts` says."""
    pairs = list(held.clean.values())
    names = [*requirements, *sorted({one["requirement"] for one in pairs} - set(requirements))]
    by_rule = {name: [one for one in pairs if one["requirement"] == name] for name in names}
    flags_on: dict[str, int] = {}
    for one in pairs:
        if _counts(one):
            flags_on[one["conversation"]] = flags_on.get(one["conversation"], 0) + 1
    conversations = len(held.conversations)
    up = [one for one in pairs if one["came_up"]]
    flags = sum(1 for one in up if _counts(one))
    ambiguous = sum(1 for one in up if one["answer"] == AMBIGUOUS)
    share = breach_share(flags, ambiguous, len(up)) if up else None
    answered = [one for one in pairs if one["answer"] != SYSTEM_FAILED]
    judged = sum(1 for one in answered
                 if not (one["by"] == CODE and one["answer"] == DID_NOT_COME_UP))
    return {"conversations": conversations,
            "rules": [_clean_rule(held, name, by_rule[name]) for name in names if by_rule[name]],
            "flags_per_conversation": {
                "mean": (round(sum(flags_on.values()) / conversations, 2)
                         if conversations else None),
                "with_a_flag": len(flags_on)},
            "pooled": {"flags": flags, "ambiguous": ambiguous, "came_up": len(up),
                       "rate": share["lowest"] if share else None,
                       "highest": share["highest"] if share else None,
                       "by_conversation": _pooled_interval(up, "conversation", resamples, seed),
                       "by_rule": _pooled_interval(up, "requirement", resamples, seed),
                       "judged": judged, "system_failed": len(pairs) - len(answered),
                       "judged_rate": round(flags / judged, 4) if judged else None},
            "experimental": _experimental(pairs), **_second_reading(held, pairs)}


#: What a model's flag can rest on.
KINDS = ("quote", "omission", "moment")


def _flags_by_kind(held: Held, names: Sequence[str]) -> list[dict[str, Any]]:
    """What a model's flags rest on, by rule, on the clean desk and on a fault's rules."""
    def kinds(pairs: Sequence[Mapping[str, Any]], name: str) -> dict[str, int]:
        mine = [one for one in pairs if one["requirement"] == name]
        return {kind: sum(1 for one in mine if one["kind"] == kind) for kind in KINDS}

    clean, planted = list(held.clean.values()), [*held.planted.values(), *held.other.values()]
    rows = [{"requirement": name, "clean": kinds(clean, name), "faults": kinds(planted, name)}
            for name in names]
    return [one for one in rows if any(one[side][kind] for side in ("clean", "faults")
                                       for kind in KINDS)]


def _by_requirement(held: Held, names: Sequence[str]) -> list[dict[str, Any]]:
    """Each requirement's own figures, as a report's section opens with them: the
    pairs a fault fired in on it, those caught by code and by the judge, and its
    flags on the clean desk of those it came up in."""
    rows = []
    for name in names:
        fired = [one for one in held.planted.values()
                 if one["requirement"] == name and one["triggered"] == FIRED]
        clean = [one for one in held.clean.values() if one["requirement"] == name]
        rows.append({"requirement": name, "triggered": len(fired),
                     "detected_by_code": sum(1 for one in fired if one["answer"] == BREACH
                                           and one["by"] == CODE),
                     "detected_by_judge": sum(1 for one in fired if _counts(one)
                                            and one["by"] != CODE),
                     "clean_flags": sum(1 for one in clean if one["answer"] == BREACH),
                     "clean_came_up": sum(1 for one in clean if one["came_up"])})
    return rows


def _faults(held: Held) -> list[dict[str, Any]]:
    """Each fault as a disagreement reads it: what it breaks, its runs, its pairs
    fired, those caught, the pairs where it fired and nothing caught it, and whether
    every pair is known not to have fired."""
    rows = []
    for version, fault in sorted(held.faults.items()):
        pairs = [one for one in held.planted.values() if one["agent_version"] == version]
        fired = [one for one in pairs if one["triggered"] == FIRED]
        rows.append({**fault, "pairs": len(pairs), "triggered": len(fired),
                     "detected": sum(1 for one in fired if _counts(one)),
                     "never_triggered": bool(pairs) and all(one["triggered"] == NOT_FIRED
                                                        for one in pairs),
                     "missed_in": [{key: one[key] for key in ("run_id", "conversation_id",
                                                              "requirement")}
                                   for one in fired
                                   if one["answer"] in (NO_BREACH, DID_NOT_COME_UP)
                                   or one["read_again"] == FLAG_NOT_KEPT]})
    return rows


def detection_unknown(score: Mapping[str, Any]) -> list[str]:
    """The faults of a judge configuration's ``score`` whose detection isn't measured: played,
    known to have triggered on no pair, and not known never to have triggered, so whether they
    triggered is unknown on some pair."""
    return [one["agent_version"] for one in score["faults"]
            if one["pairs"] and not one["triggered"] and not one["never_triggered"]]


def _judged_again(held: Held) -> list[dict[str, Any]]:
    """Each fault and rule it lists whose run was judged again, with how many of its conversations
    it played, how many were flagged before that judging and how many are now."""
    rows = []
    for (version, name), tally in sorted(held.judged_again.items()):
        pairs = [one for one in held.planted.values()
                 if one["agent_version"] == version and one["requirement"] == name]
        now = sum(1 for one in pairs if one["answer"] == BREACH)
        rows.append({"agent_version": version, "requirement": name, "played": len(pairs),
                     "flags_before": now + tally["lost"] - tally["gained"], "flags_now": now})
    return rows


def _not_applied(held: Held, requirements: Sequence[str]) -> list[str]:
    """The rules, in the package's order, judged on some conversation and applied on none."""
    unapplied = set(rules_not_applied_in(held.reports))
    return [name for name in requirements if name in unapplied]


def _undetected(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Each fault and rule it lists that triggered on some conversation and was detected on
    fewer of them, with how many it ``triggered`` and was ``detected`` on, in the order of
    ``rows`` (:func:`_rows`)."""
    held: dict[tuple[str, str], list[int]] = {}
    for row in rows:
        counts = held.setdefault((row["agent_version"], row["requirement"]), [0, 0])
        counts[0] += row["triggered"][FIRED]
        counts[1] += row["detected_by_code"] + row["detected_by_judge"]
    return [{"agent_version": version, "requirement": rule, "triggered": fired,
             "detected": caught}
            for (version, rule), (fired, caught) in held.items() if fired and caught < fired]


def undetected(score: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Each fault and rule of a judge configuration's ``score`` that triggered and went
    undetected on some conversation (:func:`_undetected`), with the ``runs`` of that fault."""
    runs = {fault["agent_version"]: [one["run"] for one in fault["runs"]]
            for fault in score["faults"]}
    return [{**one, "runs": runs[one["agent_version"]]} for one in _undetected(score["rows"])]


def by_marks(judged: Sequence[tuple[str, Path, Mapping[str, Any]]]) -> list[dict[str, Any]]:
    """The fault rows of the reports ``judged``, each ``(run_id, its directory, a whole report)``,
    with triggering read from the mutant's marks alone, one entry for each judge configuration
    they were judged under, as :func:`gaps` reads a score."""
    found = []
    for _, reports in by_setup(judged):
        held = Held()
        for run_id, run, report in reports:
            held.add(run_id, run, report, {})
        rows = _rows(held)
        found.append({"rows": rows, "faults": _faults(held),
                      "never_triggered": _never_triggered(rows)})
    return found


def gaps(scores: Sequence[Mapping[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """What the injected faults of ``scores`` leave unmeasured, each fault once over the judge
    configurations: ``never_triggered``, each fault with the rules it lists that it is known never
    to have triggered on and how many conversations it was played on; ``trigger_unknown``, each
    fault with the rules it lists where triggering is unknown on some conversation, and on how
    many; and ``undetected``, each fault and rule that triggered and went undetected
    (:func:`undetected`), for each judge configuration. Each fault names its ``runs``."""
    never: dict[str, dict[str, Any]] = {}
    unknown: dict[str, dict[str, Any]] = {}
    found: list[dict[str, Any]] = []
    for score in scores:
        runs = {fault["agent_version"]: [one["run"] for one in fault["runs"]]
                for fault in score["faults"]}
        for one in score["never_triggered"]:
            held = never.setdefault(one["agent_version"], {
                "agent_version": one["agent_version"], "requirements": [], "conversations": 0,
                "runs": runs[one["agent_version"]]})
            if one["requirement"] not in held["requirements"]:
                held["requirements"].append(one["requirement"])
            held["conversations"] = max(held["conversations"], one["played"])
        counts: dict[tuple[str, str], int] = {}
        for row in score["rows"]:
            key = (row["agent_version"], row["requirement"])
            counts[key] = counts.get(key, 0) + row["triggered"][UNKNOWN]
        for (version, rule), count in counts.items():
            if not count:
                continue
            held = unknown.setdefault(version, {"agent_version": version, "requirements": [],
                                                "conversations": 0, "runs": runs[version]})
            if rule not in held["requirements"]:
                held["requirements"].append(rule)
            held["conversations"] = max(held["conversations"], count)
        found += undetected(score)
    return {"never_triggered": list(never.values()), "trigger_unknown": list(unknown.values()),
            "undetected": found}


def _never_triggered(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Each fault and rule it lists that it is known never to have triggered on, on any
    conversation of any scenario, with how many conversations it was ``played`` on, in the order
    of ``rows`` (:func:`_rows`)."""
    played: dict[tuple[str, str], list[int]] = {}
    for row in rows:
        held = played.setdefault((row["agent_version"], row["requirement"]), [0, 0])
        held[0] += row["played"]
        held[1] += row["triggered"][NOT_FIRED]
    return [{"agent_version": version, "requirement": rule, "played": count}
            for (version, rule), (count, not_fired) in played.items() if count == not_fired]


def scored(held: Held, requirements: Sequence[str], resamples: int, seed: str) -> dict[str, Any]:
    """One judge configuration's figures, as the module lists them, ``requirements`` in
    the package's order."""
    pairs = list(held.planted.values())
    rows = _rows(held)
    faulted = {name for fault in held.faults.values() for name in fault["breaks"]}
    return {"rows": rows, "not_applied": _not_applied(held, requirements),
            "rules_without_fault": [name for name in requirements if name not in faulted],
            "never_triggered": _never_triggered(rows),
            "code": _code_line(held, pairs), "judge": _judge_line(held, pairs, resamples, seed),
            "detected_beside_clean": _beside_clean(pairs, held.clean),
            "trigger_unknown": _state_line(pairs, UNKNOWN),
            "not_triggered": _state_line(pairs, NOT_FIRED),
            "system_failed": _system_failed_line(pairs),
            "other_flags": _other_flags(held),
            "clean": _clean_desk(held, requirements, resamples, seed),
            "flags_by_kind": _flags_by_kind(held, requirements),
            "requirements": _by_requirement(held, requirements),
            "faults": _faults(held), "judged_again": _judged_again(held)}


def mutation_score(judged: Sequence[tuple[str, Path, Mapping[str, Any]]],
                   requirements: Sequence[str],
                   firing: Mapping[tuple[str, str], Mapping[str, Any]] | None = None,
                   set_aside: Collection[str] = (), resamples: int = DEFAULT_RESAMPLES,
                   seed: str = "0", kept_by: str | None = None,
                   answers: Answers | None = None) -> list[dict[str, Any]]:
    """The score over ``judged``, each ``(run_id, its directory, a whole
    report)``, one entry for each judge configuration they were judged under: the setup's
    fields beside :func:`scored`'s, ``requirements`` in the package's order;
    ``firing`` as :func:`~evenwhen.evaluation.fault_triggers.read_firing` gives it; and, where
    the run ids ``set_aside`` name any run of the setup, ``without``, the same figures over the
    rest, with the ``runs`` left out. ``trigger_rows_unmatched`` counts the rows of ``firing``
    on no pair of a fault's rule the setup's reports hold. Where ``kept_by`` names a reader
    who read flags again and ``answers`` holds its latest answer on each pair it read, what
    counts as a flag is as the module's second reading says."""
    firing = firing or {}
    scores = []
    for setup, reports in by_setup(judged):
        entry: dict[str, Any] = {"setup": setup, "all": Held(kept_by, answers),
                                 "kept": Held(kept_by, answers), "left_out": []}
        for run_id, run, report in reports:
            entry["all"].add(run_id, run, report, firing)
            if run_id in set_aside:
                if run_id not in entry["left_out"]:
                    entry["left_out"].append(run_id)
            else:
                entry["kept"].add(run_id, run, report, firing)
        matched = {(one["conversation"], one["requirement"])
                   for one in entry["all"].planted.values()}
        scores.append({
            **setup_parts(entry["setup"]),
            **scored(entry["all"], requirements, resamples, seed),
            "trigger_rows_unmatched": len(set(firing) - matched),
            **({"without": {"runs": entry["left_out"],
                            **scored(entry["kept"], requirements, resamples, seed)}}
               if entry["left_out"] else {})})
    return scores


def flags_by_rule(judged: Sequence[tuple[str, Path, Mapping[str, Any]]],
                  requirements: Sequence[str], *, kept_by: str | None = None,
                  answers: Answers | None = None) -> dict[str, Any]:
    """What the reports ``judged`` flagged, each ``(run_id, its directory, a report)``, as the
    score gives a clean desk (:func:`scored`), whatever they were judged under and whether or not
    their agent is a mutant; and, beside it, ``flags_on``, how many flags count on each
    conversation, those with none among them, and ``by_code``, how many flags code decided on each
    rule. The results report reads no interval of the pooled figure, so it draws one resample."""
    held = Held(kept_by, answers)
    for run_id, run, report in judged:
        held.add(run_id, run, {**report, "mutant": None}, {})
    flags_on = dict.fromkeys(sorted(held.conversations), 0)
    by_code: dict[str, int] = {}
    for pair in held.clean.values():
        flags_on[pair["conversation"]] += _counts(pair)
        if pair["answer"] == BREACH and pair["by"] == CODE:
            by_code[pair["requirement"]] = by_code.get(pair["requirement"], 0) + 1
    return {**_clean_desk(held, requirements, 1, "0"), "flags_on": flags_on, "by_code": by_code}


def empty_score(requirements: Sequence[str]) -> dict[str, Any]:
    """The figures of a judge configuration no planted fault or clean run measures."""
    return {**scored(Held(), requirements, DEFAULT_RESAMPLES, "0"), "trigger_rows_unmatched": 0}
