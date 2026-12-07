"""The values that cross the judging interface (`evaluation/judge_interface.py`) as JSON text, for
a judge that runs in another process: the request, each result the judge gives back as it comes,
what stopped a pass, what it says of itself and the messages that stop a pass.

The request is :class:`~evenwhen.evaluation.judge_interface.JudgingRequest`, its fields as they
stand: a rule's fault, wherever one stands for whether a call succeeded or for what a prompt met,
is ``{"requirement", "error", "where"}``, a quote ``{"words", "label", "span"}`` and the rate
card as a run records it. What a pass gives back is a sequence of JSON texts, one for each of::

    {"conversation": <ConversationJudged>}
    {"finished": {"prompts_pending": <count>}}
    {"raised": {"deadline": true} | {"spend": true}
               | {"price_limit": <dollars>[, "needs_usd": <dollars>, "left_usd": <dollars>]}
               | {"cancelled": <reason>}
               | {"refused": {"kind", "statement", "advice", "cli_statement"}}}

A pass ends with ``finished`` or ``raised``. The judge describes itself as ``{"models",
"from_answers_file", "version"}``, and a stop is ``{"run", "asked_in", "cancelled"}``.
"""
from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from evenwhen.core.json_contracts import parse_json_object, require_exact_fields
from evenwhen.core.price_limit import PriceLimitReached
from evenwhen.core.provider_errors import (
    InsufficientBalanceError,
    NotSent,
    ProviderRefusedError,
)
from evenwhen.core.refusal import Refusal, RefusedValue
from evenwhen.core.typed_json import as_plain, from_plain
from evenwhen.episodes.deadline import Cancelled
from evenwhen.evaluation.judge_interface import (
    ConversationJudged,
    JudgingFinished,
    JudgingModel,
    JudgingRequest,
)
from evenwhen.evaluation.judging_stopped import DeadlinePassed, JudgingStopped, SpendReached

#: Each kind of refusal a pass can end with, by the name it crosses under; a refusal of any other
#: class crosses as the nearest of these it is one of.
REFUSALS: dict[str, type[Refusal]] = {
    "insufficient_balance": InsufficientBalanceError, "not_sent": NotSent,
    "provider_refused": ProviderRefusedError, "judging_stopped": JudgingStopped,
    "refused_value": RefusedValue, "refused": Refusal}
#: The fields a price limit's stop crosses with: the limit, and what the next charge needs held
#: and the limit leaves of it where the holder knows them.
_PRICE_LIMIT_FIELDS = ({"price_limit"}, {"price_limit", "needs_usd", "left_usd"})


def _text(held: Any) -> str:
    return json.dumps(held, ensure_ascii=False, allow_nan=False)


def request_as_json(request: JudgingRequest) -> str:
    """``request`` as JSON text."""
    return _text(as_plain(request))


def request_from_json(text: str) -> JudgingRequest:
    """The judging request the JSON text ``text`` holds."""
    return from_plain(JudgingRequest, parse_json_object(text, "the judging request"),
                      "the judging request")


def given_as_json(given: ConversationJudged | JudgingFinished) -> str:
    """One thing a pass gives back, a conversation judged or the pass finished, as JSON text."""
    if isinstance(given, JudgingFinished):
        return _text({"finished": {"prompts_pending": given.prompts_pending}})
    return _text({"conversation": as_plain(given)})


def raised_as_json(raised: BaseException) -> str:
    """What stopped a pass, as JSON text; anything that is no stop or refusal a pass ends with
    is refused, as a TypeError."""
    if isinstance(raised, DeadlinePassed):
        held: dict[str, Any] = {"deadline": True}
    elif isinstance(raised, SpendReached):
        held = {"spend": True}
    elif isinstance(raised, PriceLimitReached):
        held = {"price_limit": raised.limit_usd,
                **({"needs_usd": raised.needs_usd, "left_usd": raised.left_usd}
                   if raised.needs_usd is not None and raised.left_usd is not None else {})}
    elif isinstance(raised, Cancelled):
        held = {"cancelled": raised.reason}
    elif isinstance(raised, Refusal):
        kind = next(name for name, one in REFUSALS.items() if isinstance(raised, one))
        held = {"refused": {"kind": kind, "statement": raised.statement,
                            "advice": raised.advice, "cli_statement": raised.cli_statement}}
    else:
        raise TypeError(f"{type(raised).__name__} is no stop a judging pass ends with")
    return _text({"raised": held})


def given_from_json(text: str) -> ConversationJudged | JudgingFinished:
    """One thing a pass gave back, from its JSON text; what stopped the pass is raised."""
    held = parse_json_object(text, "what the judge gave back")
    if len(held) != 1:
        raise ValueError("what the judge gave back must hold exactly one of conversation, "
                         f"finished and raised, not {sorted(held)}")
    if "conversation" in held:
        return from_plain(ConversationJudged, held["conversation"], "a conversation judged")
    if "finished" in held:
        finished = held["finished"]
        require_exact_fields(finished, {"prompts_pending"}, "the pass finished")
        return JudgingFinished(int(finished["prompts_pending"]))
    if "raised" not in held:
        raise ValueError("what the judge gave back must hold exactly one of conversation, "
                         f"finished and raised, not {sorted(held)}")
    raise _raised(held["raised"])


def _raised(held: Mapping[str, Any]) -> BaseException:
    if isinstance(held, Mapping) and "price_limit" in held and set(held) in _PRICE_LIMIT_FIELDS:
        return PriceLimitReached(float(held["price_limit"]),
                                 *((float(held["needs_usd"]), float(held["left_usd"]))
                                   if "needs_usd" in held else ()))
    if not isinstance(held, Mapping) or len(held) != 1:
        raise ValueError(f"what stopped the pass must hold one stop, not {held!r}")
    if held.get("deadline") is True:
        return DeadlinePassed()
    if held.get("spend") is True:
        return SpendReached()
    if "cancelled" in held:
        return Cancelled(str(held["cancelled"]))
    refused = held.get("refused")
    if not isinstance(refused, Mapping):
        raise ValueError(f"what stopped the pass must hold one stop, not {held!r}")
    require_exact_fields(refused, {"kind", "statement", "advice", "cli_statement"},
                         "the refusal")
    kind = REFUSALS.get(str(refused["kind"]))
    if kind is None:
        raise ValueError(f"{refused['kind']!r} is no refusal a pass ends with")
    return kind(refused["statement"], refused["advice"], cli_statement=refused["cli_statement"])


def description_as_json(models: tuple[JudgingModel, ...], from_answers_file: bool,
                        version: str) -> str:
    """What a judge says of itself, as JSON text."""
    return _text({"models": as_plain(models), "from_answers_file": from_answers_file,
                  "version": version})


def description_from_json(text: str) -> tuple[tuple[JudgingModel, ...], bool, str]:
    """What a judge says of itself, from its JSON text: its models, whether an answers file
    gives its answers, and its version."""
    held = parse_json_object(text, "the judge's description")
    require_exact_fields(held, {"models", "from_answers_file", "version"},
                         "the judge's description")
    return (from_plain(tuple[JudgingModel, ...], held["models"], "the judge's models"),
            bool(held["from_answers_file"]), str(held["version"]))


def stop_as_json(run: str, asked_in: str, cancelled: str | None) -> str:
    """A message that stops a pass, as JSON text."""
    return _text({"run": run, "asked_in": asked_in, "cancelled": cancelled})


def stop_from_json(text: str) -> tuple[str, str, str | None]:
    """The run, the pass's begin time and the caller's reason, None for the deadline, of a
    message that stops a pass."""
    held = parse_json_object(text, "the stop")
    require_exact_fields(held, {"run", "asked_in", "cancelled"}, "the stop")
    return str(held["run"]), str(held["asked_in"]), held["cancelled"]
