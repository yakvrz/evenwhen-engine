"""A call's turns, made once it has ended from its timing and the words heard in it, and the
agent's spans placed on them: each span on the call's clock through the agent's clock offset, the
calls and instructions they record, and what each of the agent's turns takes of them.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from evenwhen.authoring.reply import AGENT_SENDER
from evenwhen.core.transcript import marked
from evenwhen.episodes import DONE
from evenwhen.episodes.traces import (
    Span,
    calls_of,
    fault_marks_of,
    instructions_of,
    model_calls_of,
    services_of,
    tools_of,
)
from evenwhen.package.spoken import made_in, spoken_turns


def on_the_line(at: float, offset: float, began: float) -> float:
    """A moment on the agent's clock, its Unix time in seconds, as seconds
    from the episode's start by the player's clock: the agent's clock is
    ``offset`` ahead of the player's, and the episode started at its Unix
    time ``began``."""
    return round(at - offset - began, 3)


def from_spans(spans: Sequence[Span], offset: float, began: float
               ) -> tuple[list[tuple[float, Span]], list[dict[str, Any]],
                          list[dict[str, Any]]]:
    """What the agent's spans say of a spoken episode, each span placed on
    the line through the clock offset (:func:`on_the_line`): the spans by
    when each started, the calls they record, each with ``at``, and the
    instructions, each ``{"text", "tools", "at"}``."""
    timed = [(on_the_line(span.start / 1e9, offset, began), span)
             for span in sorted(spans, key=lambda span: span.start)]
    calls = [{**call, "via": "otel", "at": at} for at, span in timed
             for call in calls_of([span])]
    told = [{"text": instructions_of([span]), "tools": tools_of([span]), "at": at}
            for at, span in timed if instructions_of([span]) or tools_of([span])]
    return timed, calls, told


def spanned(turns: Sequence[dict[str, Any]], timed: Sequence[tuple[float, Span]],
             trace: str) -> None:
    """Put on each of the agent's turns the episode's ``traceparent``, and
    how many of its spans arrived, the services they came from, the model
    calls they record and, where any carries one, the marks a mutant set where
    its changed code ran: each span on the agent's utterance it started in, as
    a call is placed (:func:`~evenwhen.package.spoken.made_in`), and those
    after the last on the agent's last turn."""
    agents = [turn for turn in turns if turn["sender"] == AGENT_SENDER]
    uttered = [turn for turn in agents if turn["started"] is not None]
    held: dict[int, list[Span]] = {id(turn): [] for turn in agents}
    for at, span in timed:
        number = made_in(uttered, at)
        into = uttered[number] if number is not None else agents[-1] if agents else None
        if into is not None:
            held[id(into)].append(span)
    for turn in agents:
        mine = held[id(turn)]
        turn.update(traceparent=trace, spans=len(mine), services=services_of(mine),
                    model_calls=model_calls_of(mine))
        marks = fault_marks_of(mine)
        if marks:
            turn["fault_ran"] = marks


def turns_of(spoken: Sequence[Mapping[str, Any]], read: Sequence[Mapping[str, Any]],
             retried: Sequence[Mapping[str, Any]], calls: Sequence[Mapping[str, Any]],
             told: Sequence[Mapping[str, Any]], ended: tuple[str, str | None]
             ) -> list[dict[str, Any]]:
    """The turns a spoken episode's ``spoken`` utterances make
    (:func:`~evenwhen.package.spoken.spoken_turns`), from ``read``, the words its turns read,
    marked where a stretch heard again in ``retried`` gave none, with the agent's ``calls`` and
    the instructions it reported, ``told``; the agent's last marked ``done`` where ``ended``, the
    stop's reason and who stopped, is the agent's ``done``."""
    turns = spoken_turns(spoken, marked(read, retried), calls, told)
    if ended == (DONE, AGENT_SENDER):
        last = [turn for turn in turns if turn["sender"] == AGENT_SENDER]
        if last:
            last[-1]["done"] = True
    return turns
