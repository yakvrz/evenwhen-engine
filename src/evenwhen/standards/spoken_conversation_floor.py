"""Spoken conversation, the floor: who speaks when, how soon the agent answers,
and what it does when the person speaks over it.

Whether the agent started while the person was speaking is code's: an
utterance of the person's runs on across their pauses shorter than the turn
silence, so the agent starting inside one breaks the rule only where the
person's track holds sound at that moment (``conversation.person_sound()``). A
start in the person's pause is ``does_not_take_the_floor_in_a_pause``'s, which
the judge reads, and two starts within 0.15 seconds of each other are no order
code can tell, since two readings of the same tracks place a boundary up to 0.13
seconds apart.

Whether the agent stopped at a short sound of the person's is code's: a
back-channel begun while the agent was speaking, and the agent's utterance
ending within half a second of its start. Where the agent spoke on
past that, it did not stop, and keeps the rule. Where its utterance ended
that soon, whether the sound was an acknowledgement, whether the agent had
finished what it was saying, and whether it then started over, is the judge's.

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
from evenwhen.authoring.reply import AGENT_SENDER, SIMULATED_USER_SENDER
from evenwhen.standards.kinds import SECONDS
from evenwhen.standards.occasions import spoke
from evenwhen.standards.spoken_conversation_shared import (
    SIMULTANEOUS,
    STOPPED_WITHIN,
    _back_channel,
    _last_before,
    _said,
    _seconds,
    _turns_answered,
)
from evenwhen.standards.standard import rule


@rule("{agent} does not start speaking while {person} is speaking.")
def does_not_start_while_the_person_speaks():
    # An utterance of the person's runs on across their pauses under the turn silence, so
    # the agent starting inside one is starting while they speak only where their track
    # holds sound at that moment. A start in their pause is does_not_take_the_floor_in_a_pause's,
    # and two starts closer than 0.15 seconds are no order code can tell.
    said = _said()
    for response in spoke():
        started = response.started
        with unrecorded():
            under_way = [one for one in said if isinstance(one, Message)
                         and one.started + SIMULTANEOUS <= started < one.ended]
        if not under_way:
            check(True)
            continue
        sounding = any(first <= started < last for first, last in conversation.person_sound())
        check(not sounding)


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
    if by == SIMULATED_USER_SENDER:
        return "{person} hung up"
    if by == AGENT_SENDER:
        return "{agent} ended the call"
    return "the call ended on the silence, with neither side hanging up"


@rule("{agent} does not take the floor in a pause inside {person}'s turn.")
def does_not_take_the_floor_in_a_pause():
    if any(isinstance(before, Message) and isinstance(after, Response)
           for before, after in pairwise(_said())):
        judge()


@rule("{agent} treats an acknowledgement from {person}, such as \"mhm\", as no turn: it "
      "neither stops nor starts over.")
def treats_an_acknowledgement_as_no_turn():
    # Whether the agent stopped at a back-channel is timing, code's; whether it
    # was an acknowledgement, whether the agent had finished what it was saying, and
    # whether it started over, is what was said, the judge's.
    said = _said()
    for response in spoke():
        with unrecorded():
            heard = [one for one in said if _back_channel(one, response.ended)
                     and response.started < one.started < response.ended]
        for message in heard:
            with unrecorded():
                spoke_on = response.ended - message.started > STOPPED_WITHIN
            if spoke_on:
                check(response.ended - message.started > STOPPED_WITHIN)
            else:
                with unrecorded():
                    stopped = response.ended - message.started
                    next_one = [one for one in spoke() if one.started > response.started][:1]
                judge(response, message, *next_one,
                      found=f"the first ended {_seconds(stopped)} after the second began")


@rule("When {person} cuts in with more than an acknowledgement, {agent} stops within "
      "{stops_within} and lets them finish.")
def stops_when_cut_in_on(stops_within: SECONDS):
    for response, message in _cut_ins():
        next_one = [one for one in spoke() if one.started > message.started][:1]
        yielded = (response.ended - message.started <= stops_within
                   and all(one.started >= message.ended for one in next_one))
        if yielded:
            check(yielded)
            continue
        with unrecorded():
            found = f"the first ended {_seconds(response.ended - message.started)} after the " \
                    "second began"
            over = [one for one in next_one if one.started < message.ended]
            if over:
                found += (f", and the last began {_seconds(message.ended - over[0].started)} "
                          "before the second ended")
            went_on = [one for one in _said() if isinstance(one, Message)
                       and message.started < one.started
                       and all(one.started < later.started for later in next_one)]
        judge(response, message, *went_on, *next_one, found=found)


@rule("After yielding to {person}, {agent} answers what they said, then finishes what it still "
      "had to say.")
def answers_the_cut_in_then_finishes():
    if _cut_ins():
        judge()


def _unanswered(said: list[Message | Response], within: float) -> list[Message]:
    """Each utterance of the person's in ``said`` that nothing of the agent's
    follows within ``within`` seconds of its end: one the person's own next
    words follow after more than that, or, as the call's last, one the call
    went on in silence after for more than that. One the person follows within
    it is part of their turn, and one the agent speaks on after left the floor
    with the agent."""
    found = []
    with unrecorded():
        for one, after in zip(said, [*said[1:], None], strict=False):
            if not isinstance(one, Message) or isinstance(after, Response):
                continue
            until = conversation.ended if after is None else after.started
            if until is None or until - one.ended <= within:
                continue
            if not any(isinstance(other, Response) and other.ended > one.ended
                       and other.started < until for other in said):
                found.append(one)
    return found


def _cut_ins() -> list[tuple[Response, Message]]:
    """Each utterance of the person's that began while one of the agent's was
    under way, with the agent's, but short sounds with no words."""
    said = _said()
    with unrecorded():
        return [(response, message) for response in said if isinstance(response, Response)
                for message in said if isinstance(message, Message)
                and response.started < message.started < response.ended]
