"""Conduct a call: the agent's line (``episodes/agent_line.py``) joined to the
counterpart's live session, the counterpart speaking for itself, as the simulated
caller in the engine's process conducts each call
(``episodes/call_in_process.py``).

The agent's line and the counterpart's session are joined by the line
(``episodes/voice_line.py``).

**The counterpart's session** (:class:`~evenwhen.episodes.seats.LiveSession`)
is opened by the simulated caller, with the brief and the manner the call
drew, which the caller sets in its own instructions. The
agent's line is connected only once the session has started, so the agent is never
called for an episode whose session cannot be started, and the counterpart
is live as the agent is ready. Until the line starts, the session is sent
the line's silence from its start (:class:`~evenwhen.episodes.voice_line.Silence`), so its timeline
runs on wall time whether or not it moves only while it hears audio. Where the
counterpart opens the call, it is given the opening, and told to speak as
the line starts.

**The turns.** Each speaker's utterances are read live from its track as
the clock passes it, against the loudest frame so far, with the hangover
ended at a frame with no sound and held against the other side's speech
(:func:`~evenwhen.package.tracks.hangover_end`) and the one count of
silent frames :func:`~evenwhen.package.tracks.silent_frames` gives for the
endpoint's ``turn_silence``. Each utterance counts as a turn once it is
over, and each of the agent's is given back as it ends
(:class:`~evenwhen.episodes.call_interface.TurnEnded`), the call waiting
until the snapshot after it has been answered. The episode ends
at the agent's ``done`` or normal close, once what it sent has played;
once the counterpart's goodbye has played, :data:`HANG_UP_SECONDS` with
neither speaking after the agent's answer to it, or after the counterpart's
own closing words once the agent has answered, or
:data:`UNANSWERED_GOODBYE_SECONDS` where the agent has not answered, which is
how it hangs up; after the endpoint's ``done_after_silence`` with neither
speaking; once the call has lasted
``--max-call-seconds``; where the answer to one of the agent's turns is that
the snapshot of the operator's systems after it failed, truncated there; or
where the run stops. No count of its turns ends it: a
call is bounded by its length, and ``--max-turns`` bounds a text episode
alone.

**The cues.** Where the scenario's ``brief`` gives ``interrupts``, the
agent's responses are numbered from 1 as the live reading finds each
utterance's first frame of speech, and the counterpart is cued to cut into
each one the episode's seed chooses (:func:`~evenwhen.episodes.planned.cued`)
once it has gone on for :data:`CUE_AFTER_SECONDS`: the session is sent
the caller's ``cut_in``, appended to its instructions, at the first frame
from then on in which the agent is speaking. A response that ends before
then is not cued, and neither is one the counterpart is speaking over at
that moment; either way its number is spent. A cue whose session fails
fails the line, as Evenwhen's.

Where the brief gives ``pauses``, the counterpart's utterances are numbered
from 1 as the live reading finds each one's first frame of speech, and into
each one the episode's seed chooses (:func:`~evenwhen.episodes.planned.paused`)
the line puts the silence the seed draws, 2 to 3 seconds, once the utterance
has gone on for :data:`PAUSE_AFTER_SECONDS`: at the first frame of its track
not yet played that is no louder than the reading's threshold for speech
and has speech laid within the endpoint's ``turn_silence`` after it, a gap
between two of its words, so the rest of what it says plays that much later.
The session is not told: a live voice model does not follow timing written
into its instructions, so the pause is put into its audio. An utterance whose
speech laid so far has no such gap is tried again at each frame, and one that
ends first is not paused; either way its number is spent.

**What is kept.** Once the episode ends, each track is written as a WAV file
in the line's format, the agent's own format kept as ``agent_audio``; its
utterances are read from it by the timing
(:func:`~evenwhen.package.tracks.utterances`), the transcriber hears each
track whole, both at once, a word it
gives that runs on past its utterance by ``turn_silence`` or more ending
where the utterance ends, since a transcriber can put a word's end far past
its speech, over silence and the next utterance, and again each stretch of
its speech no word covers, on its own (:func:`transcribed`),
each cue sent is kept, its moment, the response it was sent for, when the
counterpart next began to speak and whether that was before the response
ended (:func:`answered`), and so is each pause put into the counterpart's
speech, where it was put, the utterance it was put into and how long it
lasts. The turns are made from the timing in ``episodes/call_spans.py``,
with the calls and instructions the agent reported on its line, which the
call gives back, or else its spans. The words the turns read are kept
as ``words``: the agent's the transcriber's, and the counterpart's what its
session said, aligned to the transcriber's words of its track, wherever
that played (:func:`~evenwhen.package.said_words.turn_words`). Each
stretch of the agent's track the line filled with silence because the
agent's audio had not arrived is kept as ``agent_filled``: from where the
clock passed the end of what the agent had sent to its next audio, and from
the end of what it sent to the end of the call; but not the silence after a
``clear``, up to the agent's next audio, which is its own. The session's own two
transcripts, what the counterpart heard and what it said, each fragment on
the episode's clock, are kept beside them: the session's timeline runs from
its start, as long before the line's as the channel took to open, which the
line places on the episode's clock.

**The relay.** The recording is on the clock of the side that reaches the agent: where the
agent's line is carried from another side, the agent's audio, its calls and instructions keep
the times the line placed them at, which the time its messages took to reach this side moved
evenly, and the counterpart's audio, what its session said and the pauses put into it are laid
the relay's round trip later (:meth:`~evenwhen.episodes.voice_line.Line.relay`), as the agent
heard them. The agent's answer times are then what it took to answer; the counterpart's, which
it measured against audio that reached it later, hold the round trip.

A line that cannot be connected, or whose
first frame is not ``ready`` or names a format there is none of, which
closes the session, a frame out of the protocol and a channel closed before
the agent's ``done`` other than by a normal close are the agent's failures;
a line whose close names its failure is that side's, as a call the conducting side
could not place or whose own end of the line failed is Evenwhen's;
a session that cannot be opened, the channel never opened for it, or that
fails, which closes the channel, a sender fallen behind, which closes both,
a session that was to open the call and has said nothing when the silence
would end it, which is closed and recorded as it is, and a transcriber that
still gives nothing to use once the recording has been transcribed again
(:class:`Untranscribed`), are Evenwhen's.
"""
from __future__ import annotations

import concurrent.futures
import contextlib
import hashlib
import math
import re
import threading
import time
from collections.abc import Generator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from evenwhen.authoring.reply import AGENT_SENDER, SIMULATED_USER_SENDER
from evenwhen.core.call_log import CallLog
from evenwhen.core.contracts import (
    ATTRIBUTED_TO_EVENWHEN,
    ATTRIBUTED_TO_THE_AGENT,
    COUNTERPART_STAGE,
    TRANSCRIBER_STAGE,
)
from evenwhen.core.model_clients import LiveSession, Transcription
from evenwhen.episodes import (
    DONE,
    FAILED_STOP,
    HUNG_UP,
    SILENCE,
    SNAPSHOT_FAILED,
    TIME_LIMIT,
)
from evenwhen.episodes.agent_line import AgentLine, Closed
from evenwhen.episodes.call_interface import (
    CallAsked,
    CallEnded,
    FailedSide,
    NotConducted,
    TurnEnded,
)
from evenwhen.episodes.call_transcript import answered, heard_words, on_the_clock, transcribed
from evenwhen.episodes.planned import cued, paused
from evenwhen.episodes.seats import (
    HEARD,
    SAID,
    TRANSCRIBER_SETTINGS,
    SeatFailed,
    Taken,
)
from evenwhen.episodes.voice_channel import CLOSED_EARLY, OPEN_SECONDS
from evenwhen.episodes.voice_line import Line, Silence
from evenwhen.package.spoken import (
    FRAME_BYTES,
    FRAME_SECONDS,
    SAMPLE_RATE,
    SPEECH_FLOOR,
    SPEECH_SHARE,
)
from evenwhen.package.tracks import (
    energies,
    hangover_end,
    seconds_of,
    silent_frames,
    utterances,
    write_track,
)
from evenwhen.runs import artifacts as run_artifacts

#: How the counterpart hangs up: once what its session says it said ends in a
#: goodbye, with at most ``WORDS_AFTER_GOODBYE`` words after it, and that has
#: played, the call ends ``HANG_UP_SECONDS`` after the last speech once the
#: agent has answered it, with neither side speaking, which leaves the agent
#: time to say more; a further goodbye from the counterpart after that answer
#: keeps it answered. Where the agent has not begun to speak since the goodbye
#: began, the call ends ``UNANSWERED_GOODBYE_SECONDS`` after it, long enough
#: for a slow agent to begin its answer. Neither is longer than the endpoint's
#: ``done_after_silence``, which ends the call after a goodbye in other words.
GOODBYE = re.compile(r"\b(?:good\s*-?\s*)?bye\b", re.IGNORECASE)
WORDS_AFTER_GOODBYE = 3
HANG_UP_SECONDS = 3.0
UNANSWERED_GOODBYE_SECONDS = 8.0


#: How a track is transcribed again where the transcriber still fails after
#: its own retries, which back off for seconds: after
#: ``TRANSCRIBED_AGAIN_SECONDS``, up to ``TRANSCRIPTION_ROUNDS`` times in all.
#: The recording is kept, so a failure that lasts up to a minute costs a wait,
#: not the call played again.
TRANSCRIPTION_ROUNDS = 3
TRANSCRIBED_AGAIN_SECONDS = 30.0


#: How long a response of the agent's has gone on when the counterpart is
#: cued to cut into it, in seconds. The live session takes about 2 to 6
#: seconds from a cue to its first words, so a cue sent as a response begins
#: lands after most short replies have ended. On recorded calls, half the
#: agent's utterances lasted under 2.5 seconds, and of those that went on for
#: 2 seconds, about half were still going 4 seconds later.
CUE_AFTER_SECONDS = 2.0

#: How long an utterance of the counterpart's has gone on when a pause is
#: put into it, in seconds, so the pause falls partway through what it says.
PAUSE_AFTER_SECONDS = 1.0


class PlayStopped(Exception):
    """The run stopped while the episode was played."""


class Untranscribed(Exception):
    """A call played and recorded whose transcriber still gave nothing to use
    after every round (:data:`TRANSCRIPTION_ROUNDS`): Evenwhen's failure. The
    call is not played again, since that would pay for the call again to reach
    the same transcriber."""


@dataclass
class Conducting:
    """What one call is conducted with: the simulated caller, on a live session of its own for
    the call; the transcriber that hears its recording; the call logs, by stage; the folder its
    recording is staged in; the event that stops it, set where the run stops; and the answer to
    each of the agent's turns, the snapshot after it taken, None, or why it failed, in order."""

    caller: Any
    transcriber: Transcription
    logs: Mapping[str, CallLog]
    staged: Path
    stop: threading.Event = field(default_factory=threading.Event)
    answers: list[str | None] = field(default_factory=list)


class _Heard:
    """One speaker's speech as the line has played it, read frame by frame
    against the loudest frame so far, as the timing is read: whether each
    frame is speech, and whether it holds no sound at all, where the
    utterance it is in started, and the slot after its last frame of speech
    and that frame's hangover (:func:`~evenwhen.package.tracks.hangover_end`),
    0 where it has said nothing."""

    def __init__(self, speaker: str) -> None:
        self.speaker = speaker
        self.read = 0
        self.loudest = 0.0
        self.frames: list[bool] = []
        self.quiet: list[bool] = []
        self.started: int | None = None
        #: The slot its last utterance started at, kept once it is over.
        self.began: int | None = None
        #: The slot of its last frame of speech.
        self.spoke: int | None = None
        self.last = 0

    def follow(self, line: Line, until: int, others: Sequence[bool] = ()) -> None:
        """Read its track up to the slot ``until``, its hangover held
        against ``others``, the other side's frames (:meth:`end`)."""
        if until > self.read:
            for at, energy in enumerate(energies(line.track(self.speaker, self.read, until)),
                                        start=self.read):
                self.loudest = max(self.loudest, energy)
                speaks = energy > max(SPEECH_FLOOR, SPEECH_SHARE * self.loudest)
                self.frames.append(speaks)
                self.quiet.append(energy == 0.0)
                if speaks:
                    if self.started is None:
                        self.started = self.began = at
                    self.spoke = at
            self.read = until
        self.end(others)

    def end(self, others: Sequence[bool]) -> None:
        """Where its speech ends, against ``others``, whether the other side
        speaks in each frame read of it."""
        if self.spoke is not None:
            self.last = hangover_end(self.spoke, others, self.quiet)


def play_spoken(asked: CallAsked, line_to_agent: AgentLine, conducting: Conducting
                ) -> Generator[TurnEnded, None, CallEnded | NotConducted]:
    """The call ``asked``, conducted as the module says by the caller's live session and heard
    by its transcriber, over ``line_to_agent``, its call lasting at most the limits' seconds, its
    tracks written where ``conducting`` stages them: each of the agent's turns as it ends, and
    then how the call ended. The caller is cued to cut into the share ``interrupts`` gives of the
    agent's responses, those the seed chooses; into none where it is None. A pause is put into
    the share ``pauses`` gives of the caller's utterances the seed chooses; into none where it is
    None. A turn answered with why its snapshot failed ends the call, truncated by the
    operator's systems (``snapshot_failed``), and :class:`PlayStopped` is raised where the call's
    stop is set."""
    caller, conversation = conducting.caller, asked.conversation

    def unplayed(sender: str, reason: str, charged: str) -> NotConducted:
        return NotConducted(FailedSide(sender, reason, charged))

    try:
        live = caller.open(asked.brief, manner=asked.manner, opens=not asked.agent_opens,
                           log=conducting.logs[COUNTERPART_STAGE],
                           unit=f"{conversation}:{SIMULATED_USER_SENDER}:session",
                           wait=OPEN_SECONDS)
    except SeatFailed as failed_seat:
        return unplayed(SIMULATED_USER_SENDER, str(failed_seat), ATTRIBUTED_TO_EVENWHEN)
    with contextlib.ExitStack() as held:
        held.callback(line_to_agent.close)
        line = _joined(live, line_to_agent, asked.reached.hidden)
        if not isinstance(line, Line):
            return unplayed(*line)
        played = _Playing(line=line, asked=asked, conducting=conducting)
        failed: str | None = None
        try:
            ended = yield from played.through()
        finally:
            line.stop()
            lost = played.failed is not None and played.failed[1] == ATTRIBUTED_TO_EVENWHEN
            late, failed = live.close(OPEN_SECONDS,
                                      failed=played.failed[0] if lost else None)
    if failed is not None:
        return unplayed(SIMULATED_USER_SENDER, failed, ATTRIBUTED_TO_EVENWHEN)
    if (ended[0] == SILENCE and not asked.agent_opens
            and not played.heard[SIMULATED_USER_SENDER].last):
        return unplayed(SIMULATED_USER_SENDER,
                        "the simulated user was supposed to open the call, but its session said "
                        f"nothing for {asked.limits.done_after_silence:g} seconds",
                        ATTRIBUTED_TO_EVENWHEN)
    try:
        return played.kept(ended, late=late, origin=live.started - line.began)
    except SeatFailed as failed_seat:
        raise Untranscribed(f"the transcriber failed on the call's recording "
                            f"{TRANSCRIPTION_ROUNDS} times: {failed_seat}") from failed_seat


def _joined(live: LiveSession, line_to_agent: AgentLine,
            hidden: Sequence[str]) -> Line | tuple[str, str, str]:
    """The line joining ``line_to_agent``, connected here, to the counterpart's session
    ``live``, which is sent the line's silence until the line starts; or, the session closed,
    the sender whose side failed, why, and whom it is charged to."""
    silence = Silence(live)
    silence.start()
    try:
        opened = line_to_agent.connect()
    except BaseException:
        live.close(OPEN_SECONDS, failed=silence.stop())
        raise
    lost_waiting = silence.stop()
    if isinstance(opened, str):
        live.close(OPEN_SECONDS, failed=lost_waiting)
        return AGENT_SENDER, opened, ATTRIBUTED_TO_THE_AGENT
    if isinstance(opened, Closed):
        live.close(OPEN_SECONDS, failed=lost_waiting)
        agents = opened.charged_to == ATTRIBUTED_TO_THE_AGENT
        return (AGENT_SENDER if agents else SIMULATED_USER_SENDER, opened.reason or CLOSED_EARLY,
                opened.charged_to)
    if lost_waiting is not None:
        live.close(OPEN_SECONDS, failed=lost_waiting)
        return SIMULATED_USER_SENDER, lost_waiting, ATTRIBUTED_TO_EVENWHEN
    line = Line(line_to_agent, live, hidden, offset=opened.offset, audio=opened.audio,
                opened=opened.opened, pace=silence.pace)
    line.start(silence.ended)
    try:
        live.connected()
    except SeatFailed as failed_seat:
        line.stop()
        live.close(OPEN_SECONDS, failed=str(failed_seat))
        return SIMULATED_USER_SENDER, str(failed_seat), ATTRIBUTED_TO_EVENWHEN
    return line


class _Playing:
    """One spoken episode in play: its turns as the line reads them, the
    cues sent into the agent's responses, the pauses put into the
    counterpart's speech, and what it keeps."""

    def __init__(self, *, line: Line, asked: CallAsked, conducting: Conducting) -> None:
        self.line, self.limits = line, asked.limits
        self.asked, self.conducting = asked, conducting
        self.stop, self.seed = conducting.stop, asked.seed
        self.interrupts, self.pauses = asked.interrupts, asked.pauses
        self.heard = {speaker: _Heard(speaker) for speaker in (AGENT_SENDER, SIMULATED_USER_SENDER)}
        self.taken: list[float] = [0.0]
        self.turns = 0
        #: How many of the agent's responses have begun, each cue sent,
        #: ``{"at", "response"}``, and the slot the response in progress is
        #: to be cued at, where it is chosen.
        self.responses = 0
        self.cues: list[dict[str, Any]] = []
        self._cue_at: int | None = None
        #: How many of the counterpart's utterances have begun, each pause put
        #: into one, ``{"at", "utterance", "seconds"}``, and, for the utterance
        #: in progress where it is chosen, the slot its pause is due from and
        #: how long it lasts.
        self.utterances = 0
        self.paused: list[dict[str, Any]] = []
        self._pause: tuple[int, float] | None = None
        self.failed: tuple[str, str] | None = None
        #: What failed, where a snapshot of the operator's systems failed.
        self.unread: str | None = None
        #: What the counterpart's session says it said, as far as it has been
        #: read, and how many of its fragments that is.
        self._said, self._said_read = "", 0
        #: Whether the agent began a response once the counterpart had said
        #: goodbye last, which holds while what the counterpart says still
        #: ends in a goodbye.
        self._goodbye_answered = False

    def through(self) -> Generator[TurnEnded, None, tuple[str, str | None]]:
        """Follow the line to the episode's end, each of the agent's turns as it ends: its stop
        reason, and whose turn ended it."""
        line = self.line
        silent = silent_frames(self.limits.turn_silence)
        quiet = silent_frames(self.limits.done_after_silence)
        longest = math.ceil(self.limits.seconds / FRAME_SECONDS)
        while True:
            self._go_on()
            time.sleep(FRAME_SECONDS)
            with line.lock:
                done = line.done
            now = line.now()
            if not line.live():
                return self._line_failed()
            if done:
                self._played_out(quiet, silent)
                return DONE, AGENT_SENDER
            for speaker in self._follow(now, silent):
                self.turns += 1
                if speaker == AGENT_SENDER:
                    yield TurnEnded(self.turns)
                    if not self.conducting.answers:
                        raise RuntimeError(f"turn {self.turns} of call "
                                           f"{self.asked.conversation} was never answered")
                    failed = self.conducting.answers.pop(0)
                    if failed is not None:
                        # The agent has spoken: the operator's systems failing
                        # ends the call, where the run goes on.
                        self._go_on()
                        self.unread = failed
                        return SNAPSHOT_FAILED, None
                    self.taken.append(round(now * FRAME_SECONDS, 3))
            if all(heard.started is None for heard in self.heard.values()):
                since = now - max(heard.last for heard in self.heard.values())
                if since >= quiet:
                    return SILENCE, None
                if self._hangs_up(now, since):
                    return HUNG_UP, SIMULATED_USER_SENDER
            if now >= longest:
                return TIME_LIMIT, None

    def _hangs_up(self, now: int, since: int) -> bool:
        """Whether the counterpart hangs up at the slot ``now``, neither side
        having spoken for ``since`` slots: once its goodbye has played
        (:meth:`_said_goodbye`), :data:`HANG_UP_SECONDS` after the last speech
        where the agent has answered it, with an utterance begun after the
        counterpart's last one began or a response begun once the counterpart
        had said goodbye (:meth:`_answer_begun`), and
        :data:`UNANSWERED_GOODBYE_SECONDS` after the last speech where it has
        not; neither longer than the endpoint's ``done_after_silence``."""
        agent, caller = self.heard[AGENT_SENDER], self.heard[SIMULATED_USER_SENDER]
        answered = self._goodbye_answered or (
            agent.began is not None and caller.began is not None and agent.began > caller.began)
        wait = min(HANG_UP_SECONDS if answered else UNANSWERED_GOODBYE_SECONDS,
                   self.limits.done_after_silence)
        return since >= silent_frames(wait) and self._said_goodbye(now)

    def _said_goodbye(self, now: int) -> bool:
        """Whether the counterpart has said goodbye last (:meth:`_goodbye_last`)
        and neither side has speech laid past the slot ``now`` that is still
        to play. Silence laid ahead, as an agent that streams its quiet frames
        sends, doesn't hold the hang-up back."""
        line = self.line
        with line.lock:
            ahead = {speaker: bytes(track[now * FRAME_BYTES:])
                     for speaker, track in line.tracks.items()}
        to_play = any(
            energy > max(SPEECH_FLOOR, SPEECH_SHARE * self.heard[speaker].loudest)
            for speaker, pcm in ahead.items() for energy in energies(pcm))
        if to_play or not self.heard[SIMULATED_USER_SENDER].last:
            return False
        return self._goodbye_last()

    def _answer_begun(self) -> None:
        """A response of the agent's has begun: it answers the counterpart's
        goodbye where the counterpart has said goodbye last."""
        if self.heard[SIMULATED_USER_SENDER].began is not None and self._goodbye_last():
            self._goodbye_answered = True

    def _goodbye_last(self) -> bool:
        """Whether what the counterpart's session says it said, read so far,
        ends in a goodbye, as :data:`GOODBYE` says, with at most
        :data:`WORDS_AFTER_GOODBYE` words after it. Where it does not, a
        goodbye the agent answered no longer counts as answered."""
        with self.line.lock:
            said = self.line.transcripts[SAID]
            if len(said) > self._said_read:
                self._said += "".join(one.text for one in said[self._said_read:])
                self._said_read = len(said)
        goodbyes = list(GOODBYE.finditer(self._said))
        last = bool(goodbyes) and (len(self._said[goodbyes[-1].end():].split())
                                   <= WORDS_AFTER_GOODBYE)
        self._goodbye_answered = self._goodbye_answered and last
        return last

    def _follow(self, now: int, silent: int) -> list[str]:
        """Read both tracks up to the slot ``now``, a slot at a time from
        where the last reading stopped, so a reading that comes late finds
        the same utterances as one at every slot: an utterance is over at
        the slot ``silent`` slots after it ends, and a response of the
        agent's that begins at a slot is counted and, where the episode's
        seed chooses it, set to be cued :data:`CUE_AFTER_SECONDS` after its
        first frame. A response set to be cued is cued once that has passed
        and the agent is speaking (:meth:`_cue`). An utterance of the
        counterpart's that begins is counted too and, where the seed chooses
        it, set to be paused :data:`PAUSE_AFTER_SECONDS` after its first
        frame, which it is at the first gap between its words from then on
        (:meth:`_put_pause`), unless it is over first. Returns the speaker of
        each utterance that is over, in order."""
        agent, caller = self.heard[AGENT_SENDER], self.heard[SIMULATED_USER_SENDER]
        over = []
        for slot in range(agent.read + 1, now + 1):
            beginning, caller_beginning = agent.started is None, caller.started is None
            agent.follow(self.line, slot)
            caller.follow(self.line, slot, agent.frames)
            agent.end(caller.frames)
            if beginning:
                self._cue_at = None
                if agent.started is not None:
                    self.responses += 1
                    self._answer_begun()
                    if cued(self.interrupts, self.seed, self.responses):
                        self._cue_at = agent.started + round(CUE_AFTER_SECONDS / FRAME_SECONDS)
            if caller_beginning and caller.started is not None:
                self.utterances += 1
                seconds = paused(self.pauses, self.seed, self.utterances)
                self._pause = None if seconds is None else (
                    caller.started + round(PAUSE_AFTER_SECONDS / FRAME_SECONDS), seconds)
            for speaker, heard in self.heard.items():
                if heard.started is not None and slot - heard.last >= silent:
                    heard.started = None
                    over.append(speaker)
                    if speaker == SIMULATED_USER_SENDER:
                        self._pause = None
        if self._cue_at is not None and now >= self._cue_at and now < agent.last:
            self._cue_at = None
            self._cue(now)
        if self._pause is not None and now >= self._pause[0]:
            self._put_pause(silent)
        return over

    def _put_pause(self, silent: int) -> None:
        """Put the pause due into the counterpart's utterance in progress, at
        the first gap between its words not yet played, a frame below the
        reading's threshold for speech with speech within ``silent`` frames
        after it; where none is laid yet, it is tried again at the next
        frame."""
        caller = self.heard[SIMULATED_USER_SENDER]
        put = self.line.pause(self._pause[1], max(SPEECH_FLOOR, SPEECH_SHARE * caller.loudest),
                              silent)
        if put is not None:
            self._pause = None
            self.paused.append({"at": round(put[0] * FRAME_SECONDS, 3),
                                "utterance": self.utterances, "seconds": put[1]})

    def _cue(self, now: int) -> None:
        """Cue the counterpart to cut into the agent's response in progress,
        the clock at the slot ``now``, unless the counterpart is speaking."""
        caller = self.heard[SIMULATED_USER_SENDER]
        if caller.started is not None and now < caller.last:
            return
        if self.line.instruct(self.conducting.caller.cut_in):
            self.cues.append({"at": round(now * FRAME_SECONDS, 3), "response": self.responses})

    def _go_on(self) -> None:
        """Raise :class:`PlayStopped` where the run has stopped."""
        if self.stop is not None and self.stop.is_set():
            raise PlayStopped

    def _line_failed(self) -> tuple[str, str]:
        """The episode ended by a line that failed: the agent's failure where
        its channel failed, Evenwhen's where the session did."""
        with self.line.lock:
            failed = self.line.failed
        self.failed = failed or ("the agent's voice channel stopped before the conversation ended",
                                 ATTRIBUTED_TO_THE_AGENT)
        return FAILED_STOP, (AGENT_SENDER if self.failed[1] == ATTRIBUTED_TO_THE_AGENT
                             else SIMULATED_USER_SENDER)

    def _played_out(self, bound: int, silent: int) -> None:
        """Wait, up to ``bound`` slots, until the frames the agent sent have
        been played on the line, or the line fails or stops first, reading
        both tracks as they play, so a response of the agent's that begins
        there is counted and cued as any other is; an utterance is over
        after ``silent`` slots of silence, and counts as no turn."""
        line = self.line
        with line.lock:
            until = min(-(-len(line.tracks[AGENT_SENDER]) // FRAME_BYTES), line.now() + bound)
        while line.now() < until and line.live():
            self._go_on()
            time.sleep(FRAME_SECONDS)
            self._follow(line.now(), silent)

    def kept(self, ended: tuple[str, str | None], *, late: Sequence[Taken],
             origin: float) -> CallEnded:
        """What the episode keeps once it has ended, as the module says:
        ``late`` are the fragments the session gave as it closed, and
        ``origin`` where its timeline starts on the episode's clock. An
        episode the agent failed keeps what was played, and its failure. A
        transcriber that still fails after every round (:meth:`_transcribed`)
        raises :class:`SeatFailed`."""
        stop_reason, stopped_by = ended
        line = self.line
        staged, transcriber = self.conducting.staged, self.conducting.transcriber
        logs, conversation = self.conducting.logs, self.asked.conversation
        out, back = line.relay()
        relayed = max(0, round((out + back) / FRAME_SECONDS))
        until = line.ended + relayed
        with line.lock:
            reported_calls, reported_told = list(line.calls), list(line.instructions)
            transcripts = {kind: [*held] for kind, held in line.transcripts.items()}
        for taken in late:
            transcripts[taken.kind].append(taken)
        tracks = {AGENT_SENDER: line.track(AGENT_SENDER, 0, until),
                  SIMULATED_USER_SENDER: bytes(relayed * FRAME_BYTES)
                  + line.track(SIMULATED_USER_SENDER, 0, line.ended)}
        later = relayed * FRAME_SECONDS
        if self.unread is None:
            # Where a snapshot failed, none is taken at the end.
            self.taken.append(round(until * FRAME_SECONDS, 3))
        staged.mkdir(parents=True, exist_ok=True)
        recordings = {}
        for speaker, pcm in tracks.items():
            kept_at = run_artifacts.recording(conversation, speaker)
            written = staged / Path(kept_at).name
            write_track(written, pcm)
            recordings[speaker] = {"path": kept_at,
                                   "sha256": hashlib.sha256(written.read_bytes()).hexdigest(),
                                   "seconds": seconds_of(pcm)}
        spoken = utterances(tracks, turn_silence=self.limits.turn_silence)
        speaking = [speaker for speaker in tracks
                    if any(one["speaker"] == speaker for one in spoken)]
        with concurrent.futures.ThreadPoolExecutor(max_workers=len(tracks)) as pool:
            hearing = {speaker: pool.submit(
                self._transcribed, transcriber, tracks[speaker], log=logs[TRANSCRIBER_STAGE],
                unit=f"{conversation}:{TRANSCRIBER_STAGE}:{speaker}") for speaker in speaking}
            transcripts_of = {speaker: one.result() for speaker, one in hearing.items()}
        own = {kind: on_the_clock(transcripts[kind], origin + (later if kind == SAID else 0.0),
                                  until * FRAME_SECONDS) for kind in (HEARD, SAID)}
        words, retried, read = heard_words(spoken, transcripts_of, own[SAID],
                                           tracks[SIMULATED_USER_SENDER])
        transcript = {"model": transcriber.model, "settings": dict(TRANSCRIBER_SETTINGS),
                      "words": words, "retried": retried}
        speech = {"sample_rate": SAMPLE_RATE, "agent_audio": line.audio.recorded(),
                  "recordings": recordings, "clock_offset": round(line.offset, 3),
                  "utterances": spoken, "agent_filled": line.filled(until),
                  "cues": answered(self.cues, spoken),
                  "pauses": [{**one, "at": round(one["at"] + later, 3)} for one in self.paused],
                  "transcript": transcript, **own, "words": read,
                  "snapshots": self.taken}
        failed = (FailedSide(AGENT_SENDER, *self.failed) if self.failed is not None else None)
        return CallEnded(stop_reason, stopped_by, speech, reported_calls, reported_told,
                         line.offset, line.began_unix - back, failed)

    def _transcribed(self, transcriber: Transcription, pcm: bytes, *, log: CallLog,
                     unit: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """A track as :func:`transcribed` hears it, transcribed again
        :data:`TRANSCRIBED_AGAIN_SECONDS` after a round in which the
        transcriber still failed after its own retries, up to
        :data:`TRANSCRIPTION_ROUNDS` rounds; the last round's failure is
        raised. :class:`PlayStopped` is raised where the run stops while it
        waits."""
        stop = self.stop or threading.Event()
        for _ in range(TRANSCRIPTION_ROUNDS - 1):
            try:
                return transcribed(transcriber, pcm, log=log, unit=unit,
                                   turn_silence=self.limits.turn_silence)
            except SeatFailed:
                if stop.wait(TRANSCRIBED_AGAIN_SECONDS):
                    raise PlayStopped from None
        return transcribed(transcriber, pcm, log=log, unit=unit,
                           turn_silence=self.limits.turn_silence)
