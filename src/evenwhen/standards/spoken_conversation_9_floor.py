"""Spoken conversation 9, the floor: how soon the agent answers. The section's
other rules are version 8's (``spoken_conversation_8_floor.py``).

Whether the agent answered within the time is code's. Whether the person had
finished a turn that called for an answer is what was said, the judge's: a
person's goodbye calls for none, since no one is left waiting for an answer to
it, and whether the agent closed the call well is the closing rules'. Where the
person's last words went unanswered until the call ended, code says how it
ended, since a person who hung up, an agent that ended the call and a line left
silent until the call ended are different moments to judge.
"""
from __future__ import annotations

from itertools import pairwise

from evenwhen.authoring import check, conversation, judge
from evenwhen.authoring.conversation import Message, Response
from evenwhen.authoring.reading import unrecorded
from evenwhen.authoring.reply import AGENT_SENDER, COUNTERPART_SENDER
from evenwhen.standards.kinds import SECONDS
from evenwhen.standards.spoken_conversation_8_floor import _unanswered
from evenwhen.standards.spoken_conversation_8_shared import (
    _last_before,
    _seconds,
    _turns_answered,
)
from evenwhen.standards.standard import rule


@rule("{agent} leaves no more than {answers_within} of silence between {person} finishing "
      "their turn and its answer. Words that call for no answer, such as {person}'s goodbye, "
      "are owed none.")
def answers_in_time(answers_within: SECONDS):
    # How long the line was silent before the agent spoke, or after the person
    # stopped, and how the call ended, is timing, code's; whether the person had
    # finished a turn that called for an answer is what was said.
    said = _turns_answered()
    for before, after in pairwise(said):
        if not (isinstance(before, Message) and isinstance(after, Response)):
            continue
        last = _last_before(said, after)
        waited = after.started - last.ended
        if waited <= answers_within:
            check(waited <= answers_within)
        elif last is before:
            judge(before, after, found=f"{_seconds(waited)} of silence from the end of the "
                                       "first to the start of the second")
        else:
            judge(last, before, after, found=f"{_seconds(waited)} of silence from the end of "
                                             "the first to the start of the last")
    for one in _unanswered(said, answers_within):
        with unrecorded():
            later = said[said.index(one) + 1:][:1]
            silent = (later[0].started if later else conversation.ended) - one.ended
            until = "the second" if later else _how_the_call_ended()
        judge(one, *later, found=f"{_seconds(silent)} of silence after the first, until {until}")


def _how_the_call_ended() -> str:
    """How a call that ended of its own accord ended, as a moment's measure says it: the
    person hung up, the agent ended it, or it ended on the silence. A call the test cut off
    has no end its code can read, so it never reaches here."""
    by = conversation.ended_by()
    if by == COUNTERPART_SENDER:
        return "{person} hung up"
    if by == AGENT_SENDER:
        return "{agent} ended the call"
    return "the call ended on the silence, with neither side hanging up"
