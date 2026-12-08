"""The reading a requirement's run is under: what the words ask of the one
conversation a run reads.

A package imports its words once, at load, and runs each requirement once
per conversation, so ``conversation``, ``records``, ``changes``, ``check`` and
``judge`` are the same objects on every conversation and learn which one they read
here. The engine sets a :class:`Reading` for the length of one run of a
requirement's function; a word used while none is set is used outside a
requirement's run, which is a fault in the package.

The reading also keeps what the run read on the way to each check: the
calls' and the records' fields. The engine's own reads of the same things,
to write the prompt the judge reads or to compare two states of the records,
are made :func:`unrecorded`, so a check's record holds only what the
author's code read.
"""
from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, NamedTuple, Protocol


class Where(NamedTuple):
    """Where in the package's code a word was used: its file, and the first
    and last lines of the call."""

    file: str
    line: int
    end_line: int


class Reading(Protocol):
    """What the words ask of the conversation one run reads."""

    #: The conversation whole: every response and message, in order.
    conversation: Any
    #: The package's ``RECORDS``.
    schema: Mapping[str, Any]

    def records(self, point: tuple[str, Any]) -> Any:
        """The records as they stood at ``point``: ``("before", x)``,
        ``("after", x)`` or ``("at", "start" | "end")``."""

    def check(self, truth: bool, where: Where) -> None:
        """Record one check."""

    def judge(self, where: Where, events: tuple[str, ...] = (), found: str = "") -> None:
        """Record that the run reached ``judge()`` at ``where``; with ``events``,
        each by the name a check's record gives it, handing on the moment the code
        found in them, and ``found``, what it measured there."""

    def agent_voice(self) -> Sequence[Any]:
        """Each utterance of the agent's on a spoken conversation, by the
        transcriber's word times, in order, with its ``started``, its ``ended``,
        its ``similarity``: how closely its voice matches the rest of the
        agent's speech in the call, as a cosine similarity, None where it isn't
        compared, and the ``windows`` of a long utterance, each with its own
        ``started``, ``ended`` and ``similarity``; none on a text conversation."""

    def agent_language(self) -> Sequence[Any]:
        """Each window of the agent's utterances long enough to identify, on a
        spoken conversation, in order, with its ``utterance``, numbered among
        the agent's utterances from 1, its ``started``, its ``ended`` and its
        ``languages``: the probability of each language in it, by name; none on
        a text conversation."""

    def agent_numbers(self) -> Sequence[Any]:
        """Each number of four or more digits the agent said on a spoken
        conversation, by the transcriber's words, in order, with its
        ``started``, its ``ended``, its words as the transcriber wrote them,
        ``transcribed``, its ``digits``, the agent's words just ``before`` it,
        the words a speech recogniser ``heard`` on the agent's track around it,
        and the ``words`` of those that say the number, None where they don't
        hold it; none on a text conversation."""

    def agent_filled(self) -> Sequence[tuple[float, float]]:
        """Each stretch of the agent's track on a spoken conversation that the
        line filled with silence because the agent's audio had not arrived,
        ``(started, ended)`` in seconds from the conversation's start, in
        order; none on a text conversation."""

    def person_sound(self) -> Sequence[tuple[float, float]]:
        """Each stretch of the person's track on a spoken conversation that holds
        speech, frame by frame, ``(started, ended)`` in seconds from the
        conversation's start, in order; none on a text conversation."""

    def ended_by(self) -> str | None:
        """Who ended the conversation: ``"agent"`` or ``"simulated_user"``, the
        side that said it was done or hung up; None where it ended some other
        way, as when the line went silent or the test stopped it."""

    def read(self, subject: str, path: tuple[Any, ...], value: Any, *, whole: bool,
             missing: bool, items: int | None, fields: int | None) -> None:
        """Keep one read of a field on the way to the next check: its value,
        or that it is ``missing``; a list or a record read ``whole``, once,
        by its value or by how many ``items`` or ``fields`` it holds."""


class Stopped(BaseException):
    """What stops a run: a read the conversation cannot answer, the records at a
    point no snapshot shows, or when a truncated conversation would have
    ended. A ``BaseException``, so the author's ``except Exception`` does
    not catch it."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class Unsettled(Stopped):
    """What ``cant_tell(found)`` stops a run with: the rule's code measured where the rule applies,
    and what it measured can't settle it."""


_CURRENT: ContextVar[Reading | None] = ContextVar("reading", default=None)
_UNRECORDED: ContextVar[bool] = ContextVar("unrecorded", default=False)


def current(word: str) -> Reading:
    """The reading the run in progress is under. ``word`` names what asks,
    for the fault a use outside a run is."""
    held = _CURRENT.get()
    if held is None:
        raise RuntimeError(f"{word} can only be used inside a rule's function, which runs on a "
                           "conversation")
    return held


@contextmanager
def reading(held: Reading) -> Iterator[None]:
    """Run what the block runs under ``held``."""
    token = _CURRENT.set(held)
    try:
        yield
    finally:
        _CURRENT.reset(token)


@contextmanager
def unrecorded() -> Iterator[None]:
    """Read what the block reads without keeping it as evidence: a check keeps
    each field the rule's code read since the check before it, and reads made
    inside ``with unrecorded():`` are left out. Use it for reads that only find
    where a rule applies, so a check's record holds what it compared."""
    token = _UNRECORDED.set(True)
    try:
        yield
    finally:
        _UNRECORDED.reset(token)


def recording() -> bool:
    """Whether a read made now is the author's and is kept: a run is in
    progress, and the engine is not reading for itself."""
    return _CURRENT.get() is not None and not _UNRECORDED.get()


def noted(subject: str, path: tuple[Any, ...], value: Any = None) -> None:
    """Keep ``value`` as evidence of the next check, as a read of ``subject``
    at ``path``, such as ``noted("agent speech", ("pace",), 182.5)``: what the
    rule's code worked out from the conversation, which a check's record would
    not otherwise show. Inside ``with unrecorded():`` it keeps nothing."""
    keep_read(subject, path, value)


def keep_read(subject: str, path: tuple[Any, ...], value: Any = None, *, whole: bool = False,
              missing: bool = False, items: int | None = None,
              fields: int | None = None) -> None:
    """Keep one read of the author's, where a run is in progress: a field's
    value, or that it is ``missing``; or a list or a record read ``whole``,
    by its value or by how many ``items`` or ``fields`` it holds."""
    held = _CURRENT.get()
    if held is not None and not _UNRECORDED.get():
        held.read(subject, path, value, whole=whole, missing=missing, items=items,
                  fields=fields)
