"""Where in a conversation the standards' rules apply: the parts of the
conversation their code reaches a check or ``judge()`` on, read with the
words a package's requirements read it with (`evenwhen/authoring/`).

A spoken conversation's utterances are its messages and responses with timing,
in the order they began; a text conversation has none, so a rule that reads
them applies to no text conversation. What these read to find where a rule
applies is not kept with a check: a check keeps what the rule's own code
reads, the timing it compares.
"""
from __future__ import annotations

from itertools import pairwise

from evenwhen.authoring import conversation
from evenwhen.authoring.conversation import Message, Response
from evenwhen.authoring.reading import unrecorded


def said_anything() -> bool:
    """Whether the agent said anything in the conversation."""
    with unrecorded():
        return any(response.text for response in conversation.responses)


def utterances() -> list[Message | Response]:
    """Each utterance of a spoken conversation, the person's and the agent's, in
    the order they began; none on a text conversation."""
    with unrecorded():
        return [one for one in conversation if one.started is not None]


def spoke() -> list[Response]:
    """Each utterance of the agent's, in the order they began."""
    return [one for one in utterances() if isinstance(one, Response)]


def answers() -> list[Response]:
    """Each utterance of the agent's that comes next after one of the
    person's."""
    said = utterances()
    return [after for before, after in pairwise(said)
            if isinstance(before, Message) and isinstance(after, Response)]


def unanswered(within: float) -> list[Message]:
    """Each utterance of the person's that nothing of the agent's follows
    within ``within`` seconds of its end: one the person's own next words
    follow after more than that, or, as the call's last, one the call went
    on in silence after for more than that. One the person follows within
    it is part of their turn, and one the agent speaks on after, as an
    acknowledgement under its answer, left the floor with the agent."""
    said = utterances()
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

