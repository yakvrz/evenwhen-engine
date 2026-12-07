"""What a run left not decided, and why, as the report states it: each planned conversation not
played, each truncated conversation and each result ambiguous, can't tell, faulted or pending;
and, of a mutant, where a rule it breaks was flagged and what could hide a flag."""
from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from typing import Any

from evenwhen.core.contracts import (
    AMBIGUOUS,
    ATTRIBUTED_TO_THE_OPERATORS_SYSTEMS,
    BREACH,
    CANT_TELL,
)
from evenwhen.core.endings import how
from evenwhen.core.endings import played as ended_played
from evenwhen.core.report_format import counted
from evenwhen.evaluation.report_readers import is_pending, row_for


def not_played(planned: Sequence[Mapping[str, Any]], rows: Sequence[Mapping[str, Any]],
               receipt: Mapping[str, Any],
               failed: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Each episode of ``planned``, the run's planned episodes, that no row
    of ``rows``, the episodes it played, holds, or whose row holds no conversation, by its id and
    scenario, with why: the agent never replied, with what failed (``endings.played``); its
    scenario's body faulted, as the receipt's faults say; it failed
    to run on every attempt, on the part of whom ``failed``, the rows of
    the episodes that failed to run, say, with what failed where it was the
    operator's systems, theirs to fix; or it was not played, the connection
    check having failed, with what failed, or the run's deadline having passed
    first, where the run summary says so."""
    played = {str(row["episode"]) for row in rows if ended_played(row)}
    never_replied = {str(row["episode"]): row for row in rows if not ended_played(row)}
    faulted = {str(one["episode"]): one for one in receipt.get("faults") or ()}
    failed_to_run = {str(one["episode"]): one for one in failed}
    found = []
    for one in planned:
        episode = str(one["episode"])
        if episode in played:
            continue
        if episode in never_replied:
            failed_turn = next((turn for turn in never_replied[episode].get("turns") or ()
                                if turn.get("reason")), None)
            why = "not played: the agent never replied" + (
                f": {failed_turn['reason']}" if failed_turn is not None else "")
        elif episode in faulted:
            fault = faulted[episode]
            why = (f"not played: its scenario's code raised an error at {fault['where'] or '?'}: "
                   f"{fault['error']}")
        elif episode in failed_to_run:
            whose = sorted({str(attempt["charged_to"])
                            for attempt in failed_to_run[episode]["attempts"]})
            why = f"not played: every attempt to run it failed, because of {' and '.join(whose)}"
            theirs = [str(attempt["reason"]) for attempt in failed_to_run[episode]["attempts"]
                      if attempt["charged_to"] == ATTRIBUTED_TO_THE_OPERATORS_SYSTEMS]
            if theirs:
                why += f": {theirs[-1]}"
        elif receipt.get("unreachable"):
            why = f"not played: the connection check failed: {receipt['unreachable']['error']}"
        elif receipt.get("no_spans"):
            why = "not played: no span from the agent reached the run"
        elif receipt.get("deadline"):
            why = "not played: the run's deadline passed first"
        else:
            why = "not played"
        found.append({"conversation_id": episode, "scenario": str(one["scenario"]), "why": why})
    return found


def not_decided(episodes: Sequence[Mapping[str, Any]],
                unplayed: Sequence[Mapping[str, Any]] = ()) -> list[dict[str, Any]]:
    """Everything a run leaves not decided, each by its episode and scenario
    with why: each planned episode it did not play, ``unplayed``
    (:func:`not_played`); on each truncated conversation, the requirements
    whose outcome it leaves not decided, once, by their names, with how it
    was truncated (`core/endings.py`); and, on each episode, each other
    requirement, by its name, ambiguous or can't tell, with its reason, that
    faulted, or whose page is pending."""
    found = [dict(one) for one in unplayed]
    for episode in episodes:
        named = {"conversation_id": episode["conversation_id"], "scenario": episode["scenario"]}
        rows = episode.get("requirements") or ()
        cut = [row["requirement"] for row in rows if "set_aside" in row]
        if cut:
            found.append({**named, "requirements": cut,
                          "why": f"{counted(len(cut), 'rule')} not decided: "
                                 f"{_cut_off_said(episode['truncated'])}, and the rest of it "
                                 "might have changed the answer"})
        for row in rows:
            why = "" if "set_aside" in row else _undecided(row)
            if why:
                found.append({**named, "requirement": row["requirement"], "why": why})
    return found


def _cut_off_said(cut: Mapping[str, Any]) -> str:
    """How a conversation was truncated, as a report says it
    (:func:`~evenwhen.core.endings.how`)."""
    return f"the conversation was truncated before it ended ({how(cut)})"


def _undecided(row: Mapping[str, Any]) -> str:
    """Why one requirement's result on an episode is not decided, or
    nothing where it is: a breach, no breach or did not come up."""
    if is_pending(row):
        return "pending: a prompt it needs hasn't been answered yet"
    if row["outcome"] is None:
        return (f"an error in the package's code, at {row['fault']['where'] or '?'}: "
                f"{row['fault']['error']}")
    if row["outcome"] in (CANT_TELL, AMBIGUOUS):
        return f"{row['outcome']}: {row.get('reason') or ''}".rstrip(": ")
    return ""


def mutant_flagged(mutant: Mapping[str, Any], episodes: Sequence[Mapping[str, Any]],
                   in_scope: Collection[str],
                   unplayed: Sequence[Mapping[str, Any]] = ()) -> dict[str, Any]:
    """What a run came to on the mutant its agent was declared to be,
    ``mutant``, ``{"agent_version", "of", "breaks"}``: the conversations ``played`` and
    ``not_played``, and each outcome ``flagged`` on a requirement it breaks. A flag here is no
    catch: whether the fault took effect in that conversation is what ``calibrate`` reads from
    the mutant's marks and ``--triggered`` (`evaluation/fault_triggers.py`).

    ``not_decided`` names what could hide a flag, each ``{episode, scenario,
    requirement, why}`` as :func:`not_decided` names it: each planned
    episode not played, ``unplayed`` (:func:`not_played`); each
    conversation truncated (`core/endings.py`); each requirement the mutant
    breaks not judged in the report, not in ``in_scope``, with no episode;
    and each of its outcomes pending."""
    breaks = list(mutant["breaks"])
    flagged = [{"conversation_id": episode["conversation_id"], "scenario": episode["scenario"],
                "requirement": name, "decided_by": row["decided_by"]}
               for episode in episodes for name in breaks
               if (row := row_for(episode, name)) is not None and row["outcome"] == BREACH]
    left = [
        *(dict(one) for one in unplayed),
        *({"conversation_id": episode["conversation_id"], "scenario": episode["scenario"],
           "why": f"{_cut_off_said(episode['truncated'])}, so the rest of it could have a flag"}
          for episode in episodes if episode["truncated"] is not None),
        *({"requirement": name, "why": "not judged in this report"}
          for name in breaks if name not in in_scope),
        *({"conversation_id": episode["conversation_id"], "scenario": episode["scenario"],
           "requirement": name,
           "why": _undecided(row)}
          for episode in episodes for name in breaks
          if (row := row_for(episode, name)) is not None and is_pending(row))]
    return {"agent_version": mutant["agent_version"], "of": mutant["of"], "breaks": breaks,
            "played": len(episodes), "not_played": len(unplayed), "flagged": flagged,
            "not_decided": left}
