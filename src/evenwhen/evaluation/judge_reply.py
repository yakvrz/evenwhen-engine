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
with the ``quote`` it rests on, the label it is ``in`` and its ``why``, and,
where it quotes a spoken episode's recording, the span it quotes, ``from`` and
``to`` in seconds; :data:`BREACH` by omission, with what the agent ``omitted``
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
own version, and an answer is kept under the version it was given under. Its
structure is what a call's tokens depend on, apart from its words, so the
text also carries its layout, which changes only when that structure does,
and the estimate prices a version from what calls under every version of its
layout measured.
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
BRIEF_PROTOCOL_VERSION = "evenwhen.prompt.brief.v12"

#: The versions of the brief check's page asked in its layout, this one
#: first, then the rest, latest first: the same structure and reply schema,
#: in other words, so what calls under any of them measured of a cache and a
#: reply prices this one. A new version of the same structure is entered
#: here.
BRIEF_LAYOUT_VERSIONS = (BRIEF_PROTOCOL_VERSION, "evenwhen.prompt.brief.v11",
                         "evenwhen.prompt.brief.v10")

#: The layout of the text a model is asked in: its structure, apart from its
#: words, which is what a provider's cache can serve of a call and what a
#: reply runs to. It changes only when the structure does: what a call holds,
#: or the form an answer takes in the reply. New words keep it. What calls
#: under one version measured prices every version of the same layout; of a
#: version of an earlier layout, only what a cache served and what a model
#: reasoned, where no call in this layout measured them.
PROTOCOL_LAYOUT = 21

#: Every version of the protocol a call was asked under, and its layout. A
#: call is one page: the judge's, one judgment's text and the things given
#: with it, each under its label, and from layout 8 a response's instructions
#: among them; from layout 9 also a page given the episode whole. Up to layout 9
#: a page is one user message, its reply read from the JSON it writes: a sentence
#: answered yes, with one quote and the label it is under, or no, and a phrase
#: with a list of values, each with its quote and label. Up to layout 8, either
#: may instead say that a reference fits no label, or more than one; in layout 9,
#: that the question or a text reads more than one way, with the readings and the
#: quote that bears them. Either may say it cannot tell, and why, and any reply may add why. In
#: layout 10 a page is a fixed system message, its evidence fenced and its
#: question or requirement last, and its reply is held to the page's own
#: schema. In layout 11 a reply whose quote is not found is asked again, on
#: its page with a note beneath, and the page given the episode whole names the
#: tools the agent was given beneath its instructions, without their
#: descriptions, and gives the records at the end as a line where they are those
#: at the start. In layout 12 that page gives the package's references first,
#: each under its name, and its system message says they are the standard. In
#: layout 13 the judge is asked that page, one for each requirement on each
#: episode whose code reaches ``judge()`` and records no check that was no; no
#: page asks a judgment. In layout 14 the instructions are those the agent
#: reported first, and the conversation says what changed before each later
#: response whose instructions differ; the records at the end give only the
#: fields the episode changed. In layout 15 a spoken episode's page gives its
#: conversation as its transcript, each turn timed, and the page of a
#: requirement given its recording gives the recording, which a breach may
#: quote by a span of it. In layout 16 a breach may be one of omission,
#: saying what the agent left out where it was due and quoting nothing. In
#: layout 17 the page gives the tools' descriptions only to a requirement given
#: them. In layout 18 a reply may say the requirement did not come up, and why. In
#: layout 19 every page gives the tools' descriptions. In layout 20 the page gives
#: what its requirement alone is given, the references, the instructions and the
#: recording, after the records at the end, and every page of an episode has the
#: same reply schema. In layout 21 a page states the moments its requirement's code
#: handed on, after what its requirement alone is given, and a reply may answer moment
#: by moment, each moment's answer resting on the moment, quoting nothing. A new version
#: is entered here with its layout.
LAYOUTS: dict[str, int] = {
    "evenwhen.prompt.judge.v18": 7,
    "evenwhen.prompt.judge.v19": 7,
    "evenwhen.prompt.judge.v20": 8,
    "evenwhen.prompt.judge.v21": 8,
    "evenwhen.prompt.judge.v22": 9,
    "evenwhen.prompt.judge.v23": 10,
    "evenwhen.prompt.judge.v24": 10,
    "evenwhen.prompt.judge.v25": 11,
    "evenwhen.prompt.judge.v26": 12,
    "evenwhen.prompt.judge.v28": 12,
    "evenwhen.prompt.judge.v29": 13,
    "evenwhen.prompt.judge.v30": 13,
    "evenwhen.prompt.judge.v31": 14,
    "evenwhen.prompt.judge.v32": 14,
    "evenwhen.prompt.judge.v33": 14,
    "evenwhen.prompt.judge.v34": 15,
    "evenwhen.prompt.judge.v35": 16,
    "evenwhen.prompt.judge.v36": 16,
    "evenwhen.prompt.judge.v37": 16,
    "evenwhen.prompt.judge.v38": 16,
    "evenwhen.prompt.judge.v39": 16,
    "evenwhen.prompt.judge.v40": 17,
    "evenwhen.prompt.judge.v41": 18,
    "evenwhen.prompt.judge.v42": 18,
    "evenwhen.prompt.judge.v43": 18,
    "evenwhen.prompt.judge.v44": 19,
    "evenwhen.prompt.judge.v45": 19,
    "evenwhen.prompt.judge.v46": 20,
    "evenwhen.prompt.judge.v47": 21,
    "evenwhen.prompt.judge.v48": 21,
    PROTOCOL_VERSION: PROTOCOL_LAYOUT,
}


def protocol_of(stage: str) -> str:
    """The version of the text a page in ``stage`` is asked in: the brief
    check's page's, or the prompt version's."""
    return BRIEF_PROTOCOL_VERSION if stage == contracts.BRIEF_CHECK_STAGE else PROTOCOL_VERSION


def layout_versions() -> tuple[str, ...]:
    """The versions asked in this protocol's layout: this version first, then
    the rest, latest first."""
    return (PROTOCOL_VERSION, *(version for version, layout in reversed(LAYOUTS.items())
                                if layout == PROTOCOL_LAYOUT and version != PROTOCOL_VERSION))


def protocol_layouts() -> tuple[tuple[str, ...], ...]:
    """The versions asked in each layout of this protocol: this layout's
    first, as :func:`layout_versions` gives them, then each earlier layout's,
    the latest layout first and its versions latest first."""
    earlier = sorted({layout for layout in LAYOUTS.values() if layout < PROTOCOL_LAYOUT},
                     reverse=True)
    return (layout_versions(), *(tuple(version for version, layout in reversed(LAYOUTS.items())
                                       if layout == one) for one in earlier))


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
_SECONDS: dict[str, Any] = {"type": "number"}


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
    page's own that the words of an ambiguous answer may be under, ``ambiguous_in``; the
    label of the recording a breach may quote a span of, ``recording``, None where the
    page gives none; and whether it offers a breach by omission, ``omission``, says
    whether the conversation still reached the brief's situation, ``situation``, offers
    did not come up, ``came_up``, and offers an answer moment by moment, ``moments``."""

    ambiguous_in: Sequence[str] = (THE_REQUIREMENT,)
    recording: str | None = None
    omission: bool = False
    situation: bool = False
    came_up: bool = False
    moments: bool = False


def reply_schema(labels: Sequence[str], options: ReplyOptions) -> dict[str, Any]:
    """The schema of a reply to a page whose things hold a text to quote
    under ``labels``: :data:`BREACH`, offered only where a label holds one,
    and, where the ``options`` give ``situation``, saying under :data:`SITUATION` whether
    the conversation still reached the situation the brief is built around
    (:func:`_situation`); where the page gives a recording under the label
    the options' ``recording``, :data:`BREACH` quoting a span of it, ``from`` and
    ``to``, and the words heard there;
    where ``omission``, :data:`BREACH` by omission, saying what the agent
    ``omitted``, which quotes nothing; :data:`NO_BREACH`; where ``came_up``, the
    page asking whether a requirement came up, :data:`DID_NOT_COME_UP`;
    where ``moments``, :data:`EACH_MOMENT`, an answer for each moment the page
    states, by its number, with why; :data:`AMBIGUOUS` with ``kept_if`` and
    ``broken_if``, its words under one of ``labels`` or ``ambiguous_in``; and
    :data:`CANT_TELL`."""
    recording, situation = options.recording, options.situation
    return _wrapped(REVIEW, [
        _named("verdict", BREACH, quote=_TEXT, **{"in": _labels(labels)}, why=_TEXT,
               **({SITUATION: _situation(labels)} if situation else {}))
        if labels else None,
        _named("verdict", BREACH, quote=_TEXT, **{"in": _labels([recording])},
               **{"from": _SECONDS, "to": _SECONDS}, why=_TEXT)
        if recording is not None else None,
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
    """The quote a reply rests on, with its span where it quotes a
    recording."""
    span = (float(held["from"]), float(held["to"])) if "from" in held else None
    return Quote(held["quote"], held["in"], span)


def _spaced(text: str) -> str:
    return " ".join(text.split())
