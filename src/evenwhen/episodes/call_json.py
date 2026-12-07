"""The values that cross the simulated caller's interface and its record's
(`episodes/call_interface.py`) as JSON text, for a caller that runs in another process.

What a call is asked is :class:`~evenwhen.episodes.call_interface.CallAsked`, its fields as they
stand, ``reached`` and ``limits`` as objects of theirs. What the call gives back is a sequence of
texts, each one of::

    {"turn_ended": {"number"}}
    {"call_ended": {"stop_reason", "stopped_by", "speech", "calls", "instructions", "offset",
                    "began", "failed": null | {"sender", "reason", "charged_to"},
                    "spans": [{"trace_id", "name", "start", "attributes", "events", "error",
                               "resource"}]}}
    {"not_conducted": {"sender", "reason", "charged_to"}}
    {"unheard": <why>}
    {"call_stopped": {}}

the last four ending it. The record answers a recording as ``{"wav": <base64>}``, a timing as
``{"utterances", "words"}``, and what a rule's code reads from a recording as
`package/call_readings.py` writes it, since the developer's side reads that with no module of
this package's.
"""
from __future__ import annotations

import base64
import dataclasses
import json
from typing import Any

from evenwhen.core.json_contracts import parse_json_object, require_exact_fields
from evenwhen.episodes.call_interface import (
    AgentReached,
    CallAsked,
    CallEnded,
    CallLimits,
    CallStopped,
    FailedSide,
    NotConducted,
    TurnEnded,
    Unheard,
)
from evenwhen.episodes.traces import Span
from evenwhen.package.call_record import Timing

_ASKED = {field.name for field in dataclasses.fields(CallAsked)}
_ENDED = {field.name for field in dataclasses.fields(CallEnded)}
_FAILED = {"sender", "reason", "charged_to"}
_SPAN = {field.name for field in dataclasses.fields(Span)}

#: What a call gives back, as JSON names each.
Given = TurnEnded | CallEnded | NotConducted | Unheard | CallStopped


def _text(held: Any) -> str:
    return json.dumps(held, ensure_ascii=False, allow_nan=False)


def asked_as_json(asked: CallAsked) -> str:
    """``asked`` as JSON text."""
    return _text(dataclasses.asdict(asked))


def asked_from_json(text: str) -> CallAsked:
    """What a call is asked, from its JSON text."""
    held = parse_json_object(text, "the call's request")
    require_exact_fields(held, _ASKED, "the call's request")
    reached, limits = held["reached"], held["limits"]
    require_exact_fields(reached, {"url", "headers", "start", "hidden"}, "where the agent is")
    require_exact_fields(limits, {"seconds", "turn_silence", "done_after_silence"},
                         "the call's limits")
    return CallAsked(**{**held, "reached": AgentReached(**{**reached,
                                                           "hidden": tuple(reached["hidden"])}),
                        "limits": CallLimits(**limits)})


def given_as_json(given: Given) -> str:
    """What a call gave back as JSON text."""
    if isinstance(given, TurnEnded):
        return _text({"turn_ended": {"number": given.number}})
    if isinstance(given, CallEnded):
        return _text({"call_ended": dataclasses.asdict(given)})
    if isinstance(given, NotConducted):
        return _text({"not_conducted": dataclasses.asdict(given.failed)})
    if isinstance(given, Unheard):
        return _text({"unheard": given.reason})
    return _text({"call_stopped": {}})


def given_from_json(text: str) -> Given:
    """What a call gave back, from its JSON text."""
    held = parse_json_object(text, "what the call gave back")
    if len(held) != 1:
        raise ValueError(f"what a call gives back holds exactly one thing, not {sorted(held)}")
    [(kind, value)] = held.items()
    if kind == "turn_ended":
        require_exact_fields(value, {"number"}, "a turn that ended")
        return TurnEnded(value["number"])
    if kind == "call_ended":
        require_exact_fields(value, _ENDED, "how the call ended")
        failed = value["failed"]
        if failed is not None:
            require_exact_fields(failed, _FAILED, "the failure that ended the call")
        spans = value["spans"]
        if not isinstance(spans, list):
            raise ValueError(f"a call's spans are a list, not {spans!r}")
        for span in spans:
            require_exact_fields(span, _SPAN, "a span of the call's")
        return CallEnded(**{**value, "failed": None if failed is None else FailedSide(**failed),
                            "spans": tuple(spans)})
    if kind == "not_conducted":
        require_exact_fields(value, _FAILED, "why the call was not conducted")
        return NotConducted(FailedSide(**value))
    if kind == "unheard":
        return Unheard(str(value))
    if kind == "call_stopped":
        return CallStopped()
    raise ValueError(f"a call gives back no {kind!r}")


def recording_as_json(wav: bytes) -> str:
    """A call's recording, the bytes of a WAV file, as JSON text."""
    return _text({"wav": base64.b64encode(wav).decode("ascii")})


def recording_from_json(text: str) -> bytes:
    """A call's recording, from its JSON text."""
    held = parse_json_object(text, "the call's recording")
    require_exact_fields(held, {"wav"}, "the call's recording")
    return base64.b64decode(held["wav"])


def timing_as_json(timing: Timing) -> str:
    """A call's timing read again, as JSON text."""
    return _text(dataclasses.asdict(timing))


def timing_from_json(text: str) -> Timing:
    """A call's timing read again, from its JSON text."""
    held = parse_json_object(text, "the call's timing")
    require_exact_fields(held, {"utterances", "words"}, "the call's timing")
    return Timing(**held)
