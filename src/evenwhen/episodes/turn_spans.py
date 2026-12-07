"""The agent's spans put on the turns they belong to, by the trace id of each
turn's ``traceparent``, and a call as the channel it came by reported it."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from evenwhen.core.contracts import ATTRIBUTED_TO_THE_AGENT
from evenwhen.core.json_contracts import escape_lone_surrogates, strict_json_dumps
from evenwhen.episodes import ACCEPTED, FAILED_TURN
from evenwhen.episodes.receiver import SpanReceiver
from evenwhen.episodes.traces import (
    Span,
    calls_of,
    fault_marks_of,
    instructions_of,
    model_calls_of,
    services_of,
    tools_of,
    trace_id_of,
)


def reported(call: Mapping[str, Any], via: str) -> dict[str, Any]:
    """One call as a channel reported it: the tool it names, what it was
    sent, what came back and the error it reported, and the channel."""
    error = call.get("error")
    return {"name": str(call.get("name") or ""), "arguments": call.get("arguments"),
            "result": call.get("result"), "error": None if error is None else str(error),
            "via": via}


def attach_spans(turns: Sequence[dict[str, Any]], *, receiver: SpanReceiver | None) -> bool:
    """How many spans of the agent's arrived, the services they came from, the
    model calls they record and, where any carries one, the marks a mutant set
    where its changed code ran (:func:`~evenwhen.episodes.traces.fault_marks_of`),
    put on the turn whose trace they carry, accepted or failed, since a turn that
    failed may have paid for its calls and run the changed code too; and the
    calls they record and the instructions they carry, with the tools, each put
    on the accepted turn whose trace it carries, where that turn's reply
    reported none.

    What the spans give that JSON cannot carry, a number that is not finite
    or text holding a lone surrogate, is not put on the turn, and an
    accepted turn it is given for fails, charged to the agent, as one whose
    reply holds it does. Returns whether a turn failed so."""
    traced = {trace_id_of(turn["traceparent"]): turn for turn in turns
              if turn.get("traceparent")}
    if not traced or receiver is None:
        return False
    exported: dict[str, list[Span]] = receiver.spans_for(traced)
    failed = False
    for trace, turn in traced.items():
        spans = exported.get(trace) or []
        turn["spans"] = len(spans)
        given: dict[str, Any] = {"services": services_of(spans),
                                 "model_calls": model_calls_of(spans)}
        marks = fault_marks_of(spans)
        if marks:
            given["fault_ran"] = marks
        if turn["status"] == ACCEPTED and spans:
            if not turn["calls"]:
                given["calls"] = [reported(one, "otel") for one in calls_of(spans)]
            if not turn["instructions"]:
                given.update(instructions=instructions_of(spans), tools=tools_of(spans))
        refused = []
        for name, value in given.items():
            try:
                strict_json_dumps(value)
            except ValueError as exc:
                refused.append(escape_lone_surrogates(
                    f"the {name.replace('_', ' ')} from its spans have values JSON can't "
                    f"represent: {exc}"))
            else:
                turn[name] = value
        if refused and turn["status"] == ACCEPTED:
            turn.update({"status": FAILED_TURN, "charged_to": ATTRIBUTED_TO_THE_AGENT,
                         "reason": "; ".join(refused), "done": True})
            failed = True
    return failed
