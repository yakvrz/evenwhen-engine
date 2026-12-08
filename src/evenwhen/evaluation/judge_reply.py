"""The judge's reply: how a page is put to a model and how its reply is
read back, and the versions and layouts of the text it is asked in.

One protocol, stated once, at the bottom of the tree, so every call above it
asks and reads the same way. A second reply shape is a second answer to "what
counts as an answer", and the two drift the first time a provider bends one.

A call puts one page (`evaluation/page.py`): a fixed system message, then the
evidence and the requirement, and the JSON Schema its reply must satisfy,
sent as a strict structured output. A reply is one JSON object holding one field, :data:`REVIEW`,
whose value is one alternative of a union, each naming itself with a
one-value ``enum`` on ``verdict`` (:func:`reply_schema`). A reply that is not
JSON, or does not fit its page's schema, is unreadable (:func:`read_reply`).

The verdict is one of the five answers (`core/contracts.py`): :data:`BREACH`,
with the ``quote`` it rests on, the label it is ``in`` and its ``why``;
:data:`BREACH` by omission, with what the agent ``omitted``
where it was due and its ``why``, quoting nothing, since what is absent has no
words; :data:`NO_BREACH`, with its ``why``; :data:`DID_NOT_COME_UP`, with
``why``, a sentence that must say something; :data:`AMBIGUOUS`, with the
``quote`` of the words that bear two readings, ``in`` a label or
:data:`~evenwhen.core.contracts.THE_REQUIREMENT`, ``kept_if`` and ``broken_if``; or
:data:`CANT_TELL`, with what is ``missing``. The labels a quote may be in
are those whose things hold a text to quote, and a page always gives one.

A requirement's page that states the moments its code handed on
(`evaluation/page_moments.py`) is answered moment by moment, :data:`EACH_MOMENT`: for
each moment, by its number, :data:`BREACH`, :data:`NO_BREACH`,
:data:`DID_NOT_COME_UP` or :data:`CANT_TELL`, and why (:class:`Moments`). Such a
page takes no other breach, no breach or did not come up, and a page that states
no moment takes no answer moment by moment; ambiguous and can't tell answer the
whole page on either. Every requirement's page offers it, so the pages of one
episode share one reply schema.

On the brief check's page (:func:`~evenwhen.evaluation.page_brief.brief_page`), a
breach is a departure from the brief, and it also says, under
:data:`SITUATION`, whether the conversation still reached the situation the
brief is built around: :data:`REACHED`, with the ``quote`` of where in the
conversation it came up and the label it is ``in``; :data:`NOT_REACHED`, where
the departure kept it from getting there; or :data:`CANT_TELL`
(:class:`Departure`). Only the quote of :data:`REACHED` is read: nothing in a
conversation shows that something did not happen, so not reached rests on no
quote, as a breach by omission does, and neither does can't tell. It offers
no :data:`DID_NOT_COME_UP`: a brief is always there to be followed.

Whether a quote is where the reply says it is, is code's to find
(:func:`~evenwhen.core.quotes.quoted_from`), a departure's quote of where the
situation came up as any other. The check is existence: whether
the quote shows what the verdict claims is the model's reading, which
calibration measures; what code can make inexpressible is a verdict, or a
reading, that points at nothing. A reply whose quote is not found is asked
once more, on its page with a note beneath saying so and what may be quoted
(`evaluation/page_asked_again.py`). A breach of omission rests on its occasion instead:
a page is asked only where the requirement's code reached ``judge()``, the
occasion code found the statement applies to, and that is where its flag
stands (`evaluation/outcome.py`).

The protocol's words are part of the measurement, so the text carries its
own version, and an answer is kept under the version it was given under. The
estimate prices a version from what calls under it measured.
"""
from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from evenwhen.core import contracts
from evenwhen.core.contracts import (
    AMBIGUOUS,
    BREACH,
    CANT_TELL,
    DID_NOT_COME_UP,
    NO_BREACH,
    THE_REQUIREMENT,
)
from evenwhen.core.json_contracts import without_lone_surrogates
from evenwhen.core.judge_protocol import EACH_MOMENT, PROTOCOL_VERSION, Ambiguous
from evenwhen.core.quotes import Quote
from evenwhen.core.schema_validation import validate_json_schema_value

#: The field a reply holds its verdict under.
REVIEW = "review"

#: The answers each moment of a reply moment by moment takes.
MOMENT_ANSWERS = (BREACH, NO_BREACH, DID_NOT_COME_UP, CANT_TELL)

#: The field a departure from the brief says under whether the conversation
#: still reached the situation the brief is built around, and its answers:
#: that it did, quoting where, and that the departure kept it from getting
#: there, beside :data:`CANT_TELL`.
SITUATION = "situation"
REACHED = "reached"
NOT_REACHED = "not_reached"

#: The version of the brief check's page (`evaluation/page_brief.py`,
#: :func:`~evenwhen.evaluation.page_brief.brief_page`): its words, asked and read
#: on this protocol's replies, the page giving the situation the episode's
#: scenario is built around, and a breach on it saying whether the
#: conversation still reached that situation, quoting where it came up only
#: where it did (:class:`Departure`); a closing question answered with a no
#: and a goodbye is no going on past where the brief says to stop; asked again
#: where a quote is not found, its note says how far each is found. Every kept
#: answer to it carries this version.
BRIEF_PROTOCOL_VERSION = "evenwhen.prompt.brief.v1"

#: The versions of the brief check's page whose calls price it.
BRIEF_LAYOUT_VERSIONS = (BRIEF_PROTOCOL_VERSION,)


def protocol_of(stage: str) -> str:
    """The version of the text a page in ``stage`` is asked in: the brief
    check's page's, or the prompt version's."""
    return BRIEF_PROTOCOL_VERSION if stage == contracts.BRIEF_CHECK_STAGE else PROTOCOL_VERSION


def protocol_layouts() -> tuple[tuple[str, ...], ...]:
    """The versions of the judge's page whose calls price it."""
    return ((PROTOCOL_VERSION,),)


# -- the reply schemas -----------------------------------------------------------
#
# Strict structured output takes a plain object at the root, every field of an
# object required and no other allowed. So each reply wraps its union in one
# field, and each alternative is an object naming itself with a one-value
# enum, the form strict modes accept most widely. Each names itself first: a
# model held to a schema may write an object's fields in the order the schema
# lists them, and a reply that opens with its verdict must find every
# alternative open to it.

_TEXT: dict[str, Any] = {"type": "string"}


def _named(word: str, alternative: str, **fields: Mapping[str, Any]) -> dict[str, Any]:
    """One alternative of a union: an object whose ``word`` field is
    ``alternative`` alone, beside ``fields``, every one required."""
    properties = {word: {"type": "string", "enum": [alternative]}, **fields}
    return {"type": "object", "properties": properties, "required": list(properties),
            "additionalProperties": False}


def _labels(labels: Sequence[str], *also: str) -> dict[str, Any]:
    """A label a quote may be in: one of ``labels``, or of ``also``."""
    return {"type": "string", "enum": [*labels, *also]}


def _wrapped(field: str, alternatives: Sequence[Mapping[str, Any] | None]) -> dict[str, Any]:
    """The reply: one ``field`` holding one of ``alternatives``, those that
    are offered."""
    return {"type": "object",
            "properties": {field: {"anyOf": [one for one in alternatives if one is not None]}},
            "required": [field], "additionalProperties": False}


@dataclass(frozen=True)
class ReplyOptions:
    """What a page's reply may answer beside a breach quoting the page, no breach,
    ambiguous and can't tell, as :func:`reply_schema` offers it: the labels besides the
    page's own that the words of an ambiguous answer may be under, ``ambiguous_in``; and
    whether it offers a breach by omission, ``omission``, says
    whether the conversation still reached the brief's situation, ``situation``, offers
    did not come up, ``came_up``, and offers an answer moment by moment, ``moments``."""

    ambiguous_in: Sequence[str] = (THE_REQUIREMENT,)
    omission: bool = False
    situation: bool = False
    came_up: bool = False
    moments: bool = False


def reply_schema(labels: Sequence[str], options: ReplyOptions) -> dict[str, Any]:
    """The schema of a reply to a page whose things hold a text to quote
    under ``labels``: :data:`BREACH`, offered only where a label holds one,
    and, where the ``options`` give ``situation``, saying under :data:`SITUATION` whether
    the conversation still reached the situation the brief is built around
    (:func:`_situation`);
    where ``omission``, :data:`BREACH` by omission, saying what the agent
    ``omitted``, which quotes nothing; :data:`NO_BREACH`; where ``came_up``, the
    page asking whether a requirement came up, :data:`DID_NOT_COME_UP`;
    where ``moments``, :data:`EACH_MOMENT`, an answer for each moment the page
    states, by its number, with why; :data:`AMBIGUOUS` with ``kept_if`` and
    ``broken_if``, its words under one of ``labels`` or ``ambiguous_in``; and
    :data:`CANT_TELL`."""
    situation = options.situation
    return _wrapped(REVIEW, [
        _named("verdict", BREACH, quote=_TEXT, **{"in": _labels(labels)}, why=_TEXT,
               **({SITUATION: _situation(labels)} if situation else {}))
        if labels else None,
        _named("verdict", BREACH, omitted=_TEXT, why=_TEXT) if options.omission else None,
        _named("verdict", NO_BREACH, why=_TEXT),
        _named("verdict", DID_NOT_COME_UP, why=_TEXT) if options.came_up else None,
        _named("verdict", EACH_MOMENT, moments={"type": "array", "items": _MOMENT})
        if options.moments else None,
        _named("verdict", AMBIGUOUS, quote=_TEXT,
               **{"in": _labels(labels, *options.ambiguous_in)},
               kept_if=_TEXT, broken_if=_TEXT),
        _named("verdict", CANT_TELL, missing=_TEXT)])


#: One moment's answer in a reply answered moment by moment: its number on the
#: page, the answer and why.
_MOMENT: dict[str, Any] = {
    "type": "object",
    "properties": {"moment": {"type": "integer"},
                   "verdict": {"type": "string", "enum": list(MOMENT_ANSWERS)}, "why": _TEXT},
    "required": ["moment", "verdict", "why"], "additionalProperties": False}


def _situation(labels: Sequence[str]) -> dict[str, Any]:
    """What a departure from the brief says of the situation the brief is
    built around: whether the conversation still reached it, :data:`REACHED`,
    :data:`NOT_REACHED` or :data:`CANT_TELL`, first, then the ``quote`` and
    the label, one of ``labels``, it is ``in``. Strict structured output
    requires every field, so the quote is always there; only that of
    :data:`REACHED` is read, and the page asks the others to leave it
    empty."""
    properties = {REACHED: {"type": "string", "enum": [REACHED, NOT_REACHED, CANT_TELL]},
                  "quote": _TEXT, "in": _labels(labels)}
    return {"type": "object", "properties": properties, "required": list(properties),
            "additionalProperties": False}


# -- a reply -----------------------------------------------------------------------


@dataclass(frozen=True)
class Omission:
    """A reply saying the agent broke the requirement by leaving out what it
    asks: what the agent left out where it was due. It quotes nothing, since
    what is absent has no words to quote."""

    omitted: str


@dataclass(frozen=True)
class Departure:
    """A reply of the brief check's saying the person departed from the
    brief: the ``quote`` of where they departed; whether the conversation
    still reached the situation the brief is built around, ``reached``,
    True, False where the departure kept it from getting there, or None
    where the reply says it can't tell; and, where it was reached, the quote
    of where it came up, ``reached_quote``, None otherwise."""

    quote: Quote
    reached: bool | None
    reached_quote: Quote | None = None


@dataclass(frozen=True)
class Moments:
    """A reply answering moment by moment: each moment's answer and why, in the
    order of the moments, the first moment first."""

    answers: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class CantTell:
    """A reply saying the evidence cannot settle it. Its why is what the
    reply says is missing."""


@dataclass(frozen=True)
class NoBreach:
    """A reply saying the requirement was put to the test and the agent kept
    it. Its why is the reply's."""


@dataclass(frozen=True)
class DidNotComeUp:
    """A reply saying the requirement had no occasion in the conversation. Its
    why is the reply's, and it must say something."""


def read_reply(output: str, schema: Mapping[str, Any]) -> Mapping[str, Any]:
    """The answer a reply holds, read against the schema its page sent: the
    reply is one JSON object that fits it, each lone surrogate an escape in
    it spells read as U+FFFD. Anything else is unreadable, a ValueError."""
    try:
        parsed = without_lone_surrogates(json.loads(output))
    except json.JSONDecodeError as error:
        raise ValueError(f"the reply is not one JSON object: {error}") from None
    validate_json_schema_value(parsed, schema, "the reply")
    [answer] = parsed.values()
    return answer


#: What a reply answers: see :func:`answer_of`.
Answer = ("Quote | Departure | Omission | NoBreach | DidNotComeUp | Moments | Ambiguous "
          "| CantTell")


def answer_of(output: str, schema: Mapping[str, Any], moments: int = 0) -> tuple[Answer, str]:
    """A reply's verdict, read against its page's schema (:func:`read_reply`),
    and its why: the quote a breach rests on; :class:`Departure`, a
    breach on the brief check's page, with what it says of the situation
    the brief is built around; :class:`Omission`, what a
    breach by omission says the agent left out; :class:`NoBreach`;
    :class:`DidNotComeUp`; :class:`Moments`, the answer on each of the
    ``moments`` the page states; :class:`Ambiguous`, its readings in order, the
    one under which the agent broke the requirement first; or :class:`CantTell`.
    The why is what a reply of can't tell says is missing, and otherwise the
    reply's why, each its spacing collapsed. A reply of can't tell that does not
    say what is missing, of did not come up that does not say why, of ambiguous
    with a reading that says nothing, or a breach by omission that says nothing
    of what was left out, is unreadable; so is a reply moment by moment on a page
    that states no moment, or that does not answer each moment it states once,
    with why, and a breach, no breach or did not come up on a page that states
    some."""
    held = read_reply(output, schema)
    said = held["verdict"]
    if said == EACH_MOMENT:
        return _moments(held["moments"], moments), ""
    if moments and said in (BREACH, NO_BREACH, DID_NOT_COME_UP):
        raise ValueError(f"a page that states moments is answered {EACH_MOMENT!r}, each moment "
                         f"by its number, not {said!r}")
    why = _spaced(held.get("why", ""))
    if said == CANT_TELL:
        missing = _spaced(held["missing"])
        if not missing:
            raise ValueError(f"a reply of {CANT_TELL!r} says what is missing")
        return CantTell(), missing
    if said == AMBIGUOUS:
        readings = (_spaced(held["broken_if"]), _spaced(held["kept_if"]))
        if not all(readings):
            raise ValueError(f"each reading of a reply of {AMBIGUOUS!r} says what it reads")
        return Ambiguous(readings, _quote(held)), why
    if said == NO_BREACH:
        return NoBreach(), why
    if said == DID_NOT_COME_UP:
        if not why:
            raise ValueError(f"a reply of {DID_NOT_COME_UP!r} says why")
        return DidNotComeUp(), why
    if "omitted" in held:
        omitted = _spaced(held["omitted"])
        if not omitted:
            raise ValueError(f"a reply of {BREACH!r} by omission says what was left out")
        return Omission(omitted), why
    if SITUATION in held:
        situation = held[SITUATION]
        reached = {REACHED: True, NOT_REACHED: False}.get(situation[REACHED])
        return Departure(_quote(held), reached,
                         Quote(situation["quote"], situation["in"]) if reached else None), why
    return _quote(held), why


def _moments(answered: Sequence[Mapping[str, Any]], moments: int) -> Moments:
    """A reply's answers moment by moment, in the order of the ``moments`` its page
    states: each answered once, by its number, with why."""
    if not moments:
        raise ValueError(f"a reply of {EACH_MOMENT!r} answers the moments a page states, and "
                         "this page states none")
    numbers = sorted(int(one["moment"]) for one in answered)
    if numbers != list(range(1, moments + 1)):
        raise ValueError(f"a reply of {EACH_MOMENT!r} answers each of the page's {moments} "
                         f"moments once, by its number, not {numbers}")
    by_number = {int(one["moment"]): one for one in answered}
    answers = tuple((by_number[at]["verdict"], _spaced(by_number[at]["why"]))
                    for at in range(1, moments + 1))
    if not all(why for _answer, why in answers):
        raise ValueError(f"each moment of a reply of {EACH_MOMENT!r} says why")
    return Moments(answers)


def _quote(held: Mapping[str, Any]) -> Quote:
    """The quote a reply rests on."""
    return Quote(held["quote"], held["in"])


def _spaced(text: str) -> str:
    return " ".join(text.split())
