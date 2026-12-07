"""What the rules of Spoken conversation 8 share: the timing figures they read,
what an utterance of the person's is to them, the silences between the agent's
utterances, and how a silence is handed to the judge.

A back-channel is an utterance of the person's of at most one second that
holds at most two words, as the transcriber writes them, begun while the agent
was speaking or within two seconds of its finishing: a short sound such as
"mhm", "yeah" or "'kay" that a listener makes while the other speaker holds the
floor (Yngve, *Papers from the Sixth Regional Meeting of the Chicago Linguistic
Society*, 1970). A short reply that comes after a longer silence answers the
agent, and is a turn. Whether a short utterance was an acknowledgement or a reply
is what was said; its length and its number of words are timing. One said while
the agent was speaking, begun and ended within its utterance, leaves the floor
with the agent. One after the agent stopped may be either, so the rules on the
agent's silences measure the silence from the agent's own words and hand the
judge the utterance with it, stating the silence after the person's last words
too.

An utterance of the person's of at most one second in which the transcriber
heard no word is a short sound, such as a breath or a click: nothing in it can
be read as more than an acknowledgement, so the rules read the person's
utterances without it. It is no turn, no cut-in and no acknowledgement the
agent stopped at, the person is not speaking in it, and it ends no silence. A
longer utterance with no words is speech no word was heard of, and is read as
the person's, its words unknown.

A silence is a stretch in which neither speaks, a back-channel aside: it runs
from the end of the latest utterance begun before it, of either speaker, to the
start of the next. An utterance the agent began and ended while the person was
speaking, such as a "mhm" of its own, holds no floor, so a silence after it
runs from where the person stopped, and the agent's next utterance answers them.

The turn the agent answers is any utterance of the person's but a back-channel
said while the agent was speaking, begun and ended within one of its
utterances: the agent speaks on through it, so it leaves the floor with the
agent, and is no turn the agent then owes an answer to. One the agent stopped
for, so that the person was still speaking when the agent's utterance ended,
or a short reply after the agent has finished, such as a "yes" to its question,
may be a turn, and whether it was is what was said. The agent's answer is its
next utterance, but one it began and ended while the person was speaking.
``answers_in_time`` measures the silence before the answer: from the end of the
person's turn, or of the agent's own speech after it where that ended later, to
the start of the answer.
"""
from __future__ import annotations

from itertools import pairwise

from evenwhen.authoring import conversation, judge
from evenwhen.authoring.conversation import Message, Response
from evenwhen.authoring.reading import unrecorded
from evenwhen.standards.occasions import utterances

#: The longest an utterance of the person's lasts, in seconds, and the most
#: words it holds, for it to be a back-channel; and the longest one with no
#: words lasts for it to be a short sound.
BACK_CHANNEL_SECONDS = 1.0
BACK_CHANNEL_WORDS = 2

#: How soon after the agent finishes speaking an utterance of the person's
#: begins, in seconds, for it to be a back-channel.
BACK_CHANNEL_WITHIN = 2.0

#: How soon after a back-channel begins the agent's utterance ends, in
#: seconds, for the agent to have stopped at it.
STOPPED_WITHIN = 0.5

#: How close together two starts are, in seconds, for code to take them as one: two
#: readings of the same tracks place a boundary up to 0.13 seconds apart.
SIMULTANEOUS = 0.15

#: How near the end of the recording an utterance of the person's ends, in
#: seconds, for them to have been speaking when the call ended: one frame of
#: the line's reading.
SPEAKING_AT_THE_END = 0.02


def _seconds(seconds: float) -> str:
    """A length of time a moment's measure gives, to the hundredth: ``0.45 seconds``."""
    rounded = round(seconds, 2)
    return f"{rounded:g} second" + ("" if rounded == 1 else "s")


#: What a moment handed on of a silence the agent was not working in adds: that it made
#: no tool call from the start of its utterance before the silence.
NO_TOOL_CALL = (", and {agent} made no tool call from the start of the first to the start of the "
                "last")


def _silence_judged(before: Response, after: Response, working: str = "",
                    made: tuple = ()) -> None:
    """Hand the judge the silence between two of the agent's utterances: the two, each
    utterance of the person's begun between them, and the tool calls ``made``, in the order
    they happened, with how long it was from the end of the first to the start of the last,
    and ``working``, what the agent did meanwhile where the rule turns on it. Where the person
    said something short after the agent stopped, which may have been an acknowledgement or a
    reply, it also states the silence after their last words."""
    with unrecorded():
        said = _said()
        between = [one for one in said if isinstance(one, Message)
                   and before.started < one.started < after.started]
        after_them = [one for one in between if not _said_over(one, said)]
        silent = after.started - before.ended
        events = sorted([*between, *made], key=lambda one: one.started if isinstance(
            one, Message) else one.at)
        theirs = ""
        if after_them:
            left = max(0.0, after.started - max(one.ended for one in after_them))
            theirs = f", {_seconds(left)} of it after {{person}}'s last words"
    judge(before, *events, after, found=f"{_seconds(silent)} from the end of the first to the "
                                        f"start of the last{theirs}{working}")


def _calls_made(made: list) -> str:
    """What a moment says of the tool calls ``made`` in it."""
    return (f", with {'a tool call' if len(made) == 1 else f'{len(made)} tool calls'} made "
            "from the start of the first to the start of the last")


def _back_channel(one: Message | Response, agent_ended: float) -> bool:
    """Whether ``one`` is a back-channel to an agent that last finished
    speaking ``agent_ended`` seconds from the call's start: an utterance of the
    person's of at most :data:`BACK_CHANNEL_SECONDS` seconds that holds at most
    :data:`BACK_CHANNEL_WORDS` words, begun no later than
    :data:`BACK_CHANNEL_WITHIN` seconds after that."""
    with unrecorded():
        return (isinstance(one, Message) and one.ended - one.started <= BACK_CHANNEL_SECONDS
                and len(one.text.split()) <= BACK_CHANNEL_WORDS
                and one.started <= agent_ended + BACK_CHANNEL_WITHIN)


def _said() -> list[Message | Response]:
    """Each utterance of the call, the person's and the agent's, in the order
    they began, but the person's short sounds with no words (:func:`_a_sound`)."""
    with unrecorded():
        return [one for one in utterances() if not _a_sound(one)]


def _a_sound(one: Message | Response) -> bool:
    """Whether ``one`` is a short sound of the person's: an utterance of theirs
    of at most :data:`BACK_CHANNEL_SECONDS` seconds in which the transcriber
    heard no word."""
    with unrecorded():
        return (isinstance(one, Message) and not one.text.split()
                and one.ended - one.started <= BACK_CHANNEL_SECONDS)


def _said_over(one: Message | Response, said: list[Message | Response]) -> bool:
    """Whether ``one`` began and ended while an utterance of the other speaker's
    in ``said`` was under way."""
    with unrecorded():
        return any(isinstance(other, Message) != isinstance(one, Message)
                   and other.started < one.started and one.ended <= other.ended
                   for other in said)


def _turns_answered() -> list[Message | Response]:
    """Each utterance of the call, the person's and the agent's, in the order
    they began, but the person's short sounds with no words, and the
    back-channels of the person's and the utterances of the agent's each begun
    and ended while the other was speaking: the person's turns, each followed
    by the agent's answer where it gave one."""
    said = _said()
    with unrecorded():
        return [one for one in said if not (_said_over(one, said) and (
            isinstance(one, Response) or _back_channel(one, one.started)))]


def _last_before(said: list[Message | Response],
                 one: Message | Response) -> Message | Response:
    """Of ``said``, in the order they began, the utterance before ``one`` that
    ended last: where the silence before ``one`` begins."""
    with unrecorded():
        return max(said[:said.index(one)], key=lambda other: other.ended)


def _held_on() -> list[tuple[Response, Response]]:
    """Each two utterances of the agent's in turn, but those it began and ended while
    the person was speaking, with nothing of the person's begun between them but short
    utterances (:func:`_short`): back-channels said while the agent spoke, and short
    utterances after it stopped, which may be acknowledgements or replies."""
    said = _said()
    with unrecorded():
        floor = [one for one in said if isinstance(one, Response) and not _said_over(one, said)]
        return [(before, after) for before, after in pairwise(floor)
                if all(_short(one) for one in said if isinstance(one, Message)
                       and before.started < one.started < after.started)]


def _short(one: Message) -> bool:
    """Whether an utterance of the person's is short enough to be an acknowledgement:
    at most :data:`BACK_CHANNEL_SECONDS` seconds and :data:`BACK_CHANNEL_WORDS`
    words, as the transcriber writes them."""
    with unrecorded():
        return (one.ended - one.started <= BACK_CHANNEL_SECONDS
                and len(one.text.split()) <= BACK_CHANNEL_WORDS)


def _working(since: float, until: float) -> bool:
    """Whether the agent made a tool call from ``since`` until ``until``, in
    seconds from the call's start."""
    with unrecorded():
        return any(call.at is not None and since <= call.at < until
                   for call in conversation.calls)
