"""What makes the agent's turns: the agent, through ``agent.py``'s ``reply``.

The agent's turn is one call of ``reply`` with the episode so far, the
attempt's session id, the account and the turn's ``traceparent``. What comes
back is a ``Reply``: its message, the calls it reports, whether it ended
the episode, and the instructions the operator gave the agent for the turn,
where it reports them. The agent answers for its own failures: ``reply``
that raises, or returns anything but a ``Reply`` with a message or a call,
fails the turn as the agent's, and the episode is not played again. Each
call's log keeps what ``reply`` was handed and what it returned, as JSON.
"""
from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from evenwhen.authoring.reply import Reply
from evenwhen.core.call_log import CallLog, CallRequest, call_record, call_record_error
from evenwhen.core.completion import ProviderCompletion
from evenwhen.core.contracts import AGENT_STAGE, STATUS_ACCEPTED, STATUS_REJECTED
from evenwhen.core.json_contracts import escape_lone_surrogates, strict_json_dumps
from evenwhen.package.registration import EndpointFailed


@dataclass(frozen=True)
class Turn:
    """What one turn returned: the message, or None where its sender said
    nothing; the calls the agent's reply reported, as reported; whether the
    episode is over; and the instructions the agent's reply reported, ``""``
    where it reported none."""

    text: str | None
    calls: tuple[Mapping[str, Any], ...] = ()
    done: bool = False
    instructions: str = ""


class TurnFailed(Exception):
    """A turn of the agent's that gave nothing to record, and why."""


@dataclass
class AgentSource:
    """The agent, reached through ``reply``. ``agent_version`` is the operator's
    name for the version deployed, recorded on the run."""

    reply: Any
    agent_version: str = ""
    stage: str = AGENT_STAGE

    def describe(self) -> dict[str, Any]:
        """What the run records of the agent: the version the operator
        declared."""
        return {"agent_version": self.agent_version}

    def turn(self, *, messages: Sequence[Mapping[str, str]], session_id: str, account: Any,
             traceparent: str, log: CallLog, unit: str) -> Turn:
        """One call of ``reply``, and what it returned. A ``reply`` that
        raises, or returns what is no ``Reply``, fails the turn. Every text
        of the agent's that reaches the call log or the episode's row is
        written with its lone surrogates escaped, so nothing the agent hands
        back can stop the run."""
        handed = [dict(one) for one in messages]
        prompt = _as_json({"messages": handed, "traceparent": traceparent})
        try:
            answered = self.reply(handed, session_id, account, traceparent)
        except Exception as exc:  # noqa: BLE001 — the operator's code, whatever it raises
            reason = (_message(exc) if isinstance(exc, EndpointFailed)
                      else f"reply raised {type(exc).__name__}: {_message(exc)}")
            log.record(call_record_error(stage=self.stage, unit_id=unit, attempt=1,
                                         max_attempts=1, model=self.agent_version or "agent",
                                         request=CallRequest(prompt), reason=reason))
            raise TurnFailed(reason) from exc
        try:
            fault = escape_lone_surrogates(_reply_fault(answered))
            raw = _as_json(_plain(answered))
        except Exception as exc:  # noqa: BLE001 — what reply returned runs its own code when read
            reason = (f"what reply returned can't be read: {type(exc).__name__}: {_message(exc)}")
            log.record(call_record_error(stage=self.stage, unit_id=unit, attempt=1,
                                         max_attempts=1, model=self.agent_version or "agent",
                                         request=CallRequest(prompt), reason=reason))
            raise TurnFailed(reason) from exc
        completion = ProviderCompletion(output=raw, model=self.agent_version or "agent")
        if fault:
            log.record(call_record(stage=self.stage, unit_id=unit, attempt=1, max_attempts=1,
                                   status=STATUS_REJECTED, request=CallRequest(prompt),
                                   completion=completion, reason=fault))
            raise TurnFailed(fault)
        log.record(call_record(stage=self.stage, unit_id=unit, attempt=1, max_attempts=1,
                               status=STATUS_ACCEPTED, request=CallRequest(prompt),
                               completion=completion))
        return Turn(text=answered.text if answered.text.strip() else None,
                    calls=tuple({**one, "via": "reply"} for one in answered.calls),
                    done=answered.done, instructions=answered.instructions)


def _reply_fault(answered: Any) -> str:
    """What is wrong with what ``reply`` returned, or nothing."""
    if not isinstance(answered, Reply):
        return f"reply returned {type(answered).__name__}, and it must return a Reply"
    if not isinstance(answered.text, str):
        return f"the Reply's text must be a string, not {answered.text!r}"
    if not isinstance(answered.done, bool):
        return f"the Reply's done must be True or False, not {answered.done!r}"
    if not isinstance(answered.instructions, str):
        return f"the Reply's instructions must be a string, not {answered.instructions!r}"
    for named, held in (("text has", answered.text),
                        ("instructions have", answered.instructions)):
        try:
            strict_json_dumps(held)
        except ValueError as exc:
            return f"the Reply's {named} values JSON can't represent: {exc}"
    if not isinstance(answered.calls, (list, tuple)):
        return "the Reply's calls must be a list"
    for number, one in enumerate(answered.calls, start=1):
        if not isinstance(one, Mapping) or not isinstance(one.get("name"), str) \
                or not one["name"].strip():
            return f"call {number} of the Reply has no tool name: {one!r}"
        extra = sorted(set(one) - {"name", "arguments", "result", "error"}, key=repr)
        if extra:
            return (f"call {number} of the Reply has extra fields {extra}. A call has a name, "
                    "arguments, result and error")
        try:
            strict_json_dumps(dict(one))
        except ValueError as exc:
            return f"call {number} of the Reply has values JSON can't represent: {exc}"
    if not answered.text.strip() and not answered.calls and not answered.done:
        return "the Reply has no message and no call, and doesn't end the conversation"
    return ""


def _plain(answered: Any) -> Any:
    if isinstance(answered, Reply):
        return {"text": answered.text, "calls": list(answered.calls),
                "done": answered.done, "instructions": answered.instructions}
    return repr(answered)


def _as_json(value: Any) -> str:
    """``value`` as JSON text, or its representation where JSON cannot write
    it, a lone surrogate written as its escape: text a log and an episode's
    row can hold, whatever ``reply`` returned."""
    try:
        text = json.dumps(value, ensure_ascii=False, sort_keys=True, default=repr)
    except (TypeError, ValueError):
        text = repr(value)
    return escape_lone_surrogates(text)


def _message(exc: BaseException) -> str:
    """What an exception of the operator's code says, as text a log can
    hold; where reading it raises in turn, that it could not be read."""
    try:
        return escape_lone_surrogates(str(exc))
    except Exception:  # noqa: BLE001 — the operator's exception, whatever its __str__ does
        return "(its message cannot be read)"

