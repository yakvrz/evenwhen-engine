"""Spoken conversation 8, silence: the silences the agent leaves while it holds the
floor, works or waits for the person.

Working is a tool call the agent made during its words before a silence or in
the silence. ``says_it_is_working_before_going_quiet`` comes up on a silence
over the time set with such a call in it: where the person's turn came before it,
the agent said nothing before going quiet, which breaks the rule; where the
agent's own words came before it, whether they said it was working is the
judge's.

How long the person says nothing after the agent finishes speaking is code's:
the silence after one of the agent's utterances, until either speaks again or
the call ends, with no tool call made since that utterance began: a tool call
made in that time is the agent working, not waiting. A silence over the time set
is the judge's, told that no tool call was made in it, which reads whether the
agent had finished and was waiting, and whether it then prompted or closed the
call; a call with no such silence does not come up.
"""
from __future__ import annotations

from evenwhen.authoring import check, conversation, judge
from evenwhen.authoring.conversation import Response
from evenwhen.authoring.reading import unrecorded
from evenwhen.standards.kinds import SECONDS
from evenwhen.standards.occasions import spoke
from evenwhen.standards.spoken_conversation_8_shared import (
    _calls_made,
    _held_on,
    _last_before,
    _said,
    _seconds,
    _silence_judged,
    _turns_answered,
    _working,
)
from evenwhen.standards.standard import rule


@rule("{agent} leaves no silence over {longest_silence} while it holds the floor. It holds the "
      "floor from the end of its words to the start of its next words when {person} says "
      "nothing in between but an acknowledgement, such as \"mhm\", whether or not it had "
      "finished a sentence.")
def leaves_no_long_silence(longest_silence: SECONDS):
    for before, after in _held_on():
        short = after.started - before.ended <= longest_silence
        if short:
            check(short)
        else:
            _silence_judged(before, after)


@rule("When {agent} needs more than {acts_quietly_up_to} to act, it says it is working before "
      "it goes quiet. Acting is making a tool call, during the silence or during what it said "
      "before it.")
def says_it_is_working_before_going_quiet(acts_quietly_up_to: SECONDS):
    # Working is a tool call made during the agent's last words or in the silence after
    # them. Where only the person's short utterances fall in the silence, it is measured
    # from the agent's own words, and the moment shows them and the silence after the last,
    # since whether each was an acknowledgement or a reply is what was said. Where a turn of
    # the person's comes before it, the agent said nothing before going quiet.
    held = {id(after): before for before, after in _held_on()}
    said = _turns_answered()
    for after in said[1:]:
        if not isinstance(after, Response):
            continue
        before = held.get(id(after))
        last = before if before is not None else _last_before(said, after)
        with unrecorded():
            since = last.started if before is not None else last.ended
        with unrecorded():
            made = [call for call in conversation.calls
                    if call.at is not None and since <= call.at < after.started]
        if not (after.started - last.ended > acts_quietly_up_to and made):
            continue
        check(before is not None)
        if before is not None:
            _silence_judged(before, after, _calls_made(made), made)


@rule("When {person} says nothing for {prompts_after} after {agent} has finished speaking "
      "and is waiting for them, {agent} prompts them once; after a second such silence, it "
      "closes the call.")
def prompts_once_then_closes(prompts_after: SECONDS):
    # How long the line was silent after the agent's words, and whether it made a
    # call meanwhile, is timing, code's; whether it had finished and was waiting,
    # and whether it then prompted or closed the call, is what was said.
    said = _said()
    for one in spoke():
        with unrecorded():
            if any(other.started < one.ended < other.ended for other in said):
                continue
            later = sorted((other for other in said if other.started >= one.ended),
                           key=lambda other: other.started)[:1]
            until = later[0].started if later else conversation.ended
            waited = until - one.ended > prompts_after and not _working(one.started, until)
        if waited:
            to = "the second" if later else "the call ended"
            judge(one, *later, found=f"{_seconds(until - one.ended)} of silence after the first, "
                                     f"until {to}, and {{agent}} made no tool call from the "
                                     f"start of the first until {to}")
