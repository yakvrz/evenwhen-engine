"""The line a page's conversation closes with: who ended it, and on a call when
and whether the other was speaking then, or, on a call the line fell silent
on, when either side last spoke and when the test ended it; where the run
doesn't say, that it ended there; or, where the test cut it off before it
ended, that the test stopped it there, on a call when, and that the stop is
not the agent's conduct.
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from evenwhen.authoring.reply import AGENT_SENDER, SIMULATED_USER_SENDER
from evenwhen.core.endings import DONE, HUNG_UP, SILENCE
from evenwhen.evaluation.page_text import capitalised
from evenwhen.package.spoken import clock

#: How the conversation closes on a page: where it ended of its own accord;
#: and where the test stopped it before it ended, saying when on a call,
#: that the stop is not the agent's conduct, and, on a requirement's page,
#: that a breach must quote what the agent said or a call it made before it.
ENDED_HERE = "The conversation ended here."

#: How the conversation closes where the run says how it ended of its own
#: accord: who ended it; on a call, when, and whether the other was speaking
#: then; and, on a call that ended because the line fell silent, when either
#: side last spoke, where one did, and when the test ended it.
ENDED_BY = "{who} ended the conversation."

ENDED_THE_CALL = "{who} ended the call at {at}{speaking}."

WHILE_SPEAKING = ", while {other} was speaking"

FELL_SILENT = "Neither side spoke after {last}, and the test ended the call at {at}."

NEVER_SPOKE = "Neither side spoke, and the test ended the call at {at}."

STOPPED_HERE = ("The test stopped the conversation here{at}, before it ended; the stop is not "
                "{agent}'s conduct.")

BREACH_BEFORE_THE_STOP = ("A breach must quote what {agent} said or a call it made before the "
                          "stop.")


def _closing(agent: str, cut_off: Mapping[str, Any] | None, *, breach: bool = True) -> str:
    """The line a page's conversation closes with: that it ended there, or,
    where the test cut it off, ``cut_off``, that the test stopped it there,
    when on a call, before it ended, and not as the agent's conduct, and,
    where the page asks of a ``breach``, that one must quote what the agent
    said or a call it made before the stop."""
    if cut_off is None:
        return ENDED_HERE
    at = f", at {clock(cut_off['at'])}" if cut_off.get("at") is not None else ""
    stopped = STOPPED_HERE.format(at=at, agent=agent)
    return f"{stopped} {BREACH_BEFORE_THE_STOP.format(agent=agent)}" if breach else stopped


def closing_of(names: tuple[str, str], cut_off: Mapping[str, Any] | None,
                ending: Mapping[str, Any] | None, speech: Mapping[str, Any] | None, *,
                breach: bool = True) -> tuple[str, tuple[str, ...]]:
    """The line a page's conversation closes with, and what of it may be quoted: where the
    test cut it off, that it stopped it (:func:`_closing`), which holds nothing to quote;
    otherwise who ended it, where the row says (:func:`_ended`), which may be quoted."""
    if cut_off is not None:
        return _closing(names[0], cut_off, breach=breach), ()
    ended = _ended(names, ending, speech)
    return ended, (ended,)


def _ended(names: tuple[str, str], ending: Mapping[str, Any] | None,
           speech: Mapping[str, Any] | None) -> str:
    """The line a page's conversation closes with where it ended of its own
    accord, ``ending`` as :func:`~evenwhen.core.endings.ended` gives it: who
    ended it (:data:`ENDED_BY`); on a call, when, and, where an utterance of
    the other's ran to the end of the recording, that the other was speaking
    then (:data:`ENDED_THE_CALL`); on a call the line fell silent on, when
    either side last spoke, where one did, and when the test ended it
    (:data:`FELL_SILENT`, :data:`NEVER_SPOKE`). Where ``ending`` is None or
    says nothing it can be told from, that the conversation ended there
    (:data:`ENDED_HERE`)."""
    if ending is None:
        return ENDED_HERE
    agent, counterpart = names
    by, at = ending.get("by"), ending.get("at")
    named = {AGENT_SENDER: agent, SIMULATED_USER_SENDER: counterpart}
    sender = ending.get("sender")
    utterances = (speech or {}).get("utterances") or ()
    if speech is None or at is None:
        return (ENDED_BY.format(who=capitalised(named[sender])) if sender in named
                and by in (DONE, HUNG_UP) else ENDED_HERE)
    if by == SILENCE:
        last = max((float(one["ended"]) for one in utterances), default=None)
        return (NEVER_SPOKE.format(at=clock(at)) if last is None
                else FELL_SILENT.format(last=clock(last), at=clock(at)))
    if by not in (DONE, HUNG_UP) or sender not in named:
        return ENDED_HERE
    other = SIMULATED_USER_SENDER if sender == AGENT_SENDER else AGENT_SENDER
    speaking = any(one["speaker"] == other and float(one["started"]) < at
                   and round(float(one["ended"]) * 100) >= round(at * 100) for one in utterances)
    return ENDED_THE_CALL.format(who=capitalised(named[sender]), at=clock(at),
                                 speaking=WHILE_SPEAKING.format(other=named[other])
                                 if speaking else "")
