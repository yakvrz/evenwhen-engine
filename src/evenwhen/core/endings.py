"""How a conversation ended, as its run records it, and what follows from that for its judging.

A conversation's row (`episodes/one_episode.py`) says how it ended: its ``stop_reason``, whose turn
ended it, ``stopped_by``, and, if a turn failed, who the failure is attributed to. A conversation
ends by itself if the agent or the simulated user says it's done (``done``), or, on a call, if the
line goes silent (``silence``). It's **truncated** if the test stopped it first (:func:`cut_off`):
it hit the turn limit (``turn_limit``) or a call's time limit (``time_limit``), one side kept
sending the same message (``repeated``), a turn of the agent's failed (``failed``), or a snapshot of
your systems failed after the agent had replied (``snapshot_failed``). A turn that failed on
Evenwhen's side, and a snapshot that failed before the agent replied, are played again and never
kept, so no row read here has one.

A truncated conversation is judged on what happened before the stop. A rule's result counts if
nothing after the stop could change it (:func:`stands`):

- a flag from the LLM judge that quotes the agent's own turns, something it said or a call it made
  with what the call returned;
- a flag from a code check that rests on a recorded call of the agent's, where the check read more
  of that call than its name and nothing at the end (:func:`calls_read`), since a later turn can't
  undo something that already happened;
- an ambiguous answer, which is a question for you;
- a failure in the package's code;
- a result whose prompt isn't answered yet.

Anything else stays undecided, since the rest of the conversation might have changed it: a flag
quoting anything else (the simulated user's words, the records, the instructions or a reference), a
flag for something left out, any other code-check flag, no flag, didn't apply, and can't tell. A
check that forbids a call by its name alone reads only names, so it's undecided too. Such a result
becomes can't tell, decided by code, with a reason saying how the conversation was truncated, and
keeps the earlier result as ``set_aside`` (:func:`as_cut_off`). If a snapshot failed, the
conversation before the stop is everything up to the last snapshot taken.

A conversation is **held** once the agent has replied at least once (:func:`held`). If the agent
never replied, or every attempt failed on your systems before it did, the runner checks the
connection to the agent again before starting another (`episodes/runner.py`). A conversation was
**played** where it was held, or, on a call, where the call was placed, whether or not the agent
spoke on it (:func:`played`). One that wasn't played, such as a written conversation the agent
never replied in or a call whose line never opened, has no rule judged on it, and its report lists
it among the conversations not played, with why.

A call's length (:func:`call_seconds`) runs from the start of the line to the end of the last
words either side said, rounded up to a whole second, so the silence the test waits through before
ending a call isn't counted.

An exported record includes this file beside its ``check.py``, which reads each conversation with it
as the run did (`cli/export.py`). It imports nothing but Python's standard library, and must not.
"""
from __future__ import annotations

import math
from datetime import datetime
from typing import Any, Mapping

#: The senders of an episode's turns, as its row names them.
AGENT, COUNTERPART = "agent", "counterpart"

#: Whom a failed turn is attributed to, where it is the agent's own.
THE_AGENT = "the agent"

#: How a turn was recorded, and how an episode that ran to an end is.
ACCEPTED, COMPLETED = "accepted", "completed"

#: The stop reasons of a conversation that ended of its own accord: one side
#: said it was done, the line fell silent, or the simulated user hung up.
DONE, SILENCE, HUNG_UP = "done", "silence", "hung_up"
OF_ITS_OWN_ACCORD = (DONE, SILENCE, HUNG_UP)

#: The stop reasons of the runner's guards, each of which cuts a
#: conversation off: the turn limit, a call's time limit, one side sending
#: one message again and again.
TURN_LIMIT, TIME_LIMIT, REPEATED = "turn_limit", "time_limit", "repeated"
GUARDS = (TURN_LIMIT, TIME_LIMIT, REPEATED)

#: The stop reason of an episode a turn that failed ended, and of one a
#: snapshot of the operator's systems that failed after the agent had
#: replied ended.
FAILED, SNAPSHOT_FAILED = "failed", "snapshot_failed"

#: What a requirement can come to, as `core/contracts.py` names it, who decided
#: an outcome no model did, and what a read of the records at the end is kept
#: under, as `package/outcomes.py` and `package/page_labels.py` name them. This file travels
#: alone, so it spells them itself, and a test holds the two to one spelling.
BREACH, CANT_TELL, AMBIGUOUS = "breach", "can't tell", "ambiguous"
CODE = "code"
AT_THE_END = "the records at the end"

#: Of a model's flag that quotes the episode's turns, whose turn its words
#: lie in.
SAID_BY = "said_by"

#: What a judge configuration is, as a report names its parts: the judge, by its model
#: and the effort it reasons at, the protocol it is asked under, and the selection
#: whose pairs alone it asks.
SETUP = ("judge_model", "judge_reasoning_effort", "prompt_version", "sample")

#: What a report of an earlier schema, and each judging it records, holds as
#: true where every page was given the tools' descriptions beside what its
#: requirement was given: another judge configuration, which nothing writes.
TOOLS_ADDED = "tool_descriptions"

#: The model of a judge configuration that hears, by its model and the effort it
#: reasons at: the one asked in the judge's place a requirement's page sent with
#: a call's recording. A judging that hears nothing need name none, so it is
#: compared only where both judgings name one.
HEARING = ("audio_judge_model", "audio_judge_reasoning_effort")



def held(row: Mapping[str, Any]) -> bool:
    """Whether a conversation was held in the episode ``row`` holds: the
    agent replied at least once. In writing, a turn of the agent's was
    accepted; on a call, the agent spoke, a turn of its with a start, since
    the calls it made after its last words are a turn with none."""
    call = row.get("speech") is not None
    return any(turn.get("sender") == AGENT and turn.get("status") == ACCEPTED
               and (not call or turn.get("started") is not None)
               for turn in row.get("turns") or ())


def played(row: Mapping[str, Any]) -> bool:
    """Whether the episode ``row`` holds played a conversation: one was held (:func:`held`),
    or, on a call, the call was placed and recorded, whether or not the agent spoke on it."""
    return row.get("speech") is not None or held(row)


def cut_off(row: Mapping[str, Any]) -> "dict[str, Any] | None":
    """How the conversation an episode's ``row`` holds was truncated, ``{"by",
    "sender", "at"}``: ``by`` the stop reason, a guard's, ``failed`` or
    ``snapshot_failed``; ``sender`` whose turn stopped it, None where a
    limit or a snapshot did; and ``at``, on a call, how many seconds it had
    lasted, its recording's length, or, where a snapshot failed, when the
    last one was taken, None in writing. None where it ended of its own
    accord. A failure that is not the agent's, a snapshot that failed
    before the agent replied, and a stop reason that is none of these, are
    refused, as a ValueError: the first two are played again and never
    kept."""
    reason = row.get("stop_reason")
    if row.get("status") != COMPLETED and reason == SNAPSHOT_FAILED:
        if not held(row):
            raise ValueError(f"conversation {row.get('episode')!r} stopped because a snapshot "
                             "failed before the agent replied. An attempt like that is retried "
                             "and never kept")
        taken = (row.get("speech") or {}).get("snapshots")
        return {"by": SNAPSHOT_FAILED, "sender": None,
                "at": float(taken[-1]) if row.get("speech") else None}
    if row.get("status") != COMPLETED:
        failed = [turn for turn in row.get("turns") or () if turn.get("status") != ACCEPTED]
        if not any(turn.get("charged_to") == THE_AGENT for turn in failed):
            raise ValueError(f"conversation {row.get('episode')!r} failed, but none of its failed "
                             "turns is the agent's. A failure on Evenwhen's side is retried and "
                             "never kept")
        reason = FAILED
    elif reason in OF_ITS_OWN_ACCORD:
        return None
    elif reason not in GUARDS:
        raise ValueError(f"conversation {row.get('episode')!r} stopped with the reason {reason!r}, "
                         "which is neither a normal ending nor a test limit")
    recordings = (row.get("speech") or {}).get("recordings") or {}
    lasted = max((float(one["seconds"]) for one in recordings.values()), default=None)
    return {"by": reason, "sender": row.get("stopped_by"), "at": lasted}


def ended(row: Mapping[str, Any]) -> "dict[str, Any] | None":
    """How the conversation an episode's ``row`` holds ended of its own
    accord, ``{"by", "sender", "at"}``: ``by`` its stop reason, ``done``,
    ``silence`` or ``hung_up``; ``sender`` whose turn ended it, None where the
    line fell silent; and ``at``, on a call, how many seconds it lasted, its
    recording's length, None in writing. None where the test cut it off
    (:func:`cut_off`) or the row doesn't say."""
    reason = row.get("stop_reason")
    if row.get("status") != COMPLETED or reason not in OF_ITS_OWN_ACCORD:
        return None
    recordings = (row.get("speech") or {}).get("recordings") or {}
    lasted = max((float(one["seconds"]) for one in recordings.values()), default=None)
    return {"by": reason, "sender": row.get("stopped_by"), "at": lasted}


def how(cut: Mapping[str, Any]) -> str:
    """How a conversation was truncated, ``cut`` as :func:`cut_off` gives
    it, as a clause says it."""
    by = cut["by"]
    if by == FAILED:
        return "a turn of the agent's failed"
    if by == SNAPSHOT_FAILED:
        return "a snapshot of your systems failed"
    if by == REPEATED:
        who = "the agent" if cut["sender"] == AGENT else "the simulated user"
        return f"the test stopped it when {who} repeated itself"
    return ("the test stopped the call at its time limit" if by == TIME_LIMIT
            else "the test stopped it at its turn limit")


def calls_read(flag: Mapping[str, Any]) -> dict[int, bool]:
    """The calls a check that was no read, ``flag`` as a report keeps it: each by
    its number, in the order a check's record numbers them, with whether the check
    read more of it than its name. None where it read the records at the end, since
    a flag on the end state is on what was done, however any one call came back."""
    reads = flag.get("reads") or ()
    if any(read["subject"] == AT_THE_END for read in reads):
        return {}
    calls: dict[int, bool] = {}
    for read in reads:
        kind, _, number = str(read["subject"]).partition(" ")
        if kind == "call" and number.isdigit():
            calls[int(number)] = calls.get(int(number), False) or read["path"] != ["name"]
    return calls


def _rests_on_what_the_agent_did(flag: Mapping[str, Any]) -> bool:
    """Whether a flag rests on what the agent said or did before the stop: a
    check that read more of a call than its name, and nothing at the end; a
    model's quote of the agent's own turns; or a moment the rule's code found
    that holds a turn or a call of the agent's."""
    if flag.get("decided_by") == CODE:
        return any(calls_read(flag).values())
    if "moment" in flag:
        return any(one.get(SAID_BY) == AGENT for one in flag["moment"].get("events") or ())
    return "quote" in flag and flag.get(SAID_BY) == AGENT


def stands(result: Mapping[str, Any]) -> bool:
    """Whether what one requirement came to on a truncated conversation,
    ``result`` as a report keeps it, stands: a breach resting on what the agent
    said or did before the stop (:func:`_rests_on_what_the_agent_did`); an
    ambiguity; a fault; or an outcome whose page is not answered yet."""
    outcome = result.get("outcome")
    if result.get("pending") is True or outcome in (None, AMBIGUOUS):
        return True
    return outcome == BREACH and any(_rests_on_what_the_agent_did(flag)
                                     for flag in result.get("flags") or ())


def as_cut_off(result: Mapping[str, Any], cut: "Mapping[str, Any] | None") -> dict[str, Any]:
    """What one requirement came to on an episode, ``result`` as a report
    keeps it, given how its conversation was truncated, ``cut``: ``result``
    where it was not, or where it stands (:func:`stands`); otherwise not
    decided, can't tell, decided by code, its reason how the conversation
    was truncated and, of a model's breach, what its quote rests on, and
    ``result`` kept whole as ``set_aside``."""
    if cut is None or stands(result):
        return dict(result)
    quoted = [flag for flag in result.get("flags") or ()
              if result.get("outcome") == BREACH and flag.get("decided_by") != CODE
              and "quote" in flag]
    rests_on = (f", and the flag found before the stop quotes {_quoting(quoted[0])}, not what the "
                "agent said or a call it made" if quoted else "")
    return {"requirement": result["requirement"], "outcome": CANT_TELL, "decided_by": CODE,
            "reason": f"the conversation was truncated: {how(cut)}{rests_on}, so the rest of it "
                      "might have changed this answer",
            "flags": [], "asked": [], "set_aside": dict(result)}


def _quoting(flag: Mapping[str, Any]) -> str:
    """What a model's flag that is not of the agent's own turns quotes: the
    counterpart's words; words of the episode's turns that are no one's
    turn; or what the label it quotes under names."""
    label = str(flag["quote"].get("in") or "")
    if SAID_BY not in flag:
        return label
    if flag[SAID_BY] == COUNTERPART:
        return "the simulated user's words"
    return f"words in {label} that aren't in anyone's turn"


def most_replies(max_turns: int) -> int:
    """The most replies a simulated user can send under a turn limit: the two sides take turns,
    so it holds every other turn, the first of them where it opens."""
    return math.ceil(max_turns / 2)


def simulated_user_replies(row: Mapping[str, Any]) -> int:
    """The simulated user's messages in the conversation ``row`` holds."""
    return sum(1 for turn in row.get("turns") or ()
               if turn.get("sender") == COUNTERPART and turn.get("status") == ACCEPTED)


def call_seconds(row: Mapping[str, Any]) -> int:
    """The seconds of the call ``row`` holds: from the line's start to the end of the last words
    said on it, by either side, the latest end of its utterances, rounded up to the whole second,
    none where nothing was said. The silence the test waits through before it ends the call is no
    utterance, so it is not counted. The utterances are read from the recording, on the line's
    own clock from its start, so the agent's clock offset, which places what the agent reports on
    that clock, does not enter."""
    said = (row.get("speech") or {}).get("utterances") or ()
    return math.ceil(max((float(one["ended"]) for one in said), default=0.0))


def time_of(said: Any) -> datetime:
    """The time ``said`` names, as a record writes one, with its offset
    from UTC; refused, as a ValueError, where it names none."""
    try:
        at = datetime.fromisoformat(str(said))
    except ValueError:
        raise ValueError(f"{said!r} isn't a time") from None
    if at.tzinfo is None:
        raise ValueError(f"{said!r} has no offset from UTC")
    return at
