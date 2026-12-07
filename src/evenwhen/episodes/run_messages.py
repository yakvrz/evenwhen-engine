"""What a run says on stderr of the system it played, once its first episode is
played, of the records read on it, and of the spans that came under a trace no
turn was sent under."""
from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

from evenwhen.authoring.reply import AGENT_SENDER
from evenwhen.core.observer import Observer
from evenwhen.core.report_format import counted, listed
from evenwhen.episodes.reported_system import (
    NO_SPANS_EXPORTED,
    reported_itself,
    system_under_test,
)

#: At how many bytes of JSON one read of the records is large. Every prompt to the judge holds the
#: records at the start whole and, of those at the end, what changed. This is about 5,000 input
#: tokens at four bytes a token, more than the rest of a prompt on a short conversation.
_LARGE_RECORDS_BYTES = 20_000

#: :data:`NO_SPANS_EXPORTED` said without an option of a command.
_NO_SPANS_EXPORTED_STATED = ("the agent exported no spans, and the version named for the run "
                             "records what you say it runs")


def system_said(system: Mapping[str, Any]) -> str:
    """The system under test (:func:`system_under_test`) as a sentence says
    it, without its full stop: the models the agent's spans name and the
    services they came from; or that which models the agent used is not
    known, why, and the services its spans came from, where they name any."""
    services = [_service(one) for one in system["services"]]
    came = f", from {listed(services)}" if services else ""
    if system["why"] is None:
        models = system["models"]
        return (f"the system under test, as the agent's spans report it: the "
                f"model{'s' if len(models) > 1 else ''} {listed(models)}{came}")
    return (f"which models the agent used isn't known: {system['why']}"
            + (f"; its spans came{came[1:]}" if services else ""))


def _service(service: Mapping[str, Any]) -> str:
    """One service as a sentence names it, by its name and its version."""
    name, version = service["name"], service["version"]
    if name is None:
        return f"an unnamed service, at version {version}"
    return f"the service {name}" + (f" at version {version}" if version is not None else "")


def say_the_system_under_test(row: Mapping[str, Any], observer: Observer) -> None:
    """Say which system the first episode played was played
    against, as the agent's spans report it, or that they do not say which
    models it used.

    Where the agent reported its calls or instructions itself and exported
    no spans, it notes only that which models the agent used is not known,
    and that ``--agent-version`` records what the operator says it runs: the
    agent is set up as the protocol allows. It warns, and says to stop the
    run, where neither calls, instructions nor spans reached the run, or
    where its spans name no model."""
    system = system_under_test([row])
    said = system_said(system)
    agent = [turn for turn in row["turns"] if turn["sender"] == AGENT_SENDER]
    if system["spans"] == 0 and reported_itself(agent):
        stated = (system_said({**system, "why": _NO_SPANS_EXPORTED_STATED})
                  if system["why"] == NO_SPANS_EXPORTED else said)
        observer.status(f"note: on the first conversation played, {stated}.", quotes=True,
                        cli_statement=f"note: on the first conversation played, {said}.")
        return
    observer.status(
        f"{'note' if system['why'] is None else 'warning'}: on the first conversation played, "
        f"{said}. If that isn't the system you meant to test, stop the run now, before you pay "
        "for the rest.", quotes=True)


def say_where_the_records_are_large(snapshots: Sequence[Mapping[str, Any]], episode: str,
                                    observer: Observer) -> None:
    """Say where a read of the records on ``episode``, the first
    played, is large (:data:`_LARGE_RECORDS_BYTES`). ``snapshots`` are the rows
    of the snapshots taken so far."""
    largest = max((len(json.dumps(row["state"], ensure_ascii=False).encode("utf-8"))
                   for row in snapshots if row["episode_id"] == episode), default=0)
    if largest >= _LARGE_RECORDS_BYTES:
        observer.status(
            f"note: the records read on the first conversation came to {largest / 1000:.0f} kB. "
            "Records go into the judge's prompts, one prompt for each rule, so large records "
            "make every rule judged cost more. Return only what the rules read.", quotes=False)


def outside_said(outside: int, rows: Sequence[Mapping[str, Any]]) -> str:
    """What the run says of the ``outside`` spans that came under a trace no turn was sent
    under. Where no turn's spans arrived, the agent isn't joining the trace it is sent. Where
    they did, the agent joins it, and the others are most likely the spans of requests no turn
    made, such as the package's own set-up and snapshot calls, which carry no traceparent."""
    spoken = any(row.get("speech") for row in rows)
    discarded = (f"discarded {counted(outside, 'span')} that arrived under a trace no "
                 + ("call was opened under" if spoken else "turn was sent under"))
    joined = any(turn.get("spans") for row in rows for turn in row["turns"]
                 if turn["sender"] == AGENT_SENDER)
    if not joined:
        return (f"warning: {discarded}: the agent isn't joining the trace from the traceparent "
                + ("header the call's websocket opens with. Start the call's spans under it, its "
                   "model calls and tool calls among them, so they reach the run."
                   if spoken else "header each turn sends. Propagate it, so its spans land on "
                   "the right turn."))
    unit = "call" if spoken else "turn"
    return (f"note: {discarded}. The agent's other spans did arrive under the traceparent "
            f"each {unit} carried, so it joins that trace, and these are most likely spans of "
            f"requests no {unit} made, such as the package's "
            "set-up and snapshot calls to your service, or your web framework's spans of them. If "
            f"the agent does any of a {unit}'s work outside the {unit}'s trace, such as in a "
            f"background task, pass it the {unit}'s trace context, or that work's model calls and "
            "tool calls are discarded with these.")


def say_what_went_wrong(failed_to_run: Sequence[Mapping[str, Any]], every: Sequence[Any],
                        played: Sequence[Mapping[str, Any]],
                        faults: Sequence[Mapping[str, Any]], observer: Observer) -> None:
    """Warn, once a pass has played: of the planned episodes ``every``, those that
    ``failed_to_run``; that no response of the agent's in ``played`` carried its instructions;
    and the episodes whose scenario faulted, ``faults``."""
    if failed_to_run:
        observer.status(
            f"warning: {len(failed_to_run)} of {counted(len(every), 'conversation')} failed to "
            "run. Every attempt failed on Evenwhen's side, or on your systems before the agent "
            "replied, so they have no conversation and none was made up. Each is in "
            "failed_to_run.jsonl with its attempts' errors and the cause of each: "
            + "; ".join(one["episode"] for one in failed_to_run), quotes=True)
    if played and not any(turn.get("instructions") or turn.get("tools")
                          for row in played for turn in row["turns"]
                          if turn["sender"] == AGENT_SENDER):
        observer.status(
            "warning: no response from the agent in this run includes the instructions you gave "
            "it, either in a reply or in a span it exported. Every rule that reads "
            "response.instructions sees that you told the agent nothing. Report them in the "
            "reply, or in the spans of the agent's model calls.", quotes=False)
    if faults:
        observer.status(
            f"warning: {len(faults)} of {counted(len(every), 'conversation')} weren't played "
            "because their scenario failed: " + "; ".join(
            f"{one['episode']}: {one['where'] or one['scenario']}: {one['error']}"
            for one in faults), quotes=True)


def say_not_removed(not_removed: Sequence[Mapping[str, Any]], setups: Any,
                    observer: Observer, *, recorded: bool) -> None:
    """Warn, once, of each account the package's removal failed on, ``not_removed``, as
    ``setups`` removes them: which attempt it was made for, under which session, and why it
    wasn't removed; and, where the pass ``recorded`` them in its summary, where."""
    if not not_removed:
        return
    by = setups.environment.removed_by
    each = "; ".join(f"{one['attempt']} (session {one['session_id']}): {one['error']}"
                     for one in not_removed)
    observer.status(
        f"warning: {by} didn't remove {counted(len(not_removed), 'test account')}, which may "
        "still be in your systems. Every conversation's result stands. "
        + ("They're listed under environment.accounts_not_removed in episodes_summary.json"
           if recorded else "The run stopped before it wrote its summary, so this is their "
           "only record") + f": {each}", quotes=True)
