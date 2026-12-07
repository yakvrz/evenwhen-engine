"""An episode as it was recorded: its turns and its snapshots, read by the
package's declarations.

An episode is recorded as its turns, in order — the counterpart's messages,
and the agent's responses, each its calls and then its text — and its
snapshots of the records: one at the start, one after each response and one
at the end. :class:`Recorded` types the episode's values once — the calls'
arguments and results by their tools' schemas in ``TOOLS``, and each
snapshot by ``RECORDS`` — and hands every run lists and records of its own,
so no run sees what an earlier one changed. It holds them with their keys
sorted at every depth, whatever order the file they were read from wrote them
in, so a conversation reads the same, to a page and to a requirement's code,
wherever it is kept.

A snapshot shows a point when no call between them could have changed the
records, and a call to a tool declared ``read_only`` never could; of the
snapshots that show a point, the nearest is read, the earlier of two as near.
A read no snapshot shows stops the run
(:class:`~evenwhen.authoring.reading.Stopped`).

A spoken episode is recorded as the turns its timing makes, each with its
timing (`package/spoken.py`), and its snapshots stand where they were taken:
after the calls made before each was taken, and before those made after.

Where a loaded package built it (:meth:`~evenwhen.package.loaded.Package.recorded`), what the
package's code reads of the episode, each rule's run, each metric and whether each call
succeeded, comes from the package's host (:class:`~evenwhen.package.host.Reads`), and no function
of the package's is held here. Where the host builds it to run the package's code on, the tools
hold their ``succeeded_when``.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from evenwhen.authoring.conversation import (
    Call,
    Conversation,
    Instructions,
    Message,
    Response,
    Timing,
    whole,
)
from evenwhen.authoring.reading import Stopped
from evenwhen.authoring.reply import AGENT_SENDER
from evenwhen.authoring.values import fitted, held, typed
from evenwhen.core.endings import SNAPSHOT_FAILED, cut_off
from evenwhen.core.endings import ended as ended_of
from evenwhen.core.json_contracts import sorted_keys
from evenwhen.core.report_format import counted
from evenwhen.package.spoken import snapshot_points, unmarked

#: Why a call the test truncated has no end its code can read: the read stops
#: the run, which leaves what it comes to past the read on can't tell.
END_NOT_KNOWN = ("the conversation was truncated before it ended, so when it would have ended is "
                 "not known")

#: Why the agent's voice can't be compared across a spoken conversation whose
#: recording isn't at hand: the read stops the run.
NO_RECORDING = ("the conversation's recording isn't at hand, so the agent's voice can't be "
                "compared across it")
#: Why the language the agent speaks can't be identified on a spoken
#: conversation whose recording isn't at hand: the read stops the run.
NO_RECORDING_FOR_LANGUAGE = ("the conversation's recording isn't at hand, so the language the "
                             "agent speaks can't be identified in it")
#: Why the words the agent spoke where it said a number can't be heard on a spoken
#: conversation whose recording isn't at hand: the read stops the run.
NO_RECORDING_FOR_NUMBERS = ("the conversation's recording isn't at hand, so how the agent said "
                            "its numbers can't be heard in it")
#: Why where the person is making sound can't be read on a spoken conversation whose
#: recording isn't at hand: the read stops the run.
NO_RECORDING_FOR_SOUND = ("the conversation's recording isn't at hand, so where the person was "
                          "making sound can't be read from it")


class Recorded:
    """One episode as it was recorded: its turns, its snapshots and the
    package's declarations they are read by, its turns' and its snapshots' keys
    sorted at every depth (:func:`~evenwhen.core.json_contracts.sorted_keys`).
    Every page is written from one of these, so none can rest on the key order of
    the file an episode was read from.

    ``turns`` are the episode's in order, each ``{"sender", "text",
    "calls"}``: the counterpart's a message, the agent's a response and its
    calls, each ``{"name", "arguments", "result", "error"}`` and, on a
    spoken episode, ``"at"``, when it was made, with the
    ``"instructions"`` the operator gave the agent for it and the
    ``"tools"`` it was given. A turn of the
    counterpart's with no text is its stop, which ends the episode and is no
    message: nothing the counterpart did not say stands on the line. A turn
    of a spoken episode also holds its timing, ``started``, ``ended``,
    ``silence_before`` and ``overlaps``.
    ``snapshots`` are the records at the start, after each response and at
    the end, or, where ``end`` is false, none at the end, the last showing
    the records there; or, where ``taken_at`` is given, each before the
    point of the line it names, the first at the start and the last at the
    end. ``tools``
    is ``TOOLS`` and ``schema`` is ``RECORDS``. ``ended`` is when a spoken
    episode ended, in seconds from its start: how long its recording
    lasts. ``turn_silence`` is the silence, in seconds, that ended each
    utterance of a spoken episode, the package's voice endpoint's, where it
    has one. ``cut_off`` is how the test truncated its conversation before it
    ended (:func:`~evenwhen.core.endings.cut_off`), None where it ended of
    its own accord: a call truncated has no end its code can read
    (:data:`END_NOT_KNOWN`). ``ending`` is how it ended of its own accord,
    who ended it and when (:func:`~evenwhen.core.endings.ended`), None where
    it was cut off or its row doesn't say."""

    def __init__(self, turns: Sequence[Mapping[str, Any]], snapshots: Sequence[Any],
                 tools: Mapping[str, Mapping[str, Any]], schema: Mapping[str, Any],
                 taken_at: Sequence[int] | None = None,
                 ended: float | None = None, end: bool = True) -> None:
        self.turns = tuple(sorted_keys(turn) for turn in turns
                           if turn.get("sender") == AGENT_SENDER
                           or isinstance(turn.get("text"), str))
        #: A spoken episode's ``speech``, as its row holds it, and its
        #: recording's tracks, each by its speaker, where they are known.
        self.speech: Mapping[str, Any] | None = None
        self.tracks: dict[str, Path] = {}
        #: The silence that ended each utterance of a spoken episode, in
        #: seconds, where the package's voice endpoint gives it.
        self.turn_silence: float | None = None
        #: When a spoken episode ended, in seconds from its start.
        self.ended = ended
        #: How the test cut the conversation off before it ended, where it
        #: did (:func:`~evenwhen.core.endings.cut_off`).
        self.cut_off: Mapping[str, Any] | None = None
        #: How the conversation ended of its own accord, where it did and its
        #: row says (:func:`~evenwhen.core.endings.ended`).
        self.ending: Mapping[str, Any] | None = None
        #: What Evenwhen's side reads from a spoken episode's recording: worked out there
        #: (:class:`~evenwhen.package.recording_readings.RecordingReadings`), or fetched from the
        #: record of calls on the developer's side
        #: (:class:`~evenwhen.package.fetched_readings.FetchedReadings`).
        self.readings: Any = None
        #: The evidence the pages of the episode share, by the names they use and what
        #: the package's requirements are given, and each requirement's page, by what the
        #: judge is asked of it and the same, kept so each is written once however many
        #: requirements, or passes, ask it (:func:`~evenwhen.evaluation.judge_pages.page_for`).
        self.evidence: dict[tuple[Any, ...], Any] = {}
        self.pages: dict[tuple[Any, tuple[Any, ...]], Any] = {}
        #: What the package's code reads of the episode, asked of the package's host, where a
        #: loaded package built it (:class:`~evenwhen.package.host.Reads`).
        self.reads: Any = None
        self.tools = tools
        self.schema = schema
        self.snapshots = tuple(sorted_keys(one) for one in snapshots)
        #: Each snapshot typed by ``RECORDS``, as it is first read.
        self._typed: dict[int, Any] = {}
        #: Each call's arguments and result typed by its tool's schemas, by the
        #: call's number and the part, as it is first made.
        self._sent: dict[tuple[int, str], Any] = {}
        #: For each point on the line, whether a call there could change the
        #: records: any call but one to a tool the package declares ``read_only``, so a
        #: call to a tool it doesn't declare is taken as one that could.
        self.changing: list[bool] = []
        #: Where each snapshot was taken: before the point of that number.
        self.taken_at: list[int] = [0]
        #: Each call by its point: its number and the tool it names.
        self.calls_at: dict[int, tuple[int, str]] = {}
        for turn in self.turns:
            if turn.get("sender") != AGENT_SENDER:
                self.changing.append(False)
                continue
            for call in turn.get("calls") or ():
                name = str(call.get("name") or "")
                self.calls_at[len(self.changing)] = (len(self.calls_at) + 1, name)
                self.changing.append(self.tools.get(name, {}).get("read_only") is not True)
            self.changing.append(False)
            self.taken_at.append(len(self.changing))
        if end:
            self.taken_at.append(len(self.changing))
        if taken_at is not None:
            if len(self.snapshots) != len(taken_at):
                raise ValueError(f"a conversation has {len(self.snapshots)} snapshots but says "
                                 f"where {len(taken_at)} were taken")
            self.taken_at = list(taken_at)
        elif len(self.snapshots) != len(self.taken_at):
            raise ValueError(f"a conversation with {counted(len(self.taken_at) - 2, 'response')} "
                             f"should have {len(self.taken_at)} snapshots (at the start, after "
                             f"each response and at the end), not {len(self.snapshots)}")

    def conversation(self) -> Conversation:
        """The episode's values, in lists and records of their own; a spoken
        turn's text without the mark over speech no word was heard of
        (:func:`~evenwhen.package.spoken.unmarked`)."""
        happenings: list[Message | Response] = []
        calls = 0
        succeeded = self.reads.succeeded() if self.reads is not None else None
        for turn in self.turns:
            text = turn.get("text") if isinstance(turn.get("text"), str) else ""
            if self.speech is not None:
                text = unmarked(text)
            if turn.get("sender") != AGENT_SENDER:
                happenings.append(Message(text, _timing(turn)))
                continue
            made = []
            for reported in turn.get("calls") or ():
                calls += 1
                made.append(self._call(reported, calls,
                                       None if succeeded is None else succeeded[calls - 1]))
            told = turn.get("instructions") if isinstance(turn.get("instructions"), str) else ""
            happenings.append(Response(text, made, Instructions(told, turn.get("tools") or ()),
                                       _timing(turn)))
        return whole(happenings, self.ended,
                     END_NOT_KNOWN if self.cut_off is not None and self.ended is not None
                     else "")

    def run_of(self, requirement: str) -> Any:
        """What the requirement named ``requirement`` met when its code ran on the episode, its
        :class:`~evenwhen.package.running.Run` or :class:`~evenwhen.package.running.Fault`, as
        the package's host read it."""
        if self.reads is None:
            raise RuntimeError("this conversation was not built by a loaded package, so no "
                               "rule's code can be run on it")
        return self.reads.of((requirement,)).runs[requirement]

    def _call(self, reported: Mapping[str, Any], number: int,
              succeeded: bool | Exception | None) -> Call:
        """One call as the language holds it, as the agent reported it: its arguments and
        result typed by its tool's schemas where the package declares the tool, and as
        reported where it doesn't; and whether it succeeded, ``succeeded``, as the package's
        host read it, where it is given: by the tool's ``succeeded_when``, and for a tool the
        package doesn't declare, by whether the agent reported an error."""
        subject = f"call {number}"
        name = str(reported.get("name") or "")
        made = reported.get("at")
        at = float(made) if isinstance(made, (int, float)) and not isinstance(made, bool) \
            else None
        tool = self.tools.get(name, {})
        error = reported.get("error")
        for part in ("arguments", "result"):
            if (number, part) not in self._sent:
                self._sent[number, part] = _as_sent(reported.get(part), tool.get(part))
        return Call(
            name=name,
            arguments=held(self._sent[number, "arguments"], tool.get("arguments"), subject,
                           ("arguments",)),
            result=held(self._sent[number, "result"], tool.get("result"), subject,
                        ("result",)),
            error=str(error) if error else "",
            succeeded_when=tool.get("succeeded_when"), succeeded=succeeded, at=at)

    def agent_voice(self) -> tuple[Any, ...]:
        """Each utterance of the agent's with how closely its voice matches the rest of its
        speech in the call, as Evenwhen's side reads it from the recording
        (`package/recording_readings.py`); none where the episode keeps no speech, as a text one
        does. Where the recording isn't at hand, the read stops the run (:data:`NO_RECORDING`)."""
        if self.speech is None:
            return ()
        if self.readings is None:
            raise Stopped(NO_RECORDING)
        return self.readings.agent_voice()

    def agent_language(self) -> tuple[Any, ...]:
        """Each window of the agent's utterances long enough to identify, with the probability
        of each language in it, as Evenwhen's side reads it from the recording; none where the
        episode keeps no speech. Where the recording isn't at hand, the read stops the run
        (:data:`NO_RECORDING_FOR_LANGUAGE`)."""
        if self.speech is None:
            return ()
        if self.readings is None:
            raise Stopped(NO_RECORDING_FOR_LANGUAGE)
        return self.readings.agent_language()

    def agent_numbers(self) -> tuple[Any, ...]:
        """Each number of four or more digits the agent said, with the words heard there, as
        Evenwhen's side reads it from the recording; none where the episode keeps no speech.
        Where the recording isn't at hand, the read stops the run
        (:data:`NO_RECORDING_FOR_NUMBERS`)."""
        if self.speech is None:
            return ()
        if self.readings is None:
            raise Stopped(NO_RECORDING_FOR_NUMBERS)
        return self.readings.agent_numbers()

    def agent_filled(self) -> tuple[tuple[float, float], ...]:
        """Each stretch of the agent's track the line filled with silence
        because the agent's audio had not arrived, ``(started, ended)`` in
        seconds from the episode's start, as its speech keeps them; none where
        the episode keeps no speech, as a text one does."""
        if self.speech is None:
            return ()
        return tuple((float(started), float(ended))
                     for started, ended in self.speech["agent_filled"])

    def person_sound(self) -> tuple[tuple[float, float], ...]:
        """Each stretch of the counterpart's track that holds speech, ``(started, ended)`` in
        seconds from the episode's start, as Evenwhen's side reads it from the recording; none
        where the episode keeps no speech. Where the track isn't at hand, the read stops the run
        (:data:`NO_RECORDING_FOR_SOUND`)."""
        if self.speech is None:
            return ()
        if self.readings is None:
            raise Stopped(NO_RECORDING_FOR_SOUND)
        return self.readings.person_sound()

    def showing(self, point: int) -> int | None:
        """Which snapshot shows the records at ``point``: the nearest taken with
        no call that could change them between, the earlier of two as near;
        None where none is."""
        shown = [(abs(taken - point), at) for at, taken in enumerate(self.taken_at)
                 if not any(self.changing[min(taken, point):max(taken, point)])]
        return min(shown)[1] if shown else None

    def hiding(self, point: int, *, before: bool) -> str:
        """The call that keeps the nearest snapshot on one side of ``point``
        from showing the records there, by its number and its tool: the last
        that could change them after the snapshot before it, or the first
        before the snapshot after it."""
        if before:
            since = max(taken for taken in self.taken_at if taken <= point)
            at = max(at for at in range(since, point) if self.changing[at])
        else:
            until = min(taken for taken in self.taken_at if taken > point)
            at = min(at for at in range(point, until) if self.changing[at])
        number, name = self.calls_at[at]
        return f"call {number} ({name})"

    def state(self, at: int, subject: str) -> Any:
        """One snapshot, typed by ``RECORDS``, its reads kept under
        ``subject``. The snapshot at the start, taken before the agent acted,
        that ``RECORDS`` does not allow is a fault in the package, whose
        ``snapshot`` took it. A later one is read as it was taken where it
        does not fit, as a call's value is as the agent sent it: what the
        agent left in the records is evidence, whatever ``RECORDS`` foresaw."""
        if at not in self._typed:
            if at:
                self._typed[at] = fitted(self.snapshots[at], self.schema)
            else:
                try:
                    self._typed[at] = typed(self.snapshots[at], self.schema)
                except ValueError as why:
                    raise ValueError("the snapshot at the start doesn't fit RECORDS: "
                                     f"{why}") from None
        return held(self._typed[at], self.schema, subject)


def as_recorded(row: Mapping[str, Any], snapshots: Sequence[Any],
                tools: Mapping[str, Mapping[str, Any]], schema: Mapping[str, Any],
                run: Path | None = None, turn_silence: float | None = None) -> Recorded:
    """One episode a run played, ``row`` its row of the run's episodes, as it
    was recorded: its turns that were accepted, in order, and ``snapshots``,
    its snapshots in the order they were taken, read by ``TOOLS`` and
    ``RECORDS``; on a spoken episode, each snapshot where it was taken
    (:func:`~evenwhen.package.spoken.snapshot_points`), when it ended, the
    length of its recording's longer track, and its ``speech``,
    its recording's tracks found under ``run``, the run's directory, and
    ``turn_silence``, the silence that ended each of its utterances; and
    how the test truncated its conversation, where it did
    (:func:`~evenwhen.core.endings.cut_off`), or else who ended it and when
    (:func:`~evenwhen.core.endings.ended`). Where a snapshot of the
    operator's systems failed, it holds what came before
    (:func:`judged_turns`), and a call ends when the last snapshot was
    taken."""
    turns = judged_turns(row)
    speech = row.get("speech")
    cut = cut_off(row)
    unread = cut is not None and cut["by"] == SNAPSHOT_FAILED
    taken_at = snapshot_points(turns, speech["snapshots"]) if speech else None
    ending = ended_of(row) if cut is None else None
    ended = ((cut["at"] if unread else
              max(float(held["seconds"]) for held in speech["recordings"].values()))
             if speech else None)
    recorded = Recorded(turns, snapshots, tools, schema, taken_at, ended, end=not unread)
    recorded.cut_off = cut
    recorded.ending = ending
    recorded.speech = sorted_keys(speech)
    recorded.turn_silence = turn_silence if speech else None
    if speech and run is not None:
        recorded.tracks = {speaker: Path(run) / held["path"]
                           for speaker, held in speech["recordings"].items()}
    return recorded


def judged_turns(row: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """The turns of the episode ``row`` holds that its judging reads: those
    accepted. Where a snapshot of the operator's systems failed after the
    agent replied (``snapshot_failed``), the records after the last
    snapshot taken were never read, so what the agent did after it is not
    weighed against them: in writing, the turns before the response the
    failed snapshot was to follow, the last snapshot showing the records at
    the end; on a call, the turns over by when the last snapshot was taken,
    each with the calls made by then."""
    turns = [turn for turn in row.get("turns") or () if turn.get("status") == "accepted"]
    if row.get("stop_reason") != SNAPSHOT_FAILED:
        return turns
    speech = row.get("speech")
    if speech is not None:
        last = float(speech["snapshots"][-1])
        kept = []
        for turn in turns:
            ended = turn.get("ended")
            calls = [call for call in turn.get("calls") or ()
                     if call.get("at") is None or float(call["at"]) <= last]
            if (float(ended) <= last) if ended is not None else bool(calls):
                kept.append({**turn, "calls": calls} if "calls" in turn else turn)
        return kept
    # A snapshot is taken at the start, then after each response.
    shown = int(row.get("snapshots") or 0) - 1
    kept = []
    for turn in turns:
        if turn.get("sender") == AGENT_SENDER:
            if shown == 0:
                break
            shown -= 1
        kept.append(turn)
    return kept


def _timing(turn: Mapping[str, Any]) -> Timing | None:
    """A turn's timing, where it is an utterance of a spoken episode."""
    if turn.get("started") is None:
        return None
    return Timing(turn["started"], turn["ended"], turn.get("silence_before"),
                  tuple((one[0], one[1]) for one in turn.get("overlaps") or ()))


def _as_sent(value: Any, schema: Any) -> Any:
    """A call's value typed by its tool's schema, or as the agent sent it
    where the schema does not allow it."""
    try:
        return typed(value, schema)
    except ValueError:
        return value
