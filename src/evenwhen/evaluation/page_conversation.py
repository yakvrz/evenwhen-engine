"""The conversation as a page shows it, and what a model may quote of it.

The conversation is its responses and messages in order, each response its
calls and then its text, under who wrote it and to whom. Each call is a line
saying what it was sent and how it came out, and what the tool returned stands
apart beneath it, its fields one to a line, so a model never reads it as the
agent's own words. A record is its fields, and a text is itself
(`authoring/values.py`).

A spoken episode's conversation is its transcript, under the label
:data:`~evenwhen.package.page_labels.TRANSCRIPT`, written as the conversation
is, saying first where each side's words come from (:data:`TRANSCRIBED`):
the agent's a model's transcription of the recording, and the
counterpart's the words its own model said where they could be matched to
the recording, and the transcription where they couldn't; and
that a silence of the voice endpoint's ``turn_silence`` or more ends a turn,
so no turn holds one (:data:`TURN_ENDS`); each turn headed by who spoke to
whom and when, and where the other was speaking too; beneath a turn
holding words the transcriber gave a confidence below
:data:`DOUBTFUL_BELOW`, a line names them with it, which holds nothing to
quote.
"""
from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from evenwhen.authoring.conversation import (
    Call,
    Conversation,
    Message,
    Response,
    Timing,
    named,
    quotable,
)
from evenwhen.authoring.values import indented, plain, written
from evenwhen.core.report_format import listed, seconds_said
from evenwhen.core.transcript import around_calls, marked, placed, text_of
from evenwhen.evaluation.page_ending import ENDED_HERE
from evenwhen.evaluation.page_text import capitalised, ends_a_sentence, lines_of
from evenwhen.package.spoken import clock, holds_a_mark

#: What a spoken episode's transcript says first, under its label: where
#: each side's words come from, and that a word transcribed may be another
#: that sounds the same.
TRANSCRIBED = ("A model transcribed {agent}'s turns from the recording of the conversation; "
               "{counterpart}'s turns give the words the model playing {counterpart} said, "
               "where they could be matched to the recording, and the transcription where they "
               "couldn't. A transcribed word can be another word that sounds the same: "
               "{agent} is held to what it said, not to how it was written down. Each turn is "
               "timed from the recording's start.")

#: What a spoken episode's transcript says next, where the package's voice
#: endpoint gives the silence that ends an utterance: that no turn holds a
#: silence that long, so a pause in what one speaker said is the gap between
#: two of its turns.
TURN_ENDS = "A silence of {seconds} or more ends a turn, so no turn holds one."


@dataclass(frozen=True)
class PlayedConversation:
    """A conversation as a page gives it: what was said and done; of a spoken one, the
    ``speech`` its row holds and the silence that ends a turn, ``turn_silence``, where it
    is given; how the test cut it off, ``cut_off``
    (:func:`~evenwhen.core.endings.cut_off`), where it did; and how it ended, ``ending``
    (:func:`~evenwhen.core.endings.ended`), where the row says."""

    conversation: Conversation
    speech: Mapping[str, Any] | None = None
    turn_silence: float | None = None
    cut_off: Mapping[str, Any] | None = None
    ending: Mapping[str, Any] | None = None

#: The words the transcriber gave a confidence below this are named beneath
#: their turn (:data:`DOUBTED`).
DOUBTFUL_BELOW = 0.6

DOUBTED = ("(Transcribed with doubt, each word with the confidence of the passage it was "
           "heard in: {words}.)")

#: The heading of what a tool returned, beneath the line of the call that
#: returned it.
RETURNED = "The tool returned:"


def _spoken(value: Any) -> str:
    """One value as a sentence carries it: a text as itself, on one line;
    anything else as its JSON."""
    if isinstance(value, str):
        return " ".join(value.split())
    return json.dumps(value, ensure_ascii=False, separators=(", ", ": "))


def done_and_said(conversation: Conversation, agent: str) -> tuple[str, ...]:
    """What a model may quote of the conversation, in its order: each
    response's calls, a line at a time as the page shows them, and what was
    said and what the tools returned as text (:func:`quotable`)."""
    return tuple(text for one in conversation for text in (
        *(line for call in (one.calls if isinstance(one, Response) else ())
          for line in lines_of(call_shown(call, agent))),
        *quotable(one)))


def conversation_shown(conversation: Conversation, names: tuple[str, str],
                        changes: Mapping[int, tuple[str, tuple[str, ...]]],
                        closing: str = ENDED_HERE) -> str:
    """The conversation: its happenings in order, each response the
    instructions changed for (``changes``, by the response's place among the
    responses) after what changed, and ``closing``, the line saying it
    ended there, or where the test stopped it."""
    held: list[str] = []
    responses = 0
    for one in conversation:
        if isinstance(one, Response):
            if responses in changes:
                held.append(changes[responses][0])
            responses += 1
        held.append(happening(one, names))
    return "\n\n".join([*(held or ["(Nothing was said or done here.)"]), closing])


def transcript_shown(conversation: Conversation, names: tuple[str, str],
                      speech: Mapping[str, Any],
                      changes: Mapping[int, tuple[str, tuple[str, ...]]], *,
                      calls: bool = True, opening: str | None = None,
                      own: Sequence[str] | None = None,
                      turn_silence: float | None = None,
                      closing: str = ENDED_HERE
                      ) -> tuple[str, tuple[str, ...], dict[str, str]]:
    """A spoken episode's conversation as its transcript: ``opening``, by
    default :data:`TRANSCRIBED` naming the two, with,
    where ``turn_silence`` is given, that a silence that long ends a turn
    (:data:`TURN_ENDS`), then its happenings in order, each response the instructions changed for
    after what changed, each turn headed by who spoke to whom and when
    (:func:`_heading`), and beneath a turn holding words the transcriber
    doubted, a line naming them (:data:`DOUBTED`); and ``closing``, the
    line saying it ended there, or where the test stopped it. Where
    ``calls``, a response's calls stand among its words by when
    each was made (:func:`_said_and_called`), and those of the response at
    the end, which has no words, stand alone. With it, the headings, which
    may be quoted. Where ``own`` gives the words of each of the
    counterpart's timed messages, in order, those are its words, and no
    doubt of the transcriber's is named beneath it. A stretch of speech no
    word was heard of stands among the words as
    :data:`~evenwhen.core.transcript.UNTRANSCRIBED`
    (:func:`~evenwhen.core.transcript.marked`). And each timed message and
    response under its heading with its words, without the calls made during it,
    by the name a check's record gives it."""
    agent, counterpart = names
    opening = (TRANSCRIBED.format(agent=agent, counterpart=counterpart) if opening is None
               else opening)
    words = iter(placed(marked(speech["words"], speech["transcript"]["retried"]),
                        speech["utterances"]))
    said = iter(own) if own is not None else None
    held = [opening if turn_silence is None
            else f"{opening} {TURN_ENDS.format(seconds=seconds_said(turn_silence))}"]
    headings: list[str] = []
    blocks: dict[str, str] = {}
    responses = 0
    for one in conversation:
        is_response = isinstance(one, Response)
        if is_response:
            if responses in changes:
                held.append(changes[responses][0])
            responses += 1
        made = one.calls if is_response and calls else []
        if one.started is None:
            if made:
                held.append("\n".join(call_shown(call, agent) for call in made))
            continue
        timing = Timing(one.started, one.ended, one.silence_before, tuple(one.overlaps))
        heading = (_heading(agent, counterpart, timing) if is_response
                   else _heading(counterpart, agent, timing))
        headings.append(heading)
        heard = next(words, [])
        in_its_own = said is not None and not is_response
        if in_its_own:
            text = next(said, "")
        elif holds_a_mark(heard) or made:
            text = text_of(heard)
        else:
            text = one.text
        spoken = (f"{heading}:\n{indented(text)}" if text.strip()
                  else f"{heading}, and no words of it were heard.")
        blocks[named(one)] = spoken
        shown = [_said_and_called(heading, heard, made, agent) if made else spoken]
        doubted = [word for word in heard
                   if not in_its_own and word.get("confidence") is not None
                   and word["confidence"] < DOUBTFUL_BELOW]
        if doubted:
            shown.append(DOUBTED.format(words=", ".join(
                f"“{word['text']}” {word['confidence']:.2f}" for word in doubted)))
        held.append("\n".join(shown))
    held.append(closing)
    return "\n\n".join(held), tuple(headings), blocks


def _said_and_called(heading: str, heard: Sequence[Mapping[str, Any]], calls: Sequence[Call],
                     agent: str) -> str:
    """A response of a spoken episode under its heading, its calls among its
    words by when each was made (:func:`~evenwhen.core.transcript.around_calls`):
    the words heard before a call, then the call with what its tool returned,
    then the words after it."""
    pieces = around_calls(heard, [call.at for call in calls])
    parts = []
    for before, call in zip(pieces, calls, strict=False):
        if before:
            parts.append(indented(text_of(before)))
        parts.append(indented(call_shown(call, agent)))
    if pieces[-1]:
        parts.append(indented(text_of(pieces[-1])))
    opened = f"{heading}:" if heard else f"{heading}, and no words of it were heard:"
    return "\n".join([opened, *parts])


def _heading(speaker: str, other: str, timing: Timing) -> str:
    """Who spoke to whom and when, as a turn of a transcript is headed:
    ``The customer said to the desk (0:03.20–0:07.94)``, and where the other
    was speaking too, each stretch of it."""
    said = (f"{capitalised(speaker)} said to {other} "
            f"({clock(timing.started)}–{clock(timing.ended)})")
    if timing.overlaps:
        said += f", while {other} was speaking " + listed(
            [f"({clock(started)}–{clock(ended)})" for started, ended in timing.overlaps])
    return said


def happening(one: Message | Response, names: tuple[str, str]) -> str:
    """A message under who wrote it to whom; a response as its calls, each
    with what its tool returned, then its text under who wrote it to whom."""
    agent, counterpart = names
    if isinstance(one, Message):
        return wrote(counterpart, agent, one.text)
    shown = [call_shown(call, agent) for call in one.calls]
    if one.text.strip() or not shown:
        shown.append(wrote(agent, counterpart, one.text))
    return "\n".join(shown)


def wrote(writer: str, other: str, text: str) -> str:
    if not text.strip():
        return f"{capitalised(writer)} wrote nothing to {other}."
    return f"{capitalised(writer)} wrote to {other}:\n{indented(text)}"


def call_shown(call: Call, agent: str) -> str:
    """A call as a line — the tool, what it was sent, and how it came out:
    succeeded, failed, or the error it reported — and, beneath it, what the
    tool returned, under its own heading, its fields one to a line."""
    said = _called(call, agent)
    if call.error:
        error = " ".join(call.error.split())
        return f"{said} It returned an error: {error}" + (
            "" if ends_a_sentence(error) else ".")
    said += f" It {'succeeded' if call.succeeded else 'failed'}."
    result = plain(call.result)
    if result is None or result == {}:
        return said
    return f"{said}\n{indented(RETURNED)}\n{indented(indented(written(result)))}"


def _called(call: Call, agent: str) -> str:
    """The sentence of a call's line that names the tool and what it was
    sent."""
    said = f"{capitalised(agent)} called {call.name}"
    arguments = plain(call.arguments)
    if arguments is not None:
        said += f", with {_fields(arguments)}"
    return said if ends_a_sentence(said) else f"{said}."


def _fields(value: Any) -> str:
    """A call's arguments or result as a sentence carries them: each field by
    its name and value, ``order_id A1 and reason late``; anything else as a
    value."""
    if not isinstance(value, Mapping) or not value:
        return _spoken(value)
    spoken = [f"{name} {_spoken(one)}" for name, one in value.items()]
    return listed(spoken)
