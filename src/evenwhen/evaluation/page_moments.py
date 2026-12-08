"""The moments a requirement's code measured and left to the model, as a page
states them (:func:`stated_moment`), each event as the conversation shows it.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from evenwhen.authoring.conversation import Conversation, Message, Response, named
from evenwhen.authoring.reply import AGENT_SENDER, SIMULATED_USER_SENDER
from evenwhen.authoring.values import plain
from evenwhen.evaluation.page_conversation import call_shown, happening, transcript_shown, wrote
from evenwhen.evaluation.page_text import capitalised, ends_a_sentence
from evenwhen.package.spoken import clock

#: What the page says first of the moments its requirement's code handed on, under
#: their label, and how it heads each.
MOMENTS_FOUND = ("The requirement's code measured these moments in the conversation, and your "
                 "answer is about them: answer for each by its number.")

MOMENT_HEADING = "Moment {number}:"


def stated_moment(number: int, found: str, events: Sequence[tuple[str, Mapping[str, Any]]]
                  ) -> tuple[str, dict[str, Any]]:
    """A moment as the page states it and as a flag on it keeps it: under its heading,
    numbered ``number``, what the code ``found``, a sentence, then each of ``events``,
    ``(as the conversation shows it, as a flag keeps it)``, in the order the code gave
    them; and ``{"moment", "found", "events"}``, each event as the engine holds it
    (:func:`events_of`)."""
    said = " ".join(found.split())
    if said and not ends_a_sentence(said):
        said = f"{said}."
    heading = MOMENT_HEADING.format(number=number)
    lines = [f"{heading} {capitalised(said)}" if said else heading, *(one for one, _ in events)]
    return "\n".join(lines), {"moment": number, "found": " ".join(found.split()),
                              "events": [dict(record) for _, record in events]}


def events_of(conversation: Conversation, names: tuple[str, str],
               speech: Mapping[str, Any] | None) -> dict[str, tuple[str, dict[str, Any]]]:
    """Each event of the conversation, by the name a check's record gives it, as a moment
    states it and as a flag on it keeps it: a message or a response under who wrote or said
    it to whom and, on a call, when, with its words, without its calls, and as ``{"event",
    "said_by", "words"}``, with ``started`` and ``ended`` on a call; a call as its line,
    on a call after when it was made, and as ``{"event", "said_by", "tool", "arguments"}``
    with what it returned, ``result``, or the ``error`` it reported, and ``at`` on a call."""
    agent = names[0]
    shown = (transcript_shown(conversation, names, speech, {})[2] if speech is not None
             else {named(one): (wrote(names[1], agent, one.text) if isinstance(one, Message)
                                else wrote(agent, names[1], one.text))
                   for one in conversation})
    held: dict[str, tuple[str, dict[str, Any]]] = {}
    for one in conversation:
        said_by = AGENT_SENDER if isinstance(one, Response) else SIMULATED_USER_SENDER
        timed = ({"started": one.started, "ended": one.ended} if one.started is not None
                 else {})
        held[named(one)] = (shown.get(named(one)) or happening(one, names),
                            {"event": named(one), "said_by": said_by, "words": one.text,
                             **timed})
        for call in one.calls if isinstance(one, Response) else ():
            line = call_shown(call, agent)
            held[named(call)] = (line if call.at is None else f"At {clock(call.at)}: {line}",
                                 {"event": named(call), "said_by": AGENT_SENDER,
                                  "tool": call.name, "arguments": plain(call.arguments),
                                  **({"error": " ".join(call.error.split())} if call.error
                                     else {"result": plain(call.result)}),
                                  **({"at": call.at} if call.at is not None else {})})
    return held
