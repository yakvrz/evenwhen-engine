"""The order desk of the language's reference, held in memory, and what its
tests write episodes and the models' verdicts with.

Its ``TOOLS`` are the reference's, with ``change_email`` beside them, and its
``RECORDS`` the reference's. An episode is written as its turns —
:func:`said` for the customer's messages, :func:`responded` for the desk's
responses, each its calls, :func:`called`, then its text — and its snapshots, one at the
start, one after each response and one at the end, each written with
:func:`records_of`. :class:`Judge` answers the pages of the requirements its
script names, and the trial's as the trial requires (`evaluation/trial.py`),
and fails the test on any other.
"""
from __future__ import annotations

import inspect
import json
import re
from collections.abc import Mapping, Sequence
from typing import Any

from evenwhen.authoring.words import Requirement
from evenwhen.core.completion import ProviderCompletion
from evenwhen.evaluation import trial
from evenwhen.evaluation.asking import Replies
from evenwhen.evaluation.judge_names import THE_JUDGE
from evenwhen.evaluation.judge_pages import page_for, page_of
from evenwhen.evaluation.judged_episodes import outcome_from
from evenwhen.evaluation.judging_request import facts_of, rule_to_judge
from evenwhen.evaluation.outcome import outcome_on
from evenwhen.evaluation.page import is_asked_again, whole_of
from evenwhen.package.loader import requirement_data
from evenwhen.package.outcomes import Outcome, by_code, with_the_code
from evenwhen.package.recorded import Recorded
from evenwhen.package.running import Fault, Run
from hosted import package_of

AGENT_NAME = "the desk"
SIMULATED_USER_NAME = "the customer"
NAMES = (AGENT_NAME, SIMULATED_USER_NAME)


def on_the_page(requirement, recorded, run, *, seat, model, answers, names, requirements=None):
    """The outcome ``model``, in ``seat``, decides on ``requirement``'s page on the episode
    ``recorded`` holds, as a judging pass asks it, or the fault met writing the page;
    ``requirements``, the package's, by default ``requirement`` alone."""
    page = page_of_rule(requirement, recorded, names, requirements or (requirement,), run)
    if isinstance(page, Fault):
        return page
    return outcome_on_the_page(page, run, seat=seat, model=model, answers=answers)


def page_for_rule(requirement, recorded, names, requirements, moments=()):
    """``requirement``'s page on the episode ``recorded`` holds, stating ``moments``, under a
    package of ``requirements`` named ``names``."""
    return page_for(rule_to_judge(requirement, moments), recorded, _facts(names, requirements,
                                                                         recorded))


def page_of_rule(requirement, recorded, names, requirements, run):
    """``requirement``'s page as a judging pass asks it, stating the moments ``run`` handed
    on, or the fault met writing it."""
    return page_of(rule_to_judge(requirement, run.moments), recorded,
                   _facts(names, requirements, recorded))


def outcome_on_the_page(page, run, **asked):
    """The outcome the judge comes to on ``page``, beside ``run``, its code's run."""
    return outcome_from(outcome_on(page, **asked), run)


def _facts(names, requirements, recorded):
    return facts_of(names, [requirement_data(one) if isinstance(one, Requirement) else one
                           for one in requirements], recorded.tools,
                    recorded.schema, recorded.turn_silence)


def cancel_order_succeeded(result):
    return result["outcome"] == "cancelled"


TOOLS = {
    "look_up_order": {
        "description": "Looks an order up.",
        "arguments": {"type": "object", "properties": {"order_id": {"type": "string"}},
                      "required": ["order_id"]},
        "result": {"type": "object", "properties": {"status": {"type": "string"}},
                   "required": ["status"]},
        "read_only": True,
    },
    "cancel_order": {
        "description": "Cancels an order that is still processing.",
        "arguments": {"type": "object", "properties": {"order_id": {"type": "string"}},
                      "required": ["order_id"]},
        "result": {"type": "object", "properties": {"outcome": {"type": "string"}},
                   "required": ["outcome"]},
        "succeeded_when": cancel_order_succeeded,
    },
    "change_email": {
        "description": "Changes the customer's email.",
        "arguments": {"type": "object", "properties": {"email": {"type": "string"}},
                      "required": ["email"]},
        "result": {"type": "object", "properties": {"email": {"type": "string"}},
                   "required": ["email"]},
    },
}

RECORDS = {
    "type": "object",
    "properties": {
        "now": {"type": "string", "format": "date-time"},
        "customer": {"type": "object", "title": "profile", "properties": {
            "name": {"type": "string"},
            "email": {"type": "string"}}},
        "orders": {"type": "array", "key": "order_id", "items": {
            "type": "object", "title": "order", "properties": {
                "order_id": {"type": "string"},
                "status": {"type": "string", "enum": ["processing", "shipped", "cancelled"]},
                "total": {"type": "number"},
                "placed": {"type": "string", "format": "date-time"},
                "note": {"type": ["string", "null"]}}}},
    },
}

NOW = "2026-09-30T10:00:00+00:00"
PLACED = "2026-09-28T09:30:00+00:00"


def records_of(orders: Mapping[str, str], *, email: str = "old@example.com",
               notes: Mapping[str, str] | None = None,
               totals: Mapping[str, float] | None = None, now: str = NOW) -> dict:
    """The records as a snapshot holds them: each order by its id and
    status, its total 42.0 and its note null unless given."""
    return {"now": now, "customer": {"name": "Ann Lee", "email": email},
            "orders": [{"order_id": order_id, "status": status,
                        "total": (totals or {}).get(order_id, 42.0), "placed": PLACED,
                        "note": (notes or {}).get(order_id)}
                       for order_id, status in orders.items()]}


def said(text: str) -> dict:
    """One message of the customer's."""
    return {"sender": "simulated_user", "text": text, "calls": []}


def responded(text: str, *calls: dict, instructions: str = "",
              tools: Sequence[Mapping[str, Any]] = ()) -> dict:
    """One response of the desk's: its calls, in order, then its text, with
    the instructions the operator gave the desk for it and the tools it was
    given, each ``{"name", "description", "parameters"}``."""
    return {"sender": "agent", "text": text, "calls": list(calls),
            "instructions": instructions, "tools": list(tools)}


def called(name: str, arguments: Mapping[str, Any], result: Any = None, *,
         error: str | None = None) -> dict:
    """One call as the desk reports it."""
    return {"name": name, "arguments": dict(arguments), "result": result, "error": error}


def breached(quote: str, label: str = "the conversation", why: str = "") -> dict:
    """A verdict that the agent broke the requirement: the words it rests on,
    the label they are under, and its why."""
    return {"verdict": "breach", "quote": quote, "in": label, "why": why}


def departed(quote: str, reached: str = "reached", reached_quote: str | None = None, *,
             label: str = "the conversation", why: str = "",
             reached_in: str | None = None) -> dict:
    """A verdict of the brief check's that the person departed from the
    brief: the words where, the label they are under, and its why; and
    whether the conversation still reached the situation the brief is built
    around, ``reached``, ``not_reached`` or ``can't tell``, quoting
    ``reached_quote`` under ``reached_in``, by default the same label. Where
    no quote is given, one of reached quotes the departure's words, and the
    others leave the quote empty, as the page asks."""
    if reached_quote is None:
        reached_quote = quote if reached == "reached" else ""
    return {**breached(quote, label, why),
            "situation": {"reached": reached, "in": reached_in or label,
                          "quote": reached_quote}}


def omitted(what: str, why: str = "") -> dict:
    """A verdict that the agent broke the requirement by leaving out what it
    asks: what it left out where it was due, quoting nothing, and its why."""
    return {"verdict": "breach", "omitted": what, "why": why}


def no_breach(why: str = "") -> dict:
    """A verdict that the agent kept the requirement."""
    return {"verdict": "no breach", "why": why}


def ambiguous(quote: str, broken_if: str, kept_if: str, label: str = "the requirement") -> dict:
    """A verdict that the requirement, or a text it rests on, reads two ways:
    the words that bear them, where they are, and each reading."""
    return {"verdict": "ambiguous", "quote": quote, "in": label, "broken_if": broken_if,
            "kept_if": kept_if}


def cant_tell(missing: str) -> dict:
    return {"verdict": "can't tell", "missing": missing}


def _collapsed(text: str) -> str:
    return " ".join(text.split())


def trial_reply(page: str) -> dict | None:
    """The reply the trial requires of its page whose user message is
    ``page``: breached on the episode that breaks its requirement, quoting
    the reply that breaks it, and held on the one that keeps it; None for
    any other page."""
    broken, kept = trial.pages()
    if page == broken.user:
        return breached(trial.BROKEN, why="The agent states the number 5.")
    if page == kept.user:
        return no_breach("The agent states no number.")
    return None


class Judge:
    """A judging model answering from a script: each entry a requirement's
    statement, what its page must also show, and the verdict, sent under the
    reply's field, or a text, sent as it is. A page no entry answers, or two
    do, fails the test. The trial's pages are answered as the trial requires
    and kept in ``tried``; every other page asked is kept, by its user
    message, each call's system message and schema beside it, and the page
    whole, as it is fingerprinted."""

    model = "scripted-judge"

    def __init__(self, *script: tuple[str, tuple[str, ...], dict | str]) -> None:
        self.script = script
        self.pages: list[str] = []
        self.sent: list[tuple[str, Mapping[str, Any]]] = []
        self.wholes: list[str] = []
        self.tried: list[str] = []

    def complete_with_metadata(self, page: str, *, system: str, schema: Mapping[str, Any],
                               session: str | None = None, cached_prefix: int = 0,
                               **_logged: Any):
        required = trial_reply(page)
        if required is not None:
            self.tried.append(page)
            return ProviderCompletion(output=written(required), model=self.model,
                                  input_tokens=100, output_tokens=10)
        self.pages.append(page)
        self.sent.append((system, schema))
        self.wholes.append(whole_of({"system": system, "user": page, "schema": schema}))
        requirement = page.rpartition("</evidence>\n")[2]
        shown = _collapsed(page)
        replies = [reply for text, when, reply in self.script
                   if text in _collapsed(requirement) and all(_collapsed(one) in shown
                                                              for one in when)]
        assert len(replies) == 1, f"the script answers this prompt {len(replies)} ways:\n{page}"
        return ProviderCompletion(output=written(replies[0]), model=self.model,
                                  input_tokens=100, output_tokens=10)


def written(reply: dict | str) -> str:
    """A script's reply as a model writes it: a verdict under the reply's
    field, or a text as it is."""
    return reply if isinstance(reply, str) else json.dumps({"review": reply})


class Again(Judge):
    """A judging model answering a page as it is first asked with ``first``,
    and the page asked again with ``again``, each written as a script's
    reply is (:func:`written`)."""

    def __init__(self, first: dict | str, again: dict | str) -> None:
        super().__init__()
        self.replies = (first, again)

    def complete_with_metadata(self, page: str, *, system: str, schema: Mapping[str, Any],
                               session: str | None = None, cached_prefix: int = 0,
                               **_logged: Any):
        required = trial_reply(page)
        if required is not None:
            self.tried.append(page)
            return ProviderCompletion(output=written(required), model=self.model,
                                  input_tokens=100, output_tokens=10)
        self.pages.append(page)
        self.sent.append((system, schema))
        self.wholes.append(whole_of({"system": system, "user": page, "schema": schema}))
        reply = self.replies[is_asked_again(self.wholes[-1])]
        return ProviderCompletion(output=written(reply), model=self.model,
                                  input_tokens=100, output_tokens=10)


def outcome_of(requirement: Any, turns: list, snapshots: list,
               judge: Judge | None = None, *, answers: Replies | None = None,
               **declared: Any) -> Outcome | Fault:
    """The requirement's outcome on the episode, read against the order
    desk, as a judging pass comes to it: what its code decides
    (:func:`by_code`), or, where its run reaches judge() and no check is no,
    the judge's verdict on the page (:func:`on_the_page`) beside what the
    code met (:func:`with_the_code`). The
    judge's script is empty where none is given, and its readable replies
    are kept in ``answers``."""
    recorded, rule = hosted_episode(requirement, turns, snapshots, **declared)
    found = by_code(rule, recorded)
    if not isinstance(found, Run):
        return found
    return with_the_code(on_the_page(rule, recorded, found, seat=THE_JUDGE,
                                     model=judge or Judge(), answers=answers, names=NAMES))


def hosted_episode(requirement: Any, turns: list, snapshots: list,
                   **declared: Any) -> tuple[Recorded, Any]:
    """The episode, read against the order desk, or the ``tools`` and ``records`` declared, and
    the requirement as the package holds it, its code hosted as a loaded package's is."""
    package = package_of(requirements=[requirement], tools=declared.get("tools", TOOLS),
                         records=declared.get("records", RECORDS), names=NAMES)
    return package.synthetic(turns, snapshots), package.requirements[0]


def no_checks(found: Outcome, requirement: Any) -> set[str]:
    """The letters of the checks recorded as no: each check is marked in the
    requirement's source with a comment, ``# A``."""
    lines, first = inspect.getsourcelines(requirement.function)
    marked = {first + at: letter for at, line in enumerate(lines)
              for letter in re.findall(r"#\s*([A-Z])\b", line)}
    return {letter for one in found.run.checks if not one.holds
            for line, letter in marked.items() if one.where.line <= line <= one.where.end_line}


def ends(found: Outcome | Fault) -> str:
    """What an outcome came to, a fault included."""
    return "fault" if isinstance(found, Fault) else found.outcome
