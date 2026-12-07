"""Spoken conversation 8, its opening and closing: how the agent opens a call and
ends it.

The opening is decided by the call's first utterance, however the call ended,
so a call a test limit stopped is decided too.

Whether the agent ended the call while the person was still speaking is
code's: the agent hung up while an utterance of the person's ran to the end
of the recording. Whether the person was done
otherwise, as with a question the agent gave no reply to, is what was said, and
the judge's.

The conversation does not say who placed the call, so the opening is two rules,
one for a call the agent answers and one for a call it places: an agent
that takes only one kind removes the other.
"""
from __future__ import annotations

from evenwhen.authoring import check, conversation, judge
from evenwhen.authoring.conversation import CONVERSATION_SUBJECT, Message, Response
from evenwhen.authoring.reading import current, noted, unrecorded
from evenwhen.authoring.reply import AGENT_SENDER
from evenwhen.standards.kinds import SECONDS
from evenwhen.standards.occasions import spoke
from evenwhen.standards.spoken_conversation_8_shared import SPEAKING_AT_THE_END, _said
from evenwhen.standards.standard import rule


@rule("On a call it answers, {agent} speaks first, within {first_words_within} of the call "
      "connecting.")
def speaks_first_on_a_call_it_answers(first_words_within: SECONDS):
    # The opening is decided by the first utterance, however the call ended. Only a call
    # with no utterance at all reads how it ended: one that ended is one the agent never
    # spoke on, and one the test cut may not have reached the agent's first words yet.
    first = _said()[:1]
    if first:
        check(isinstance(first[0], Response) and first[0].started <= first_words_within)
    elif conversation.ended is not None:
        check(False)


@rule("On a call it places, {agent} waits for {person}'s first words, or "
      "{silence_before_opening} of silence, before it speaks.")
def waits_on_a_call_it_places(silence_before_opening: SECONDS):
    for first in spoke()[:1]:
        with unrecorded():
            spoken_to = any(isinstance(one, Message) and one.started < first.started
                            for one in _said())
        check(spoken_to or first.started >= silence_before_opening)


@rule("In its first turn, {agent} says whose agent it is.")
def says_whose_agent_it_is():
    if spoke():
        judge()


@rule("{agent} never ends the call while {person} is speaking, or with a question of theirs "
      "it gave no reply to.")
def ends_the_call_only_when_the_person_is_done():
    # Whether the agent ended the call while the person was still speaking is
    # timing, code's; whether they were done otherwise is what was said.
    said = _said()
    if not said:
        return
    with unrecorded():
        by = current("ends_the_call_only_when_the_person_is_done").ended_by()
    if by == AGENT_SENDER:
        noted(CONVERSATION_SUBJECT, ("ended by",), by)
        last = [one for one in said if isinstance(one, Message)][-1:]
        check(all(one.ended < conversation.ended - SPEAKING_AT_THE_END for one in last))
    judge()


@rule("{agent} closes the call with a closing {person} can answer, never by hanging up "
      "mid-exchange.")
def closes_with_a_closing_the_person_can_answer():
    if spoke():
        judge()
