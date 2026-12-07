"""An estimate as a command that plays or judges prints it."""
from __future__ import annotations

import json
import sys
from collections.abc import Mapping
from typing import Any

from evenwhen.core.report_format import balance_said, counted, price_said
from evenwhen.estimates import render
from evenwhen.estimates.ceiling import BRIEF_CHECK, CALL, HEARD, REPLY, RULE, SECOND_PASS
from evenwhen.runs.withheld import estimate_as_charged


def print_the_estimate(estimate: Mapping[str, Any],
                       grant: tuple[Mapping[str, Any], str] | None) -> None:
    """Print the estimate: what it costs in model calls on stderr, then, under ``--budget``,
    the line that says where the grant stands for it
    (:func:`~evenwhen.jobs.grant_gate.standing_of`); and the estimate as JSON on stdout, with the
    grant's standing under ``budget`` where one was given. The price the estimate records for
    the run's lineage is left out of both."""
    shown = {key: value for key, value in estimate["estimate"].items() if key != "price"}
    print(render.render_estimate(shown), file=sys.stderr)
    if grant is not None:
        print(grant[1], file=sys.stderr)
    budget = ({"budget": {("path" if key == "grant" else key): value
                          for key, value in grant[0].items()}} if grant is not None else {})
    print(json.dumps({**render.estimate_as_printed({"estimate": shown}), **budget},
                     sort_keys=True))


def print_the_price(estimate: Mapping[str, Any]) -> None:
    """Print the estimate of a run or a judging pass charged by use: its price at the caller's
    rate card on stderr, the fee likely and at most and the models' cost likely, with what each
    counts; and on stdout, as JSON, what the run records of it
    (:func:`~evenwhen.runs.withheld.estimate_as_charged`)."""
    held = estimate_as_charged(estimate["estimate"])
    print("\n".join(price_lines(held["price"])), file=sys.stderr)
    print(json.dumps(render.estimate_as_printed({"estimate": held}), sort_keys=True))


def price_lines(price: Mapping[str, Any]) -> list[str]:
    """The lines that say ``price``, the price of a run or of a judging pass: Evenwhen's fee at
    the fee card, likely and at most, and the models' cost beside it, likely and reserved; the
    least ceiling the work finishes under where its fee is what is likely and its models cost no
    more than the estimate reserves for them, where Evenwhen states it
    (:func:`~evenwhen.estimates.ceiling.with_the_ceiling`); and where the account's balance, which
    Evenwhen states with the price, would not cover the fee at its most with the models' likely
    cost."""
    lines = [f"price: likely {price_said(price['usd_likely'])}. The agent's own model calls "
             "aren't included"]
    fee, models = price["fee"], price.get("models")
    lines.append(f"  Evenwhen's fee: likely {price_said(fee['usd_likely'])}, at most "
                 f"{price_said(fee['usd_upper_bound'])}, at your rate card")
    if models is not None:
        lines.append(f"  models: likely {price_said(models['usd_likely'])}, as each provider "
                     "charges for the models the run uses, and the least ceiling covers them up to "
                     f"{price_said(models['usd_covered'])}. The estimate gives no most for the "
                     "models' cost: the run's ceiling limits it")
    likely, most = price.get("likely"), price.get("upper_bound")
    if likely is not None:
        lines.append(f"  likely: {_units(likely)}")
    if most is not None:
        lines.append(f"  at most: {_units(most)} a conversation, over "
                     f"{counted(int(price['conversations']), 'conversation')}. It assumes "
                     f"{price['assumes']}")
    if price.get("held_usd"):
        lines.append(f"  The fee includes {price_said(price['held_usd'])} for what the run holds "
                     "that no report has charged yet")
    if "least_ceiling_usd" in price:
        lines.append(f"  {_ceiling(price)}")
    balance = price.get("balance_usd")
    needed = round(float(fee["usd_upper_bound"])
                   + float((models or {}).get("usd_likely", 0.0)), 6)
    if balance is not None and float(balance) < needed:
        lines.append(f"  Your balance of {balance_said(float(balance))} doesn't cover the fee at "
                     f"its most and the models' likely cost, {price_said(needed)} in all: a run "
                     "that reaches the end of the balance stops, and resumes once credit is "
                     "added")
    lines.append("  In the JSON, the likely price is estimate.price.usd_likely, the fee at most "
                 "estimate.price.fee.usd_upper_bound, the models' likely cost "
                 "estimate.price.models.usd_likely, what the least ceiling covers of them "
                 "estimate.price.models.usd_covered"
                 + (" and the ceiling that lets the work finish "
                    "estimate.price.least_ceiling_usd" if "least_ceiling_usd" in price else "")
                 + ".")
    return lines


#: Each unit Evenwhen holds for while it serves it: when it holds, the unit as a sentence names
#: it, and what lowers the hold.
_HELD = {REPLY: ("while the simulated user writes a reply", "reply",
                 "A cheaper --simulated-user-model"),
         CALL: ("while a call is under way", "call", "A lower --max-call-seconds"),
         RULE: ("while the judge reads a rule", "rule", "A cheaper --judge-model"),
         HEARD: ("while the audio judge hears a rule", "rule", "A cheaper --audio-judge-model"),
         BRIEF_CHECK: ("while a conversation's brief check runs", "brief check",
                       "A cheaper --brief-check-model"),
         SECOND_PASS: ("while the second pass reads a prompt again", "prompt",
                       "A cheaper --second-pass-model")}


def _ceiling(price: Mapping[str, Any]) -> str:
    """The line that says the least ceiling of ``price``, what it is made of, what lowers it,
    and what a lower ceiling does."""
    charged = float(price.get("charged_usd") or 0.0)
    before = f"the {price_said(charged)} the run was charged before, " if charged else ""
    work, finishes = (("run", "--resume or evenwhen judge finishes") if "likely" in price
                      else ("judging", "evenwhen judge finishes"))
    unit = price["largest_hold"]
    when, noun, lowers = _HELD[unit]
    seconds = (price.get("upper_bound") or {}).get("seconds_a_conversation")
    tokens = price.get("longest_prompt_tokens")
    if unit == CALL:
        enough = f", enough for one call at its longest, {seconds:g} seconds" if seconds else ""
    else:
        enough = (f", enough for the costliest answer to its longest prompt, about "
                  f"{int(tokens):,} tokens" if tokens else "")
    return (f"ceiling: {price_said(float(price['least_ceiling_usd']))} lets the {work} finish "
            "if its fee is what is likely and its models cost no more than it covers for them: "
            f"{before}the likely fee, {price_said(float(price['fee']['usd_likely']))}, the "
            f"models up to {price_said(float(price['models']['usd_covered']))}, and "
            f"{price_said(float(price['largest_hold_usd']))}, which Evenwhen holds {when}{enough}. "
            f"{lowers} lowers that. A lower ceiling is allowed: the {work} then stops before a "
            f"{noun} it has no room for, and {finishes} it under a higher ceiling")


def _units(held: Mapping[str, Any]) -> str:
    """What a price counts, as a sentence lists it."""
    replies = held.get("simulated_user_replies",
                       held.get("simulated_user_replies_a_conversation"))
    seconds = held.get("seconds", held.get("seconds_a_conversation"))
    rules = held.get("rules_judged", held.get("rules_judged_a_conversation"))
    said = [counted(int(replies), "simulated user reply", "simulated user replies")
            if replies is not None else f"{seconds:g} seconds of calls",
            counted(int(rules), "rule judged", "rules judged")]
    return " and ".join(said)
