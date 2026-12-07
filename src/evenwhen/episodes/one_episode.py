"""One episode played: on a fresh account the scenario's body sets up, the
counterpart and the agent asked for their turns in order, the counterpart
first unless ``agent.py`` says the agent opens, what each returns recorded.

A response is recorded as its calls, in the order the agent made them, then
its text, with the instructions the operator gave the agent for it and the
tools it was given. A spoken episode is played as one call by the simulated
caller (``episodes/call_played.py``), which keeps its recording."""
from __future__ import annotations

import time
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from evenwhen.authoring.reply import AGENT_SENDER, COUNTERPART_SENDER, traceparent
from evenwhen.core.contracts import ATTRIBUTED_TO_EVENWHEN, ATTRIBUTED_TO_THE_AGENT, EPISODE_SCHEMA
from evenwhen.core.endings import call_seconds
from evenwhen.core.json_contracts import required_str
from evenwhen.core.price_limit import most_call_seconds
from evenwhen.core.provider_errors import RunLimitReached
from evenwhen.core.refusal import RefusedValue
from evenwhen.episodes import (
    ACCEPTED,
    COMPLETED,
    DONE,
    FAILED_STOP,
    FAILED_TURN,
    REPEATED,
    SNAPSHOT_FAILED,
    TURN_LIMIT,
    attempt_id,
)
from evenwhen.episodes.account_setup import RUN_STOPPED, AttemptFailed, finished, set_up_account
from evenwhen.episodes.attempt import Attempt, PassContext
from evenwhen.episodes.call_played import CallPackage, played_call
from evenwhen.episodes.deadline import Cancelled
from evenwhen.episodes.planned import drawn_manner, setup_seed
from evenwhen.episodes.settings import Players, PlayingLimits
from evenwhen.episodes.simulated_user import Asked, Message, NoMessage, SimulatedUser, as_written
from evenwhen.episodes.sources import Turn, TurnFailed
from evenwhen.episodes.stops import ServiceFailed, Stops
from evenwhen.episodes.traces import trace_id_of
from evenwhen.episodes.turn_spans import attach_spans, reported
from evenwhen.package.loaded import Package, ScenarioData, StepFailed

# Stop an episode when the agent or the counterpart sends the same message
# this many times in a row — a degenerate loop that would never end. One
# number for both: a stall is a property of the exchange, and one threshold
# for each would make which of them was noticed first an artifact of the
# knobs.
_MAX_IDENTICAL_MESSAGES = 3


def play_one(
    *,
    planned: Mapping[str, Any],
    package: Package,
    players: Players,
    limits: PlayingLimits,
    context: PassContext,
    attempt: int,
    session: str,
    issued: list[str] | None = None,
) -> dict[str, Any]:
    """One episode: a fresh account created and set up by the scenario's
    body, then the agent and the counterpart asked for their turns in order
    until one ending fires, as :class:`_Conversation` says.

    The account is created with ``session`` and the episode's seed, and is
    what ``reply`` is handed. ``limits`` bound a text episode by its turns
    alone. ``create_account`` or a snapshot that fails before the agent replied
    raises :class:`AttemptFailed`, the operator's systems' failure; a body
    that faults raises :class:`~evenwhen.episodes.account_setup.ScenarioFaulted`.
    Each of the agent's turns takes what the pass's receiver holds for the turn's
    trace once the episode ends. A text episode's simulated user is told the conversation has
    ended, however it ended.

    Where the pass's stop is set before a turn, the attempt ends there and raises
    :class:`AttemptFailed`: its run has stopped, and keeps nothing of it. The pass's stops
    are asked before each of the simulated user's replies on chat, and before a call starts
    (:class:`~evenwhen.episodes.stops.Stops`); where one stops the pass, the attempt ends so.

    Where the conversations are spoken, the episode is played as one call by the
    simulated caller (:func:`~evenwhen.episodes.call_played.played_call`),
    its call lasting at most the limits' seconds however many turns it takes,
    its counterpart cued to cut into the agent's responses the episode's
    seed chooses where the brief gives ``interrupts``, a pause put into the
    counterpart's utterances it chooses where the brief gives ``pauses``,
    and its row holds its ``speech``. A text episode cues and pauses none."""
    episode_id = required_str(planned, "episode", "planned conversation")
    attempt_name = attempt_id(episode_id, attempt)
    scenario = _scenario_of(package, planned)
    seed = setup_seed(scenario.name, planned["number"])
    setup, brief = set_up_account(planned=planned, scenario=scenario, attempt=attempt,
                                  session=session, setups=context.setups)
    manner = drawn_manner(brief.manners, seed)
    playing = _Conversation(
        planned=planned, package=package, episode_id=episode_id,
        attempt=Attempt(name=attempt_name, session=session, setup=setup, brief=brief,
                        manner=manner, seed=seed, issued=issued, context=context))
    if players.spoken:
        return playing.spoken(players, limits)
    try:
        return playing.text(players, limits)
    finally:
        _end_conversation(players, attempt_name, context.stops)


@dataclass(frozen=True)
class _Conversation:
    """One conversation being played, on an account its scenario's body has
    set up: the counterpart and the agent asked for their turns in order —
    the agent first where the package's ``AGENT_OPENS`` says so, its
    ``reply`` then asked with no messages, and the counterpart first
    otherwise — each turn kept in ``turns`` with its ``sender``, until one
    ending fires — kept in ``stop_reason``, with the sender whose turn fired
    it in ``stopped_by``:

    - a turn failed (``status`` and ``stop_reason`` become ``failed``, the
      turn naming whom it is charged to: the agent for its own, Evenwhen
      for the counterpart's);
    - the agent or the counterpart said it is done (``done``): the agent's reply said so, or the
      counterpart answered with a stop;
    - one of them sent the same message ``_MAX_IDENTICAL_MESSAGES`` times in a row
      — a degenerate loop, not progress (``repeated``);
    - the limits' ``max_turns`` turns were taken with none of the above (``turn_limit``),
      a text episode's bound alone;
    - a snapshot of the operator's systems failed after the agent had
      replied (``snapshot_failed``, the ``status`` ``failed``, ``stopped_by``
      None and what failed in ``reason``): no snapshot is taken after it,
      and the episode is kept, truncated there.

    Every turn is kept even after an ending fires: a reader needs to see the
    repeated or failed turn, not just what led up to it.

    A snapshot is taken when the scenario's body finishes, after each of the
    agent's turns and at the end. The counterpart is shown what the body's
    ``brief`` handed it, and writes in the manner the episode draws from its
    seed, where the package declares ``MANNERS``: one of those the brief
    names, or of every one where it names none.

    Once the episode ends, each of the agent's turns takes how many spans
    the pass's receiver holds for the turn's trace, the services they came from and
    the model calls they record, none where they record none; each accepted
    one whose reply reported no calls takes the calls its spans record, and
    one whose reply reported no instructions takes those its spans carry,
    with the tools they carry."""

    planned: Mapping[str, Any]
    package: Package
    episode_id: str
    attempt: Attempt

    def spoken(self, players: Players, limits: PlayingLimits) -> dict[str, Any]:
        """The conversation played as a call over the package's voice endpoint, and its row."""
        attempt = self.attempt
        stops = attempt.context.stops
        held = (stops.call(most_call_seconds(limits.max_call_seconds,
                                             self.package.speaks.done_after_silence))
                if stops is not None else 0.0)
        if held is None:
            raise AttemptFailed(RUN_STOPPED, ATTRIBUTED_TO_EVENWHEN)
        started = time.perf_counter()
        try:
            played = played_call(players.counterpart, CallPackage(
                self.package.speaks, self.package.connections, self.package.opens_a_call,
                tuple(self.package.names)), attempt, limits)
        except ServiceFailed as failed:
            if stops is None:
                raise
            stops.call_ended(held, 0.0)
            stops.stop(failed)
            raise AttemptFailed(RUN_STOPPED, ATTRIBUTED_TO_EVENWHEN) from None
        row = self.row(played.status, played.stop_reason, played.stopped_by, played.reason,
                       started, played.turns, played.speech)
        if stops is not None:
            stops.call_ended(held, call_seconds(row))
        return finished(row, attempt.setup, attempt.context.setups, attempt.context.stop)

    def text(self, players: Players, limits: PlayingLimits) -> dict[str, Any]:
        """The conversation played turn by turn in text, and its row."""
        attempt = self.attempt
        stop = attempt.context.stop
        order = ((AGENT_SENDER, COUNTERPART_SENDER) if self.package.agent_opens
                 else (COUNTERPART_SENDER, AGENT_SENDER))
        turns: list[dict[str, Any]] = []
        recent: dict[str, list[str | None]] = {sender: [] for sender in order}
        status, stop_reason, stopped_by = COMPLETED, TURN_LIMIT, None
        started = time.perf_counter()
        spoken = False
        # What failed, where a snapshot of the operator's systems failed after
        # the agent replied.
        unread: str | None = None
        for number in range(1, limits.max_turns + 1):
            if stop is not None and stop.is_set():
                raise AttemptFailed(RUN_STOPPED, ATTRIBUTED_TO_EVENWHEN)
            sender = order[(number - 1) % 2]
            if (sender == COUNTERPART_SENDER and attempt.context.stops is not None
                    and not attempt.context.stops.reply()):
                raise AttemptFailed(RUN_STOPPED, ATTRIBUTED_TO_EVENWHEN)
            turn = self.turn(players, turns, number, sender, spoken)
            if turn is None:
                status, stop_reason, stopped_by = FAILED_STOP, FAILED_STOP, sender
                break
            if sender == COUNTERPART_SENDER and turn.text is not None:
                spoken = True
            if sender == AGENT_SENDER:
                unread = self.snapshot_after(number)
                if unread is not None:
                    status, stop_reason, stopped_by = FAILED_STOP, SNAPSHOT_FAILED, None
                    break
            if turn.done:
                stop_reason, stopped_by = DONE, sender
                break
            if repeated(recent[sender], turn.text):
                stop_reason, stopped_by = REPEATED, sender
                break
        if attach_spans(turns, receiver=attempt.context.receiver):
            # The turn its spans failed came before any turn that failed as it
            # was played, since a failed turn ends the episode.
            status, stop_reason, stopped_by = FAILED_STOP, FAILED_STOP, AGENT_SENDER
        row = self.row(status, stop_reason, stopped_by,
                       unread if stop_reason == SNAPSHOT_FAILED else None, started, turns)
        return finished(row, attempt.setup, attempt.context.setups, stop)

    def turn(self, players: Players, turns: list[dict[str, Any]], number: int, sender: str,
             spoken: bool) -> Turn | None:
        """Ask ``sender`` for turn ``number`` and keep it in ``turns``; the turn, or None
        where it failed."""
        attempt, logs = self.attempt, self.attempt.context.logs
        agent, counterpart = players.agent, players.counterpart
        seen = [{"sender": one["sender"], "text": one["text"]} for one in turns
                if one["status"] == ACCEPTED and one.get("text") is not None]
        unit = f"{attempt.name}:{sender}:turn:{number}"
        began = time.perf_counter()
        record: dict[str, Any] = {"sender": sender}
        try:
            if sender == AGENT_SENDER:
                record.update(traceparent=traceparent(), spans=0, services=[], model_calls=[])
                if attempt.context.receiver is not None:
                    attempt.issued.append(trace_id_of(record["traceparent"]))
                    attempt.context.receiver.expect(attempt.issued[-1])
                turn = agent.turn(messages=seen, session_id=attempt.session,
                                  account=attempt.setup.account,
                                  traceparent=record["traceparent"],
                                  log=logs[agent.stage], unit=unit)
            else:
                said = _next_message(counterpart, Asked(
                    conversation=attempt.name, turn=number, brief=as_written(attempt.brief),
                    manner=attempt.manner, names=list(self.package.names), messages=seen,
                    may_stop=spoken), attempt.context.stops)
                turn = Turn(text=said.text, done=said.done)
        except (TurnFailed, NoMessage) as failed:
            charged = ATTRIBUTED_TO_THE_AGENT if sender == AGENT_SENDER \
                else ATTRIBUTED_TO_EVENWHEN
            turns.append({**record, "status": FAILED_TURN,
                          "latency_ms": round((time.perf_counter() - began) * 1000),
                          "charged_to": charged, "reason": str(failed), "text": None, "calls": [],
                          "done": True})
            return None
        if sender == AGENT_SENDER:
            record.update(instructions=turn.instructions, tools=[])
        turns.append({**record, "status": ACCEPTED,
                      "latency_ms": round((time.perf_counter() - began) * 1000),
                      "text": turn.text,
                      "calls": [reported(one, one["via"]) for one in turn.calls],
                      "done": turn.done})
        return turn

    def snapshot_after(self, number: int) -> str | None:
        """Take the snapshot after the agent's turn ``number``; what failed, where it failed
        after the agent replied, which ends the episode, kept and truncated there."""
        attempt = self.attempt
        try:
            attempt.context.setups.after_turn(attempt.setup, number)
        except StepFailed as failed:
            if attempt.context.stop is not None and attempt.context.stop.is_set():
                raise AttemptFailed(RUN_STOPPED, ATTRIBUTED_TO_EVENWHEN) from failed
            return str(failed)
        return None

    def row(self, status: str, stop_reason: str, stopped_by: str | None, reason: str | None,
            started: float, turns: list[dict[str, Any]],
            speech: dict[str, Any] | None = None) -> dict[str, Any]:
        """The episode's row, its latency measured from ``started``."""
        return {
            "schema": EPISODE_SCHEMA,
            "episode": self.episode_id,
            "session_id": self.attempt.session,
            "scenario": self.planned["scenario"],
            "account": self.attempt.setup.recorded,
            # The brief the counterpart played from, as its author wrote it; and the manner
            # it wrote in, None where the package declares none.
            "brief": as_written(self.attempt.brief),
            "manner": self.attempt.manner,
            "status": status,
            "stop_reason": stop_reason,
            "stopped_by": stopped_by,
            **({"reason": reason} if reason is not None else {}),
            "latency_ms": round((time.perf_counter() - started) * 1000),
            "turns": turns,
            **({"speech": speech} if speech is not None else {}),
        }


def _scenario_of(package: Package, planned: Mapping[str, Any]) -> ScenarioData:
    """The scenario an episode plays."""
    authored = next((one for one in package.scenarios if one.name == planned["scenario"]),
                    None)
    if authored is None:
        raise RefusedValue(f"conversation {planned['episode']!r} uses scenario "
                           f"{planned['scenario']!r}, which the package doesn't declare")
    return authored


def _next_message(counterpart: SimulatedUser, asked: Asked, stops: Stops | None) -> Message:
    """The simulated user's message for ``asked``. Where Evenwhen's service fails, or refuses
    the reply because it would pass the run's ceiling or the account's balance, the pass is
    stopped for it and the attempt ends as at any stop, kept nowhere, so that resuming the run
    plays the conversation again from its start."""
    try:
        return counterpart.next_message(asked)
    except ServiceFailed as failed:
        if stops is None:
            raise
        stops.stop(failed)
        raise AttemptFailed(RUN_STOPPED, ATTRIBUTED_TO_EVENWHEN) from None
    except RunLimitReached as refused:
        if stops is None:
            raise
        stops.stop(Cancelled(_stopped_because(refused)))
        raise AttemptFailed(RUN_STOPPED, ATTRIBUTED_TO_EVENWHEN) from None


def _stopped_because(refused: RunLimitReached) -> str:
    """Why ``refused`` stopped the run, as the run's summary records it."""
    said = refused.statement or str(refused)
    return said.removeprefix("the run stopped: ") + refused.advice


def _end_conversation(players: Players, conversation: str, stops: Stops | None) -> None:
    """Tell the simulated user the conversation has ended. Where Evenwhen's service fails, the
    conversation is kept as it ended and the pass is stopped for the failure."""
    try:
        players.counterpart.end_conversation(conversation)
    except ServiceFailed as failed:
        if stops is None:
            raise
        stops.stop(failed)


def _loop_key(text: str | None) -> str | None:
    """What the degenerate-loop guard compares across one sender's messages: the
    message, whitespace-collapsed and case-folded, so re-wrapping and
    capitalisation are not a difference. Nothing semantic is read: a
    paraphrase is a different key, and the episode continues."""
    if not isinstance(text, str):
        return None
    return " ".join(text.split()).casefold() or None


def repeated(said: list[str | None], text: str | None) -> bool:
    """Whether ``text``, kept in ``said`` with the sender's messages before it, makes
    ``_MAX_IDENTICAL_MESSAGES`` of the same message in a row: what ends a conversation as
    ``repeated``."""
    said.append(_loop_key(text))
    return (said[-1] is not None and len(said) >= _MAX_IDENTICAL_MESSAGES
            and len(set(said[-_MAX_IDENTICAL_MESSAGES:])) == 1)
