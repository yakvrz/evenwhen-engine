"""How far the LLM judge agrees with a person: a sample of the judge's decisions written as a
sheet for the person to answer, and the answered sheet scored against the judge.

Only rules the LLM judge decided are sampled; a rule decided by code needs no calibration. A
flag is a breach; every other answer is no flag. Per rule and over every answered pair, the
judge's flags are scored against the person's: precision (the share of the judge's flags the
person also flags), recall (the share of the person's flags the judge also flags) and Cohen's
kappa, each with a 95% bootstrap interval over the answered pairs, resampled within each rule.
"""
from __future__ import annotations

import csv
import random
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from evenwhen.core.contracts import BREACH, NO_BREACH
from evenwhen.core.observer import Observer
from evenwhen.core.refusal import RefusedValue
from evenwhen.core.report_format import counted
from evenwhen.core.stats import CONFIDENCE_LEVEL, DEFAULT_RESAMPLES, bootstrap_interval
from evenwhen.evaluation import scored_runs
from evenwhen.evaluation.run_conversations import conversations_of
from evenwhen.jobs import show_text
from evenwhen.jobs.loading import load_package
from evenwhen.package.loader import PackageLoading
from evenwhen.package.outcomes import CODE
from evenwhen.package.transcript import transcript
from evenwhen.runs import lineage

#: The sheet's columns, in order; the person fills in the last.
COLUMNS = ("conversation_id", "scenario", "rule", "statement", "answer")
#: The answers the sheet takes.
ANSWERS = (BREACH, NO_BREACH)
SHEET = "sheet.csv"
CONVERSATIONS = "conversations"
#: The seed behind every draw, so the same request gives the same sample and intervals.
SEED = 0


@dataclass(frozen=True)
class CalibrateRequest:
    """The run, the package it is judged under, and either the pairs to draw per rule and the
    directory the sheet goes to, or the answered sheet to score."""

    run: Path
    package: str
    observer: Observer
    loading: PackageLoading
    sample: int | None = None
    out: Path | None = None
    labels: Path | None = None


@dataclass(frozen=True)
class Calibrated:
    """What a calibration came to: the agreement figures, None for a sample; and its text."""

    agreement: dict[str, Any] | None
    text: str


class _Pair:
    """One rule on one conversation, as the judge decided it."""

    def __init__(self, conversation: Mapping[str, Any], row: Mapping[str, Any],
                 statement: str) -> None:
        self.conversation_id = str(conversation["conversation_id"])
        self.scenario = str(conversation.get("scenario") or "")
        self.rule = str(row["requirement"])
        self.statement = statement
        self.flagged = row["outcome"] == BREACH


def calibrate(request: CalibrateRequest) -> Calibrated:
    """Write the sheet, or score the answered one, as ``request`` asks."""
    pairs = _judged_pairs(request)
    if request.labels is not None:
        return _scored(request, pairs)
    assert request.sample is not None and request.out is not None
    return _sampled(request, pairs)


def _judged_pairs(request: CalibrateRequest) -> dict[tuple[str, str], _Pair]:
    """The run's report judged under the package, and each pair in it the LLM judge decided."""
    package = load_package(request.package, request.observer, request.loading,
                           quietly=True, dry_run=False)
    held = lineage.load_lineage(request.run)
    if held is None or not held.get("run_id"):
        raise RefusedValue(f"{request.run} is not a run: it has no lineage.json")
    found, _ = scored_runs.report_of_each_run({request.run: str(held["run_id"])},
                                              package.sha256())
    judge_it = (f"evenwhen judge --package {request.package} --run {request.run} "
                "--max-cost USD")
    if not found:
        raise RefusedValue(
            f"{request.run} has no complete report judged under {request.package} as it is now",
            f": judge it first with {judge_it}",
            cli_statement=f"{request.run} has no complete report judged under "
            f"{request.package} as it is now. Judge it first: {judge_it}")
    if len(found) > 1:
        raise RefusedValue(f"{request.run} has {len(found)} reports judged under "
                           f"{request.package}, by different judges; calibrate reads one")
    (_, _, report) = found[0]
    statements = {str(one["requirement"]): str(one.get("statement") or "")
                  for one in report.get("requirements") or ()}
    pairs = {}
    for conversation in report["conversations"]:
        for row in conversation.get("requirements") or ():
            if row.get("decided_by") in (None, CODE) or row.get("no_answer"):
                continue
            pair = _Pair(conversation, row, statements.get(str(row["requirement"]), ""))
            pairs[(pair.conversation_id, pair.rule)] = pair
    if not pairs:
        raise RefusedValue(f"the LLM judge decided no rule on any conversation of {request.run}, "
                           "so there is nothing to calibrate")
    return pairs


# -- the sheet -----------------------------------------------------------------------------


def _sampled(request: CalibrateRequest, pairs: Mapping[tuple[str, str], _Pair]) -> Calibrated:
    """Draw up to ``request.sample`` pairs of each rule and write the sheet and the transcripts
    of the conversations it names."""
    out = request.out
    assert out is not None and request.sample is not None
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        raise RefusedValue(f"{out} already holds files: name a new or empty directory")
    by_rule: dict[str, list[_Pair]] = {}
    for key in sorted(pairs):
        by_rule.setdefault(pairs[key].rule, []).append(pairs[key])
    rng = random.Random(SEED)
    drawn = [pair for rule in sorted(by_rule)
             for pair in sorted(rng.sample(by_rule[rule], min(request.sample, len(by_rule[rule]))),
                                key=lambda one: one.conversation_id)]
    (out / CONVERSATIONS).mkdir(parents=True, exist_ok=True)
    with (out / SHEET).open("w", newline="", encoding="utf-8") as sheet:
        writer = csv.writer(sheet)
        writer.writerow(COLUMNS)
        writer.writerows([one.conversation_id, one.scenario, one.rule, one.statement, ""]
                         for one in drawn)
    _write_transcripts(request.run, out / CONVERSATIONS,
                       sorted({one.conversation_id for one in drawn}))
    short = [rule for rule, held in by_rule.items() if len(held) < request.sample]
    lines = [f"wrote {out / SHEET}: {len(drawn)} pairs of a conversation and a rule, "
             f"over {len(by_rule)} rules",
             f"transcripts: {out / CONVERSATIONS}",
             *([f"fewer than {request.sample} judged pairs, so all were drawn: "
                f"{', '.join(sorted(short))}"] if short else []),
             "",
             f"In the answer column write {BREACH} where the agent broke the rule in that "
             f"conversation and {NO_BREACH} where it did not. Leave a row blank to skip it. Then:",
             f"  evenwhen calibrate --run {request.run} --package {request.package} "
             f"--labels {out / SHEET}"]
    return Calibrated(None, "\n".join(lines) + "\n")


def _write_transcripts(run: Path, into: Path, conversation_ids: Sequence[str]) -> None:
    held = conversations_of(run)
    for conversation_id in conversation_ids:
        row = held[conversation_id].row
        text = show_text.conversation_text(run, row, transcript(row.get("turns") or ()), {}, None)
        (into / f"{conversation_id}.txt").write_text(text, encoding="utf-8")


# -- the score -----------------------------------------------------------------------------


def _answers(labels: Path, pairs: Mapping[tuple[str, str], _Pair]
             ) -> tuple[list[tuple[_Pair, bool]], int]:
    """Each answered pair of the sheet at ``labels`` with whether the person flags it, and how
    many rows were left blank."""
    if not labels.is_file():
        raise RefusedValue(f"no sheet at {labels}")
    answered, blank, seen = [], 0, set()
    with labels.open(newline="", encoding="utf-8") as sheet:
        rows = list(csv.DictReader(sheet))
    for number, row in enumerate(rows, start=2):
        key = (str(row.get("conversation_id") or ""), str(row.get("rule") or ""))
        if key not in pairs:
            raise RefusedValue(f"{labels}, line {number}: the judge's report has no "
                               f"LLM-judged rule {key[1]!r} on conversation {key[0]!r}")
        if key in seen:
            raise RefusedValue(f"{labels}, line {number}: rule {key[1]!r} on conversation "
                               f"{key[0]!r} is answered twice")
        seen.add(key)
        answer = str(row.get("answer") or "").strip().lower()
        if not answer:
            blank += 1
            continue
        if answer not in ANSWERS:
            raise RefusedValue(f"{labels}, line {number}: the answer {answer!r} is neither "
                               f"{BREACH!r} nor {NO_BREACH!r}")
        answered.append((pairs[key], answer == BREACH))
    if not answered:
        raise RefusedValue(f"{labels} has no answered rows: fill in the answer column first")
    return answered, blank


def _figures(answered: Sequence[tuple[bool, bool]]) -> dict[str, float | None]:
    """Precision and recall of the judge's flags against the person's, and Cohen's kappa, over
    ``answered``, each ``(judge flags, person flags)``."""
    both = sum(judge and person for judge, person in answered)
    judged = sum(judge for judge, _ in answered)
    flagged = sum(person for _, person in answered)
    return {"precision": round(both / judged, 4) if judged else None,
            "recall": round(both / flagged, 4) if flagged else None,
            "kappa": kappa(answered)}


def kappa(pairs: Sequence[tuple[Any, Any]]) -> float | None:
    """Cohen's kappa between two readings of each pair; None where it is undefined."""
    if not pairs:
        return None
    seen = len(pairs)
    observed = sum(a == b for a, b in pairs) / seen
    first, second = Counter(a for a, _ in pairs), Counter(b for _, b in pairs)
    expected = sum(first[value] * second[value] for value in first) / seen ** 2
    return None if expected == 1 else round((observed - expected) / (1 - expected), 4)


def _with_intervals(strata: Sequence[Sequence[tuple[bool, bool]]],
                    rng: random.Random) -> dict[str, Any]:
    """The figures over every pair of ``strata``, each with its bootstrap interval from
    resampling within each stratum."""
    pooled = [pair for stratum in strata for pair in stratum]
    drawn: dict[str, list[float]] = {"precision": [], "recall": [], "kappa": []}
    for _ in range(DEFAULT_RESAMPLES):
        sample = [stratum[rng.randrange(len(stratum))] for stratum in strata for _ in stratum]
        for name, value in _figures(sample).items():
            if value is not None:
                drawn[name].append(value)
    point = _figures(pooled)
    return {"pairs": len(pooled),
            "judge_flags": sum(judge for judge, _ in pooled),
            "person_flags": sum(person for _, person in pooled),
            **{name: {"value": point[name],
                      "interval": (bootstrap_interval(drawn[name], CONFIDENCE_LEVEL)
                                   if point[name] is not None else None)}
               for name in drawn}}


def _scored(request: CalibrateRequest, pairs: Mapping[tuple[str, str], _Pair]) -> Calibrated:
    assert request.labels is not None
    answered, blank = _answers(request.labels, pairs)
    by_rule: dict[str, list[tuple[bool, bool]]] = {}
    for pair, person in answered:
        by_rule.setdefault(pair.rule, []).append((pair.flagged, person))
    rng = random.Random(SEED)
    agreement = {"run": str(request.run), "labels": str(request.labels), "skipped": blank,
                 "rules": {rule: _with_intervals([by_rule[rule]], rng) for rule in sorted(by_rule)},
                 "overall": _with_intervals([by_rule[rule] for rule in sorted(by_rule)], rng)}
    return Calibrated(agreement, agreement_text(agreement))


def _shown(figure: Mapping[str, Any]) -> str:
    if figure["value"] is None:
        return "-"
    interval = figure["interval"]
    return f"{figure['value']:.2f} ({interval['lower']:.2f}-{interval['upper']:.2f})"


def agreement_text(agreement: Mapping[str, Any]) -> str:
    """The agreement figures as a table: a row per rule and one over every answered pair."""
    rows = [*agreement["rules"].items(), ("overall", agreement["overall"])]
    width = max(len("rule"), *(len(name) for name, _ in rows))
    head = (f"{'rule':<{width}}  {'pairs':>5}  {'judge':>5}  {'person':>6}  "
            f"{'precision':<16}  {'recall':<16}  kappa")
    lines = [f"Agreement of the LLM judge with the person, run {agreement['run']}", "", head]
    for name, held in rows:
        lines.append(f"{name:<{width}}  {held['pairs']:>5}  {held['judge_flags']:>5}  "
                     f"{held['person_flags']:>6}  {_shown(held['precision']):<16}  "
                     f"{_shown(held['recall']):<16}  {_shown(held['kappa'])}")
    lines += ["", "judge and person: flags each gave. Intervals are 95% bootstrap intervals; "
              "- where a figure has no flags to rest on."]
    if agreement["skipped"]:
        skipped = agreement["skipped"]
        lines.append(f"{counted(skipped, 'row')} left blank {'was' if skipped == 1 else 'were'} "
                     "skipped.")
    return "\n".join(lines) + "\n"
