"""The customer's price of a run: Evenwhen's fee for each unit, what a conversation and a run come
to at it, and why a conversation or a rule judged again is or isn't priced. A report records these
figures beside its results; no command prints them.

A conversation is **priced** for what ran (:func:`charge`), at a fee card (:class:`Rates`,
:data:`DEFAULT_RATES` where a run names none): each message from
the simulated user (:func:`~evenwhen.core.endings.simulated_user_replies`), or on a call each second
(:func:`~evenwhen.core.endings.call_seconds`), and each rule the LLM judge read on it
(:func:`prompts_read`). A code check is free. Beside the fee, each unit is charged what the model
calls that served it cost, as the provider charged them; Evenwhen's service, which makes those
calls, states that cost, and a report records it where the service gives it
(``model_usd``).

A conversation in writing isn't priced if the agent never replied, or until it's judged. A call that
ended is priced at its seconds, as Evenwhen's service charges them when it has conducted the call,
the agent never speaking or failing on it included, and with each rule judged on it so far, its
judging finished or not; a call that was never conducted, or was played and could not be heard,
keeps no row with a recording and has no seconds. It's not priced if the simulated user repeated
itself. It's not priced, however it ended, if the brief check found the simulated
user left its brief and so never reached the situation the scenario tests (``reached`` false).
Everything else is priced: a stop at the turn limit, a call's time limit whether or not a brief
check ran, the agent repeating itself, a turn of the agent's failing after it replied, and a
snapshot of the operator's systems failing after it replied. A conversation carried from a recorded
run was played and priced there, so its replies or seconds aren't priced again, only the rules
judged.

A price covers the conversation's play and its first judging. A second pass carries no fee, so
its report states only its models' cost, where a service charges the run. A report of a sample
states what the prompts it sent come to (:func:`sample_charge`), and a prompt it answered from an
earlier pass is free. A rule judged is one rule read by the LLM judge on one conversation, however
many times its prompt was sent. A call of the audio judge counts as one. If no call is recorded,
an answers file answered the prompt and no LLM call was made. If the prompt got no real answer,
the failure is Evenwhen's. Neither counts.

**Judging a conversation again** is priced by the rule (:func:`judged_again`). A rule is re-judged
on a conversation if one of its prompts is sent again, or is answered by a saved reply from a
judging since the rule's last recorded judging that stopped part way. Each is priced or not by its
last judging on that conversation, the latest any report of the run records: its result, when it
was judged, and the prompt version, judge configuration and package it was judged under. It's
priced where the package changed since, or where the judge model named for this judging isn't the
one the rule was last judged by and nothing else of the judging changed; not where this is its first
judging, its last result was ambiguous, Evenwhen changed the judging, or nothing changed and the
prompt was sent again only because no reply was saved. A second pass is judged against the last
second pass that read the rule: its models' cost is charged where no second pass read the rule
before, or where the model named for it isn't the one that read the rule last.

**What a pass is charged** is what its report adds to what the run's reports charged before it
(:func:`charged_by_the_pass`): what its conversations' charges come to beyond the most an earlier
report's charges came to, since a conversation's replies and its first judging are charged once;
what it judged again; and what a sample's prompts come to, each with its models' cost where the
service states it. A report states it beside what the run has cost in all. A pass that writes no
report, stopped part way, charges nothing: what it did is charged by the pass that finishes it.
"""
from __future__ import annotations

import dataclasses
import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from evenwhen.core.endings import (
    AGENT,
    AMBIGUOUS,
    HEARING,
    REPEATED,
    SETUP,
    TOOLS_ADDED,
    call_seconds,
    cut_off,
    played,
    simulated_user_replies,
)


@dataclass(frozen=True)
class Rates:
    """A fee card: Evenwhen's fee, in dollars, for a reply of the simulated user's on chat, a
    minute of a call, priced by the second, and a rule the LLM judge reads on one conversation.
    A code check is free."""

    simulated_user_reply: float
    call_minute: float
    rule_judged: float

    def __post_init__(self) -> None:
        for name in ("simulated_user_reply", "call_minute", "rule_judged"):
            value = getattr(self, name)
            if not (isinstance(value, int | float) and math.isfinite(value) and value >= 0):
                raise ValueError(f"a fee card's {name} must be a finite number of dollars, "
                                 f"0 or more, not {value!r}")

    def recorded(self) -> dict[str, Any]:
        """The card as a run records it."""
        return dataclasses.asdict(self)


#: The fee card a run is charged at where it names none: the fee on Team.
DEFAULT_RATES = Rates(simulated_user_reply=0.019, call_minute=0.145, rule_judged=0.004)
#: What a fee card recorded before the fee was charged beside the model's cost also held, which
#: is read past.
_RECORDED_BEFORE = ("tokens_a_rule_covers",)


def rates_of(recorded: Mapping[str, Any] | None) -> Rates:
    """The fee card a run records, :data:`DEFAULT_RATES` where it records none; one that
    isn't a fee card is refused, as a ValueError."""
    if recorded is None:
        return DEFAULT_RATES
    try:
        return Rates(**{key: value for key, value in recorded.items()
                        if key not in _RECORDED_BEFORE})
    except TypeError as wrong:
        raise ValueError(f"{dict(recorded)!r} isn't a fee card: {wrong}") from None


#: Why a conversation is not priced, each said as the report records it.
NEVER_REPLIED = "the agent never replied, so there was no conversation"
NOT_JUDGED = "judging isn't finished; it's charged once it's judged"
REPEATED_ITSELF = "the test stopped it when the simulated user repeated itself"
NOT_TESTED = ("the brief check found the simulated user left its brief, which kept the "
              "conversation from reaching the situation the brief is built around, so it didn't "
              "test its scenario")

#: Why a requirement judged anew on an episode is priced, or not.
FIRST_JUDGING = "this is the first time this rule was judged on this conversation"
LEFT_AMBIGUOUS = "the last answer was ambiguous, and this judging settles it"
JUDGING_CHANGED = "Evenwhen changed the judge configuration"
PACKAGE_CHANGED = "the package changed"
NOTHING_CHANGED = ("the package, the prompt version and the judge configuration haven't changed "
                   "since it was last judged, so the prompt was only sent again because no reply "
                   "to it was kept")
MODEL_NAMED = "the model named for this judging isn't the one this rule was last judged by"
PART_OF_THE_JUDGING = "a second pass is part of the judging it follows"


def price_usd(rates: Rates, *, simulated_user_replies: float = 0, seconds: float = 0,
              rules_judged: float = 0) -> float:
    """What these units come to at the fee card ``rates``, in dollars, rounded to a millionth of
    a dollar, since a second of a call is no whole number of them."""
    return round(simulated_user_replies * rates.simulated_user_reply
                 + seconds * rates.call_minute / 60
                 + rules_judged * rates.rule_judged, 6)


def _prompt_read(result: Mapping[str, Any]) -> float | None:
    """The input tokens of the first prompt the LLM judge read for one requirement, ``result``
    as a report keeps it, what a truncated conversation set aside among it, ``prompt_tokens``;
    None where no LLM call answered it, or its prompt got no real answer."""
    read = result["set_aside"] if isinstance(result.get("set_aside"), Mapping) else result
    asked = read.get("asked") or ()
    return None if not asked or read.get("no_answer") else read.get("prompt_tokens")


def prompts_read(results: Iterable[Mapping[str, Any]]) -> list[float]:
    """The size of the prompt of each rule the LLM judge read on one conversation, ``results``
    its outcomes as a report keeps them, each with its first prompt's input tokens. A prompt
    asked again is the same rule, so a rule counts once, sized by its first call; a smoke-test
    call is on no rule, and a code check asks no prompt."""
    return [size for size in (_prompt_read(one) for one in results) if size is not None]


def charge(row: Mapping[str, Any], rates: Rates, *, brief: Mapping[str, Any] | None = None,
           judged: bool = True, prompts: Iterable[float] = (),
           carried: bool = False) -> dict[str, Any]:
    """What the conversation ``row`` holds is priced at, at the fee card ``rates``: ``charged``,
    with ``why`` where it is not; ``simulated_user_replies``, or ``seconds`` on a call;
    ``rules_judged``; and ``fee_usd``, what they come to at the fee where it is priced and
    nothing where it is not, which is its ``price_usd`` until the model's cost is added
    (:func:`with_model_cost`). ``brief`` is the brief check's reading of
    the conversation, ``{"followed": ...}``, with ``reached`` where it found a departure and read
    whether the conversation still reached the situation its brief is built around, None where
    no brief check read it; ``judged`` whether its judging is finished, no outcome on it waiting
    on a page; ``prompts`` the size of the prompt of each rule judged on it (:func:`prompts_read`);
    and ``carried`` whether it was played by another run, so that what ran here is its judging
    alone, its replies or seconds stated as none, and ``carried`` stated. A row
    :func:`~evenwhen.core.endings.cut_off` refuses is refused, as a ValueError."""
    why = _not_charged(row, cut_off(row), brief, judged)
    unit, count = (("seconds", call_seconds(row)) if row.get("speech") is not None
                   else ("simulated_user_replies", simulated_user_replies(row)))
    ran = {unit: 0 if carried else count}
    rules = len(list(prompts))
    fee = 0.0 if why else price_usd(rates, **ran, rules_judged=rules)
    return {"charged": why is None, **({"why": why} if why else {}),
            **({"carried": True} if carried else {}), **ran,
            "rules_judged": rules, "fee_usd": fee, "price_usd": fee}


def with_model_cost(charged: Mapping[str, Any], model_usd: float) -> dict[str, Any]:
    """A charge, ``charged`` as :func:`charge`, :func:`sample_charge` or
    :func:`judged_again_charge` gives it, with what Evenwhen's service charged for the model
    calls that served it, ``model_usd``, added to its price."""
    return {**charged, "model_usd": round(model_usd, 6),
            "price_usd": round(float(charged["fee_usd"]) + model_usd, 6)}


def _not_charged(row: Mapping[str, Any], cut: Mapping[str, Any] | None,
                 brief: Mapping[str, Any] | None, judged: bool) -> str | None:
    """Why the conversation ``row`` holds is not priced, ``cut`` how it was truncated; None
    where it is. A call that ended is priced whether or not the agent spoke on it and whether
    or not its judging is finished."""
    call = row.get("speech") is not None
    if not played(row):
        return NEVER_REPLIED
    if not call and not judged:
        return NOT_JUDGED
    if brief is not None and brief.get("followed") is False and brief.get("reached") is False:
        return NOT_TESTED
    if cut is not None and cut["by"] == REPEATED and cut["sender"] != AGENT:
        return REPEATED_ITSELF
    return None


def sample_charge(prompts: Iterable[float], rates: Rates) -> dict[str, Any]:
    """What a sample comes to at the fee card ``rates``, ``prompts`` the size of each prompt it
    asked: ``rules_judged``, their ``fee_usd``, which is their ``price_usd`` until the model's
    cost is added, and the card, ``rates``."""
    rules = len(list(prompts))
    fee = price_usd(rates, rules_judged=rules)
    return {"rules_judged": rules, "fee_usd": fee, "price_usd": fee, "rates": rates.recorded()}


def judged_again(before: Mapping[str, Any] | None, now: Mapping[str, Any], *,
                 named: bool = False, second_pass: bool = False) -> dict[str, Any]:
    """Whether a requirement judged anew on an episode is priced, and why,
    ``{"charged", "why"}``. ``before`` is its last judging on the episode,
    the latest the run's reports record: its ``outcome``, null for a fault,
    with ``pending`` where it waited on a page; when it was judged,
    ``judged_at``; and the parts of the judge configuration
    (:data:`~evenwhen.core.endings.SETUP`, :data:`~evenwhen.core.endings.HEARING`) and the
    ``package_sha256`` it was judged under; None where no report records an outcome of it.
    ``now`` is the judge configuration and the package of this judging; ``named`` whether its
    judge model was named for it rather than left to the stage's default. A ``second_pass``
    is judged against the last second pass that read the requirement, and is priced only for
    a model named for it that isn't the one that read it last."""
    if before is None or before.get("pending") is True:
        return {"charged": False, "why": FIRST_JUDGING}
    if second_pass:
        anew = named and _model_named_anew(before, now, ("prompt_version", TOOLS_ADDED))
        return ({"charged": True, "why": MODEL_NAMED} if anew
                else {"charged": False, "why": PART_OF_THE_JUDGING})
    if before.get("outcome") == AMBIGUOUS:
        return {"charged": False, "why": LEFT_AMBIGUOUS}
    if _judging_changed(before, now):
        if named and _model_named_anew(before, now, ("prompt_version", "sample", TOOLS_ADDED)):
            return {"charged": True, "why": MODEL_NAMED}
        return {"charged": False, "why": JUDGING_CHANGED}
    if before.get("package_sha256") != now.get("package_sha256"):
        return {"charged": True, "why": PACKAGE_CHANGED}
    return {"charged": False, "why": NOTHING_CHANGED}


def _judging_changed(before: Mapping[str, Any], now: Mapping[str, Any]) -> bool:
    """Whether the judge configuration ``now`` is not the one ``before`` was judged
    under: a part of :data:`~evenwhen.core.endings.SETUP` differs, or
    :data:`~evenwhen.core.endings.TOOLS_ADDED`, or the model that hears."""
    return (any(before.get(part) != now.get(part) for part in (*SETUP, TOOLS_ADDED))
            or _hearing_changed(before, now))


def _hearing_changed(before: Mapping[str, Any], now: Mapping[str, Any]) -> bool:
    """Whether a model that hears that both ``before`` and ``now`` name, or the effort it
    reasons at, differs."""
    model, effort = HEARING
    return bool(before.get(model) and now.get(model)
                and (before.get(model), before.get(effort)) != (now.get(model), now.get(effort)))


def _model_named_anew(before: Mapping[str, Any], now: Mapping[str, Any],
                      kept: Iterable[str]) -> bool:
    """Whether ``now`` judges by another judge model than ``before`` did, with the parts
    ``kept`` of the judge configuration and the model that hears the same."""
    return (before.get("judge_model") != now.get("judge_model")
            and all(before.get(part) == now.get(part) for part in kept)
            and not _hearing_changed(before, now))


def judged_again_charge(judged: Iterable[Mapping[str, Any]],
                        results: Iterable[Mapping[str, Any]], rates: Rates) -> dict[str, Any]:
    """What judging a conversation again comes to at the fee card ``rates``: ``judged``, the
    requirements judged anew on it as :func:`judged_again` decides each, ``requirements``; how
    many are ``charged``, those of them a model answered by a call as ``results`` hold them
    (:func:`prompts_read`); and their ``fee_usd``, which is their ``price_usd``."""
    answered = {one["requirement"] for one in results if _prompt_read(one) is not None}
    priced = [{**one, "rules_judged": int(one["charged"] and one["requirement"] in answered)}
              for one in judged]
    rules = sum(one["rules_judged"] for one in priced)
    fee = price_usd(rates, rules_judged=rules)
    return {"charged": sum(1 for one in priced if one["charged"]), "rules_judged": rules,
            "fee_usd": fee, "price_usd": fee, "requirements": priced}


def judged_again_totals(each: Iterable[Mapping[str, Any]], rates: Rates) -> dict[str, Any]:
    """A run's requirements judged anew over what each of its conversations records of them,
    ``each``: how many are priced and how many not, the ``rules_judged`` they charge for, and
    their ``fee_usd`` and ``price_usd`` at the fee card ``rates``."""
    total: dict[str, Any] = {"charged": 0, "not_charged": 0, "rules_judged": 0}
    for one in each:
        for judged in one["requirements"]:
            total["charged" if judged["charged"] else "not_charged"] += 1
            total["rules_judged"] += judged.get("rules_judged", 0)
    fee = price_usd(rates, rules_judged=total["rules_judged"])
    return {**total, "fee_usd": fee, "price_usd": fee}


def charges(each: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """A run's totals over each of its conversations' prices, ``each``, in order: how many are
    priced and how many not, and over those priced, the ``simulated_user_replies``, the
    ``seconds``, the ``rules_judged``, the ``fee_usd``, the ``model_usd`` where each states it,
    and the ``price_usd``. A charge of an earlier schema, which states no ``fee_usd``, is its
    price."""
    total: dict[str, Any] = {"charged": 0, "not_charged": 0, "simulated_user_replies": 0,
                             "seconds": 0, "rules_judged": 0, "fee_usd": 0.0, "price_usd": 0.0}
    held = list(each)
    model = held and all("model_usd" in one for one in held)
    if model:
        total["model_usd"] = 0.0
    for one in held:
        if model:
            total["model_usd"] += one["model_usd"]
        if not one["charged"]:
            total["not_charged"] += 1
            total["price_usd"] += one["price_usd"]
            continue
        total["charged"] += 1
        for unit in ("simulated_user_replies", "seconds", "rules_judged"):
            total[unit] += one.get(unit, 0)
        total["fee_usd"] += one.get("fee_usd", one["price_usd"] - one.get("model_usd", 0.0))
        total["price_usd"] += one["price_usd"]
    for money in ("fee_usd", "model_usd", "price_usd"):
        if money in total:
            total[money] = round(total[money], 6)
    return total


def charged_before(reports: Iterable[Mapping[str, Any]]) -> dict[str, float]:
    """What a run's ``reports`` say it was charged before the pass about to write one:
    ``in_all_usd``, the most any states the run has cost in all, and ``charges_usd``, the most
    any states its conversations' charges come to. A report that states no ``charged``, of an
    earlier schema, is taken to have cost its charges, with what it judged again and what its
    sample's prompts came to."""
    in_all = charges_usd = 0.0
    for report in reports:
        stated = float((report.get("charges") or {}).get("price_usd") or 0.0)
        charges_usd = max(charges_usd, stated)
        charged = report.get("charged")
        in_all = max(in_all, float(charged["in_all_usd"]) if isinstance(charged, Mapping) else (
            stated + float((report.get("re_judged") or {}).get("price_usd") or 0.0)
            + float((report.get("sample_charge") or {}).get("price_usd") or 0.0)))
    return {"in_all_usd": round(in_all, 6), "charges_usd": round(charges_usd, 6)}


def charged_by_the_pass(before: Mapping[str, float], *, charges_usd: float | None,
                        judged_again_usd: float, sample_usd: float) -> dict[str, float]:
    """What a pass is charged, given what the run was charged ``before`` it
    (:func:`charged_before`): what its report's ``charges_usd`` come to beyond the most an
    earlier report's did, none where it states none, with what it judged again,
    ``judged_again_usd``, and what its sample's prompts come to, ``sample_usd``. It states
    ``earlier_usd``, what the run had cost before; ``this_pass_usd``; and ``in_all_usd``, what
    the run has cost in all."""
    added = (max(0.0, (charges_usd or 0.0) - before["charges_usd"]) if charges_usd is not None
             else 0.0) + judged_again_usd + sample_usd
    return {"earlier_usd": before["in_all_usd"], "this_pass_usd": round(added, 6),
            "in_all_usd": round(before["in_all_usd"] + added, 6)}
