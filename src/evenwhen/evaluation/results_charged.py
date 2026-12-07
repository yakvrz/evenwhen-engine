"""What the results report says a run was charged, where Evenwhen's service charges it, from what
the run's reports record: what the run has cost in all, the latest any of its reports states;
what the report's own pass added and what that is made of; and what each pass after it added.
Nothing here words a figure.

**What a pass is made of** is what its report prices: on the run's first judging, the fee for
each unit its conversations ran and each rule judged, and the models' cost the service stated;
on a sample, a second pass among them, the fee for its rules judged and its models' cost. What
the service charged beyond that price is stated as such: the report prices each conversation by
the engine's rules, and the service's total is the only figure of the service's own it holds."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from evenwhen.core.pricing import price_usd, rates_of
from evenwhen.evaluation.judged_before import recorded_judgings
from evenwhen.evaluation.second_passes import second_pass_ids

#: The units a conversation's fee is charged for, as its report's charges count them, each with
#: the price it comes to at a fee card.
UNITS = ("simulated_user_replies", "seconds", "rules_judged")

#: What a pass was, as :class:`Pass` names it.
FIRST_JUDGING, JUDGING, SECOND_PASS, SAMPLE = "first judging", "judging", "second pass", "sample"


@dataclass(frozen=True)
class Pass:
    """What one pass over the run added to what it was charged: ``what`` it was, ``usd``; the fee
    for each unit it priced, ``fees``, as (unit, count, dollars), none where it priced none; the
    models' cost it priced, ``model_usd``, None where it states none; and what the service
    charged beyond its price, ``beyond_usd``, None where its price can't be set against what
    it added."""

    what: str
    usd: float
    fees: Sequence[tuple[str, float, float]] = ()
    model_usd: float | None = None
    beyond_usd: float | None = None


@dataclass(frozen=True)
class Charged:
    """What the run was charged: ``in_all_usd``; ``before_usd``, what it had cost before the
    report's pass; ``this``, that pass; ``later``, each pass after it, in order; and
    ``not_priced``, each reason a conversation of the report isn't priced, with how many."""

    in_all_usd: float
    before_usd: float
    this: Pass
    later: Sequence[Pass]
    not_priced: Sequence[tuple[str, int]]


def _last_judged(report: Mapping[str, Any]) -> str | None:
    judgings = report.get("judgings") or ()
    return str(judgings[-1].get("judged_at")) if judgings else None


def _fees(held: Mapping[str, Any]) -> list[tuple[str, float, float]]:
    rates = rates_of(held.get("rates"))
    return [(unit, float(held[unit]), price_usd(rates, **{unit: held[unit]}))
            for unit in UNITS if held.get(unit)]


def _pass(report: Mapping[str, Any], what: str) -> Pass:
    """What the pass whose report is ``report``, a pass of kind ``what``, added and what it
    priced."""
    charged = report["charged"]
    usd = float(charged["this_pass_usd"])
    priced = (report.get("charges") if what == FIRST_JUDGING
              else report.get("sample_charge") if what in (SECOND_PASS, SAMPLE) else None)
    if not priced:
        return Pass(what, usd)
    model = priced.get("model_usd")
    beyond = round(usd - float(priced["price_usd"]), 6)
    return Pass(what, usd, _fees(priced), None if model is None else float(model),
                beyond if model is not None else None)


def _kind(report: Mapping[str, Any], second_passes: set[str]) -> str:
    if report.get("sample") is None:
        return FIRST_JUDGING if not float(report["charged"]["earlier_usd"]) else JUDGING
    return SECOND_PASS if report["sample"] in second_passes else SAMPLE


def charged(run: Path, report: Mapping[str, Any]) -> Charged | None:
    """What the run at ``run`` was charged, as ``report`` and the reports after it state it;
    None where ``report`` states nothing charged."""
    held = report.get("charged")
    if not isinstance(held, Mapping):
        return None
    second_passes = second_pass_ids(run)
    run_id = str((report.get("run") or {}).get("run_id"))
    this_at = _last_judged(report)
    # What the run had cost once this report's pass was charged: its ``in_all_usd`` also holds
    # what a second pass after it charged, once that has run.
    as_of_this = float(held["earlier_usd"]) + float(held["this_pass_usd"])
    later = sorted((one for _, one in recorded_judgings(run, run_id)
                    if isinstance(one.get("charged"), Mapping)
                    and _last_judged(one) != this_at
                    and float(one["charged"]["earlier_usd"]) >= as_of_this - 1e-6),
                   key=lambda one: float(one["charged"]["earlier_usd"]))
    in_all = max([float(held["in_all_usd"]),
                  *(float(one["charged"]["in_all_usd"]) for one in later)])
    reasons: dict[str, int] = {}
    if report.get("sample") is None:
        for episode in report.get("conversations") or ():
            charge = episode.get("charge") or {}
            if charge.get("charged") is False:
                reasons[str(charge["why"])] = reasons.get(str(charge["why"]), 0) + 1
    return Charged(round(in_all, 6), float(held["earlier_usd"]),
                   _pass(report, _kind(report, second_passes)),
                   [_pass(one, _kind(one, second_passes)) for one in later],
                   sorted(reasons.items()))
