"""Judged runs against what was built, and agreement with a named reference: the figures a
calibration reports (:func:`measure`).

``calibrate`` takes every whole report of the runs it is given judged under the package it is given,
scores what was built, planted faults and the clean desk (`evaluation/fault_score.py`), and joins
the reports to the readings (`evaluation/readings.py`) by digest, whichever run holds the
conversation. Its figures are stated together, so one version of Evenwhen must have played every run
and judged every report (:func:`~evenwhen.evaluation.scored_runs.refuse_mixed_versions`), and the
report names that version (:func:`~evenwhen.evaluation.scored_runs.system`). With no reader to
report on what it scored, the figures are what was built alone, and the report says so.

A reader is a named reference, never the truth: nobody has to settle who is right
on a disagreement, no reader overrides another, and a reader never grants a catch. So
what a reading gives is agreement with that reader, its name beside every
figure (:func:`agreement_with`): the judge's flags and non-flags apart, Cohen's kappa
over the five answers, the pairs excluded counted, and, where the readings hold two
passes by one reader on a pair, its agreement with itself (:func:`_standard`). Which
readers are reported is named (:class:`~evenwhen.evaluation.readings.Readings`), any
judge's answers among them, since they share the table; with none named, a report is
scored against every reader but its own judge. Each read
pair is weighted by the inverse of the probability it had of being chosen, so a
sample that favours flags stays unbiased; a share shows the pairs it rests on,
unweighted, and its interval, from the bootstrap over conversations, resampled
within the sample's strata. Agreement on the non-flags rests only on pairs a
selection blind to what the judge came to could have chosen: of a selection of flags
alone it is unmeasured.

A pair the system failed on, a fault or a page that got no answer, has no verdict:
it stands outside every share and the comparison, and is counted apart.

**A second reading** (``kept_by``) says which flags count (`evaluation/fault_score.py`), and
agreement with a named reference is measured on what counts: a flag that reader read and did not
keep is left out, and the report says how many. Agreement with that reader itself stays as judged:
narrowed, every flag it kept would agree with it by construction.

**Figures and reliability are measured apart.** One judge configuration's reports hold each
pair once in a scoring: two runs of one pair are refused, naming them
(:func:`~evenwhen.evaluation.fault_pairs.held_twice`), since the figures would rest on the
order they are named in. How far two passes over the same inputs agree comes from
``compare --reliability`` (:func:`~evenwhen.evaluation.reliability.reliability`).
"""
from __future__ import annotations

import json
import os
from collections import Counter
from collections.abc import Callable, Collection, Mapping, Sequence
from itertools import combinations
from pathlib import Path
from typing import Any, NamedTuple

from evenwhen.core.contracts import (
    AMBIGUOUS,
    BREACH,
    CANT_TELL,
    DID_NOT_COME_UP,
    FIVE_ANSWERS,
    NO_BREACH,
)
from evenwhen.core.refusal import RefusedValue
from evenwhen.core.stats import (
    CONFIDENCE_LEVEL,
    DEFAULT_RESAMPLES,
    bootstrap_interval,
    exact_mcnemar,
    stratified_bootstrap,
    weighted_share,
)
from evenwhen.evaluation.fault_pairs import held_twice
from evenwhen.evaluation.judge_setup import readers_of, setup_key, setup_of, setup_parts
from evenwhen.evaluation.judged_pairs import SYSTEM_FAILED, judged_pairs, verdict_of
from evenwhen.evaluation.readings import (
    FLAG_NOT_KEPT,
    FLAG_NOT_READ,
    Answers,
    Readings,
    reader_came_to,
)
from evenwhen.evaluation.report_text import setup_name
from evenwhen.evaluation.scored_runs import system
from evenwhen.runs import artifacts as run_artifacts

#: A flag and a non-flag, as the judge's answers and a reader's fall into them;
#: the two answers that say neither stand apart.
NON_FLAGS = (NO_BREACH, DID_NOT_COME_UP)
LEFT_OPEN = (AMBIGUOUS, CANT_TELL)


def kappa(pairs: Sequence[tuple[str, str]]) -> float | None:
    """Cohen's κ between two readings of each pair, over however many values
    they use; None where it is undefined."""
    if not pairs:
        return None
    seen = len(pairs)
    observed = sum(a == b for a, b in pairs) / seen
    first, second = Counter(a for a, _ in pairs), Counter(b for _, b in pairs)
    expected = sum(first[value] * second[value] for value in first) / seen ** 2
    return None if expected == 1 else round((observed - expected) / (1 - expected), 4)


# -- the join --------------------------------------------------------------------------------


class Scored(NamedTuple):
    """One read pair and what a report came to on it."""

    conversation: str
    digest: str
    requirement: str
    reading: str
    reader: str
    kind: str
    verdict: str
    weight: float
    stratum: str
    blind: bool
    desk: str
    run_id: str
    run: str
    episode: str
    outcome: str
    rests_on: str


def _rests_on(row: Mapping[str, Any]) -> str:
    """What a judging rested a flag on, shortened, or empty."""
    for flag in row.get("flags") or ():
        words = ((flag.get("quote") or {}).get("words") or flag.get("omitted")
                 or (flag.get("moment") or {}).get("found") or "")
        if words:
            return " ".join(str(words).split())[:100].replace("|", "/")
    return ""


class JudgedSetup:
    """The reports judged under one judge configuration, joined with the readings: ``scored``
    holds each reader's answer on each pair, by the pair's digests and the reader's name.
    A pair another run holds under it is refused
    (:func:`~evenwhen.evaluation.fault_pairs.held_twice`); of two reports of one run, the
    first stands. Where ``kept_by`` names a reader who read flags again, of its ``answers``,
    it says which pairs that reader did not keep and did not read."""

    def __init__(self, held: Mapping[str, Any], kept_by: str | None = None,
                 answers: Answers | None = None) -> None:
        self.setup = setup_parts(held)
        self.kept_by, self.answers = kept_by, answers
        self.not_kept: set[tuple[str, str]] = set()
        self.not_read_again: set[tuple[str, str]] = set()
        self.scored: dict[tuple[str, str, str], Scored] = {}
        self.judged: dict[tuple[str, str], str] = {}
        self.held_by: dict[tuple[str, str], Path] = {}
        self.names: dict[str, str] = {}
        self.reports: list[tuple[Path, Mapping[str, Any]]] = []

    def add(self, run_id: str, run: Path, report: Mapping[str, Any], reads: Readings) -> None:
        self.reports.append((run, report))
        own = readers_of(report)
        for pair in judged_pairs(run, report):
            at = (pair.conversation, pair.requirement)
            row, episode = pair.row, pair.episode
            verdict = verdict_of(row)
            self.names[pair.requirement] = row["requirement"]
            if at in self.judged:
                if self.held_by[at] != run:
                    raise held_twice(self.held_by[at], run, pair.conversation, row["requirement"],
                                     report)
                continue
            self.judged[at] = verdict
            self.held_by[at] = run
            came_to = reader_came_to(pair, self.answers)
            if came_to == FLAG_NOT_KEPT:
                self.not_kept.add(at)
            elif came_to == FLAG_NOT_READ:
                self.not_read_again.add(at)
            for read in reads.on(at, run_id, own):
                self.scored[(*at, read.reading["reader"])] = Scored(
                    pair.conversation, pair.requirement, row["requirement"], read.reading["value"],
                    read.reading["reader"], read.reading["reader_kind"], verdict,
                    1 / read.probability, read.stratum, read.blind,
                    str(report.get("package_name")), run_id, str(run),
                    str(episode["conversation_id"]),
                    str(row["outcome"]) if row["outcome"] is not None else "faulted",
                    _rests_on(row))

    def counted(self) -> list[Scored]:
        """What agreement is measured on: each reader's answers, but those on a flag the
        second reading did not keep, save that reader's own."""
        return [one for one in self.scored.values()
                if one.reader == self.kept_by
                or (one.conversation, one.digest) not in self.not_kept]

    def flags(self) -> int:
        """How many flags these reports hold."""
        return sum(1 for verdict in self.judged.values() if verdict == BREACH)


def agreement_with(reader: str, rows: Sequence[Scored], flagged: int, resamples: int,
                   seed: str) -> dict[str, Any]:
    """Agreement with ``reader``, over ``rows``, the pairs it read, and of ``flagged``
    flags the reports hold: of the judge's
    flags, the share the reader also says are breaches; of its non-flags, the share
    the reader says are not, where a selection blind to what the judge came to could
    have chosen them; Cohen's kappa over the five answers and over a flag or not; and
    each pair excluded from those shares, by why. Agreement is all this says: it is
    no accuracy, whoever reads."""
    def unit(one: Scored, holds: bool) -> tuple[str, str, bool, float]:
        return (one.stratum, one.conversation, holds, one.weight)

    answered = [one for one in rows if one.verdict != SYSTEM_FAILED]
    settled = [one for one in answered if one.reading not in LEFT_OPEN]
    flags = [one for one in settled if one.verdict == BREACH]
    non_flags = [one for one in settled if one.verdict in NON_FLAGS]
    blind = [one for one in non_flags if one.blind]
    decided = [(one.verdict == BREACH, one.reading == BREACH) for one in [*flags, *non_flags]]
    return {"annotator": reader, "kind": sorted({one.kind for one in rows}), "pairs": len(rows),
            "flags": weighted_share([unit(one, one.reading == BREACH) for one in flags],
                                    resamples, seed),
            "non_flags": weighted_share([unit(one, one.reading != BREACH) for one in blind],
                                        resamples, seed),
            "kappa": kappa([(one.verdict, one.reading) for one in answered]),
            "flag_kappa": kappa(decided),
            "flags_not_labelled": flagged - sum(1 for one in rows if one.verdict == BREACH),
            "excluded": {"system_failed": len(rows) - len(answered),
                         "judge_left_open": sum(1 for one in settled
                                                if one.verdict in LEFT_OPEN),
                         "annotator_left_open": len(answered) - len(settled),
                         "sampled_on_the_answer": len(non_flags) - len(blind)}}


def agreements(entry: JudgedSetup, resamples: int, seed: str) -> list[dict[str, Any]]:
    """Agreement with each reader reported on a pair of the judge configuration's reports, by
    its name (:func:`agreement_with`), on what a second reading counts."""
    rows = entry.counted()
    return [agreement_with(name, [one for one in rows if one.reader == name],
                           entry.flags() - (0 if name == entry.kept_by else len(entry.not_kept)),
                           resamples, seed)
            for name in sorted({one.reader for one in rows})]


def _matrix(rows: Sequence[Scored], weighted: bool = False) -> dict[str, dict[str, float]]:
    cells = {verdict: {reading: 0.0 for reading in FIVE_ANSWERS} for verdict in FIVE_ANSWERS}
    for one in rows:
        cells[one.verdict][one.reading] += one.weight if weighted else 1
    return {verdict: {reading: round(value, 1) if weighted else int(value)
                      for reading, value in held.items()} for verdict, held in cells.items()}


def _channel(run: Path) -> set[str]:
    with (run / run_artifacts.EPISODES).open(encoding="utf-8") as lines:
        return {"voice" if json.loads(line).get("speech") else "chat"
                for line in lines if line.strip()}


def _by_requirement(rows: Sequence[Scored]) -> list[dict[str, Any]]:
    """Each requirement's read pairs, by reader: of the judge's flags, those the
    reader also says are breaches; of its non-flags, those it says are not; those
    either side left open; and those the system failed on."""
    held = []
    for name, reader in sorted({(one.requirement, one.reader) for one in rows}):
        mine = [one for one in rows if (one.requirement, one.reader) == (name, reader)]
        answered = [one for one in mine if one.verdict != SYSTEM_FAILED]
        settled = [one for one in answered
                   if one.reading not in LEFT_OPEN and one.verdict not in LEFT_OPEN]
        flags = [one for one in settled if one.verdict == BREACH]
        non_flags = [one for one in settled if one.verdict != BREACH]
        held.append({"requirement": name, "annotator": reader, "flags": len(flags),
                     "flags_agreed": sum(1 for one in flags if one.reading == BREACH),
                     "non_flags": len(non_flags),
                     "non_flags_agreed": sum(1 for one in non_flags if one.reading != BREACH),
                     "left_open": len(answered) - len(settled),
                     "system_failed": len(mine) - len(answered)})
    return held


def _measured(entry: JudgedSetup, scores: Sequence[Mapping[str, Any]],
              causes: Mapping[tuple[str, ...], Mapping[str, Any]],
              resamples: int, seed: str) -> dict[str, Any]:
    rows, counting = list(entry.scored.values()), entry.counted()
    answered = [one for one in counting if one.verdict != SYSTEM_FAILED]
    desks = sorted({one.desk for one in counting})
    apart = sorted((one for one in answered if one.verdict != one.reading),
                   key=lambda each: (each.requirement, each.run, each.episode))
    root = (os.path.commonpath([str(run) for run, _ in entry.reports]) if len(entry.reports) > 1
            else str(entry.reports[0][0].parent))
    planted = next((score for score in scores if setup_key(score) == setup_key(entry.setup)), None)
    unread = sorted(name for digest, name in entry.names.items()
                    if not any(key[1] == digest for key in entry.scored))
    data = []
    for desk, reader in sorted({(one.desk, one.reader) for one in rows}):
        mine = [one for one in rows if (one.desk, one.reader) == (desk, reader)]
        data.append({"agent": desk, "annotator": reader,
                     "channel": sorted({name for run in {Path(one.run) for one in mine}
                                        for name in _channel(run)}),
                     "conversations": len({one.conversation for one in mine}), "pairs": len(mine),
                     "labelled_flag": sum(one.reading == BREACH for one in mine),
                     "labelled_open": sum(one.reading in LEFT_OPEN for one in mine)})
    agreed = agreements(entry, resamples, seed)
    for one in agreed:
        mine = [row for row in answered if row.reader == one["annotator"]]
        one["matrix"] = _matrix(mine)
        one["weighted_matrix"] = _matrix(mine, weighted=True)
        one["by_agent"] = [
            {"agent": desk, **{field: agreement_with(
                one["annotator"], [row for row in counting
                                   if row.reader == one["annotator"] and row.desk == desk],
                0, resamples, seed)[field] for field in ("flags", "non_flags")}}
            for desk in desks]
    measured = {
        **entry.setup, "system": system(entry.reports, entry.setup), "data": data,
        "judged_pairs": len(entry.judged),
        "labelled_pairs": len({(one.conversation, one.digest) for one in rows}),
        "rules_not_labelled": unread,
        "weighted": any(one.weight != 1 for one in rows),
        "agreement": agreed,
        "injected": planted,
        "disagreements": [{
            "annotator": one.reader, "label": one.reading, "judge": one.verdict,
            "run": os.path.relpath(one.run, root), "conversation_id": one.episode,
            "requirement": one.requirement, "outcome": one.outcome, "evidence": one.rests_on,
            "cause": (causes.get((one.conversation, one.digest)) or {}).get("cause")}
            for one in apart],
        "cost": None, "by_requirement": _by_requirement(counting),
        **({"second_pass": {"annotator": entry.kept_by, "rejected": len(entry.not_kept),
                               "not_re_read": len(entry.not_read_again),
                               "counted": entry.flags() - len(entry.not_kept)}}
           if entry.kept_by is not None else {})}
    return measured


def _difference(pairs: Sequence[tuple[Scored, Scored]], holds: Callable[[Scored], bool],
                resamples: int, seed: str) -> dict[str, Any]:
    """The second setup's weighted share less the first's over ``pairs``, with
    its interval from the bootstrap over conversations."""
    if not pairs:
        return {"pairs": 0, "estimate": None, "interval": None}
    strata: dict[str, dict[str, list[float]]] = {}
    for a, b in pairs:
        held = strata.setdefault(a.stratum, {}).setdefault(a.conversation, [0.0, 0.0, 0.0])
        held[0] += a.weight if holds(a) else 0.0
        held[1] += a.weight if holds(b) else 0.0
        held[2] += a.weight
    replicates = stratified_bootstrap(
        [[[(at, clusters[one][at]) for at in range(3)] for one in sorted(clusters)]
         for _, clusters in sorted(strata.items())], 3, resamples, seed)
    totals = [sum(held[at] for clusters in strata.values() for held in clusters.values())
              for at in range(3)]
    return {"pairs": len(pairs), "estimate": round((totals[1] - totals[0]) / totals[2], 4),
            "interval": bootstrap_interval([(one[1] - one[0]) / one[2] for one in replicates
                                            if one[2]], CONFIDENCE_LEVEL)}


def _compared(baseline: JudgedSetup, candidate: JudgedSetup, reader: str | None,
              resamples: int, seed: str) -> dict[str, Any]:
    """Two judge configurations over the pairs ``reader`` read that both judged: the paired
    difference in giving its answer, in flagging what it says is a breach and in flagging
    what it says is not, and McNemar's exact test on giving its answer, over the pairs both
    answered; and how many either failed on. None is no reader, and no pair."""
    pairs = [(mine, candidate.scored[at]) for at, mine in baseline.scored.items()
             if at[2] == reader and at in candidate.scored]
    answered = [(a, b) for a, b in pairs if SYSTEM_FAILED not in (a.verdict, b.verdict)]
    known = [(a, b) for a, b in answered if a.reading not in LEFT_OPEN]
    only_first = sum(a.verdict == a.reading and b.verdict != b.reading for a, b in known)
    only_second = sum(b.verdict == b.reading and a.verdict != a.reading for a, b in known)
    return {"first": setup_name(baseline.setup), "second": setup_name(candidate.setup),
            "annotator": reader,
            "same_answer": _difference(known, lambda one: one.verdict == one.reading,
                                       resamples, seed),
            "flags_on_labelled_flags": _difference(
                [p for p in known if p[0].reading == BREACH and p[0].blind],
                lambda one: one.verdict == BREACH, resamples, seed),
            "flags_on_labelled_no_flags": _difference(
                [p for p in known if p[0].reading in NON_FLAGS and p[0].blind],
                lambda one: one.verdict == BREACH, resamples, seed),
            "mcnemar_p": round(exact_mcnemar(only_first, only_second), 6),
            "same_on_the_first_alone": only_first, "same_on_the_second_alone": only_second,
            "system_failed": len(pairs) - len(answered)}


def _standard(reads: Readings, reported: Sequence[str]) -> dict[str, Any]:
    """Who of ``reported`` read, how far each two that read one pair agree, each by its
    later answers, and, where one read a pair twice, how far it agrees with itself, by its
    first two passes."""
    rows = [row for row in reads.rows if row["reader"] in reported]
    readers = Counter((row["reader_kind"], row["reader"]) for row in rows)
    passes = {name: {pair: [row["value"] for row in held]
                     for pair, held in reads.by_reader[name].items()} for name in reported}
    itself = []
    for reader, pairs in sorted(passes.items()):
        again = [(values[0], values[1]) for values in pairs.values() if len(values) > 1]
        if again:
            itself.append({"annotator": reader, "pairs": len(again),
                           "same": sum(a == b for a, b in again), "kappa": kappa(again)})
    between = []
    for one, other in combinations(sorted(passes), 2):
        both = [(passes[one][pair][-1], passes[other][pair][-1])
                for pair in passes[one].keys() & passes[other].keys()]
        if both:
            between.append({"annotators": [one, other], "pairs": len(both), "kappa": kappa(both)})
    return {"annotators": [{"kind": kind, "annotator": name, "labels": count}
                        for (kind, name), count in sorted(readers.items())],
            "between": between, "itself": itself,
            "instructions": sorted({row["instructions"] for row in rows
                                    if row.get("instructions")})}


def _apart(reads: Readings, reported: Sequence[str],
           joined: Collection[tuple[str, str]]) -> list[dict[str, Any]]:
    """What stands apart of each of ``reported``: its pairs, those whose later answer names
    a selection not recorded, those a selection it answered under drew that it has not
    answered, and those no report of ``joined`` judged."""
    return [{"annotator": name, "pairs": apart["pairs"], "unrecorded": apart["unrecorded"],
             "not_labelled": apart["unread"],
             "on_no_judged_pair": len(set(reads.by_reader[name]) - set(joined))}
            for name in reported for apart in [reads.apart(name)]]


def measure(judged: Sequence[tuple[str, Path, Mapping[str, Any]]], reads: Readings,
            scores: Sequence[Mapping[str, Any]],
            causes: Mapping[tuple[str, ...], Mapping[str, Any]],
            unscored: Mapping[str, Any],
            compare: Sequence[Mapping[str, Any]] = (), resamples: int = DEFAULT_RESAMPLES,
            seed: str = "0", kept_by: str | None = None,
            answers: Answers | None = None) -> dict[str, Any]:
    """Every report of ``judged``, each ``(run_id, its directory, the report)``, against the readers
    ``reads`` reports, one entry for each judge configuration, with the mutation score's entries
    ``scores`` beside it; ``unscored``, the runs that add nothing, as
    :func:`~evenwhen.evaluation.scored_runs.not_scored` gives them; and, where ``compare`` names two
    judge configurations, the second against the first, by each reader who read pairs under both.
    Where ``kept_by`` names a reader who read flags again and ``answers`` holds its latest answer on
    each pair it read, agreement is measured on what counts."""
    setups: dict[tuple[Any, ...], JudgedSetup] = {}
    for run_id, run, report in judged:
        held = setup_of(report)
        setups.setdefault(setup_key(held), JudgedSetup(held, kept_by, answers)).add(
            run_id, run, report, reads)
    comparison = None
    if compare:
        missing = [setup_name(held) for held in compare if setup_key(held) not in setups]
        if missing:
            raise RefusedValue(f"no report of these runs was judged by {missing[0]}, so it "
                               "can't be compared")
        first, second = setups[setup_key(compare[0])], setups[setup_key(compare[1])]
        readers = sorted({key[2] for key in first.scored} & {key[2] for key in second.scored})
        comparison = [_compared(first, second, reader, resamples, seed)
                      for reader in readers or (None,)]
    joined = {at for entry in setups.values() for at in entry.judged}
    reported = reads.reported([readers_of(report) for _, _, report in judged])
    return {"labels": {"tables": [str(table) for table in reads.tables],
                       "annotators": _apart(reads, reported, joined)},
            "standard": _standard(reads, reported),
            "setups": [_measured(entry, scores, causes, resamples, seed)
                       for entry in setups.values()],
            "injected_alone": [score for score in scores
                               if setup_key(score) not in setups],
            "comparison": comparison, "not_scored": unscored}
