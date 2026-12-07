"""A spoken conversation played as one call through the simulated caller's interface
(`episodes/call_interface.py`), on the account its scenario's body set up.

The play loop gives the caller where the agent is reached, read without reaching it
(:func:`~evenwhen.episodes.voice_channel.channel_address`), and the agent's line where the package
is a registration's, whose connections it holds; otherwise the caller connects to the agent
itself. It takes a snapshot of the records after each of the agent's turns as the caller says one
ended, and answers it with what failed, where a snapshot failed, which ends the call there. Where
the run stops while the call is in play, the caller is told to hang up. Once the call has ended,
the agent's spans that reached the pass's receiver, and those it reported to the side that
conducted the call, which the call's end carries, are placed on its turns, which are made from
the words heard in it and their timing (`episodes/call_spans.py`).

An address, a header or a parameter the line cannot be opened with is the agent's failure, found
before anything is asked of the caller.
"""
from __future__ import annotations

import contextlib
import threading
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

from evenwhen.authoring.reply import AGENT_SENDER, traceparent
from evenwhen.authoring.voice import VoiceEndpoint
from evenwhen.core.contracts import ATTRIBUTED_TO_EVENWHEN, ATTRIBUTED_TO_THE_AGENT
from evenwhen.episodes import COMPLETED, FAILED_STOP, FAILED_TURN
from evenwhen.episodes.account_setup import RUN_STOPPED, AttemptFailed
from evenwhen.episodes.attempt import Attempt
from evenwhen.episodes.call_interface import (
    AgentReached,
    CallAsked,
    CallEnded,
    CallLimits,
    CallStopped,
    FailedSide,
    NotConducted,
    SimulatedCaller,
    TurnEnded,
    Unheard,
)
from evenwhen.episodes.call_spans import from_spans, spanned, turns_of
from evenwhen.episodes.settings import PlayingLimits
from evenwhen.episodes.simulated_user import as_written
from evenwhen.episodes.traces import Span, trace_id_of
from evenwhen.episodes.voice_channel import ChannelLine, channel_address
from evenwhen.package.connections import ConnectionPolicy
from evenwhen.package.loaded import StepFailed

#: How often the run's stop is looked at while a call is in play, in seconds.
STOP_WATCHED_SECONDS = 0.05


@dataclass
class PlayedCall:
    """A spoken conversation as it was played: its turns, its ``speech`` for its row, None where
    the call was not conducted, how it ended, and what failed where a snapshot of the operator's
    systems ended it."""

    turns: list[dict[str, Any]]
    speech: dict[str, Any] | None
    status: str
    stop_reason: str
    stopped_by: str | None
    reason: str | None = None


@dataclass(frozen=True)
class CallPackage:
    """What the package gives a call: its voice endpoint, the connections a registration's agent
    is reached under, None for none, whether the agent speaks first, and ``AGENT_NAME`` and
    ``SIMULATED_USER_NAME``."""

    endpoint: VoiceEndpoint
    connections: ConnectionPolicy | None
    agent_opens: bool
    names: tuple[str, str]


def played_call(caller: SimulatedCaller, package: CallPackage, attempt: Attempt,
                limits: PlayingLimits) -> PlayedCall:
    """One spoken ``attempt``, played by ``caller`` as the module says, its call lasting at most
    the ``limits``' seconds; the trace id it was played under is put in the attempt's
    ``issued``. Where the run stops, or the call was played and could not be heard,
    :class:`~evenwhen.episodes.account_setup.AttemptFailed` is raised."""
    receiver = attempt.context.receiver
    sent_trace = traceparent()
    trace = trace_id_of(sent_trace)
    if receiver is not None:
        receiver.expect(trace)
        if attempt.issued is not None:
            attempt.issued.append(trace)

    def unplayed(failed: FailedSide) -> PlayedCall:
        if receiver is not None:
            receiver.forget([trace])
        return PlayedCall([failed_turn(failed)], None, FAILED_STOP, FAILED_STOP, failed.sender)

    endpoint = package.endpoint
    addressed = channel_address(endpoint, attempt.session, attempt.setup.account, sent_trace)
    if isinstance(addressed, str):
        return unplayed(FailedSide(AGENT_SENDER, addressed, ATTRIBUTED_TO_THE_AGENT))
    reached = AgentReached(*addressed)
    asked = CallAsked(
        conversation=attempt.name, brief=as_written(attempt.brief), manner=attempt.manner,
        names=list(package.names), agent_opens=package.agent_opens, reached=reached,
        limits=CallLimits(limits.max_call_seconds, endpoint.turn_silence,
                          endpoint.done_after_silence),
        interrupts=attempt.brief.interrupts, pauses=attempt.brief.pauses, seed=attempt.seed)
    line = ChannelLine(reached, package.connections) if package.connections is not None else None
    unread: str | None = None
    ended: CallEnded | None = None
    with _hung_up_on_stop(caller, attempt), \
            contextlib.closing(caller.call(asked, line)) as events:
        for event in events:
            if isinstance(event, TurnEnded):
                unread = _snapshot_after(caller, attempt, event.number) or unread
            elif isinstance(event, CallStopped):
                raise AttemptFailed(RUN_STOPPED, ATTRIBUTED_TO_EVENWHEN)
            elif isinstance(event, Unheard):
                raise AttemptFailed(event.reason, ATTRIBUTED_TO_EVENWHEN, again=False)
            elif isinstance(event, NotConducted):
                return unplayed(event.failed)
            else:
                ended = event
    if ended is None:
        raise RuntimeError(f"the call of {attempt.name} gave no end")
    received = receiver.spans_for([trace]).get(trace, []) if receiver else []
    return _kept(ended, [*received, *(Span(**span) for span in ended.spans)], sent_trace, unread)


def _kept(ended: CallEnded, spans: Any, sent_trace: str, unread: str | None) -> PlayedCall:
    """What the conversation keeps of the call ``ended``: its turns, made from the words heard in
    it and their timing, with the calls and instructions the agent reported on its line, or
    else those its ``spans`` record, each of its turns with the spans started in it and the
    trace it was played under; the agent's failed turn last."""
    speech = dict(ended.speech)
    timed, spanned_calls, spanned_told = from_spans(spans, ended.offset, ended.began)
    turns = turns_of(speech["utterances"], speech["words"], speech["transcript"]["retried"],
                     list(ended.calls) or spanned_calls,
                     list(ended.instructions) or spanned_told,
                     (ended.stop_reason, ended.stopped_by))
    spanned(turns, timed, sent_trace)
    if ended.failed is not None:
        turns.append(failed_turn(ended.failed))
    status = FAILED_STOP if ended.failed is not None or unread is not None else COMPLETED
    return PlayedCall(turns, speech, status, ended.stop_reason, ended.stopped_by, unread)


def _snapshot_after(caller: SimulatedCaller, attempt: Attempt, number: int) -> str | None:
    """Take the snapshot after the call's turn ``number``, one of the agent's, and answer the
    caller with what failed, where it failed; what failed. Where the run has stopped too, the
    caller is told to hang up first."""
    failed: str | None = None
    try:
        attempt.context.setups.after_turn(attempt.setup, number)
    except StepFailed as why:
        failed = str(why)
        stop = attempt.context.stop
        if stop is not None and stop.is_set():
            caller.hang_up(attempt.name)
    caller.turn_read(attempt.name, failed)
    return failed


@contextlib.contextmanager
def _hung_up_on_stop(caller: SimulatedCaller, attempt: Attempt) -> Iterator[None]:
    """Tell ``caller`` to hang up the attempt's call once the run stops, while the block runs."""
    stop = attempt.context.stop
    if stop is None:
        yield
        return
    done = threading.Event()

    def watch() -> None:
        # Told again until the call ends, so a call that had not begun when the run stopped
        # hangs up as it begins.
        while not done.wait(STOP_WATCHED_SECONDS):
            if stop.is_set():
                caller.hang_up(attempt.name)

    watcher = threading.Thread(target=watch, name="spoken-stop-watcher", daemon=True)
    watcher.start()
    try:
        yield
    finally:
        done.set()
        watcher.join()


def failed_turn(failed: FailedSide) -> dict[str, Any]:
    """The turn a failure ends a call on."""
    return {"sender": failed.sender, "status": FAILED_TURN, "charged_to": failed.charged_to,
            "reason": failed.reason, "text": None, "calls": [], "done": True}
