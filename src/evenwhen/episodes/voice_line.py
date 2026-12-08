"""The live line of a spoken episode between the agent's channel and the
counterpart's session, and the silence the session is sent until the line starts.

**The line** (:class:`Line`) joins the two, both ways, in real time, on the
player's clock: wall time in frames of
:data:`~evenwhen.package.spoken.FRAME_SECONDS` since the line started, which
it does as the agent's ``ready`` arrives, at the end of the last frame of
silence the session was sent, the episode's start, so the session hears
one stream, its silence and then the line. Each frame of a
track is sent to the other side as the clock reaches it: the counterpart's
to the agent, the agent's to the session, each by a sender of its own, so a
stall on one side moves no frame of the other's. A sender behind the clock,
after a send that returned late, catches up at most :data:`BURST_SECONDS`
of audio at once and the rest no faster than :data:`CATCH_UP_SPEED` times
real time (:class:`AudioPace`), so neither side is sent audio faster than a
live session takes it; the silence is sent the same way, on the same pace
as the line's audio to the session after it. A frame sent late is
delivered late, not moved: the tracks keep the line's clock. A sender more
than :data:`MOST_BEHIND_SECONDS` behind fails the attempt, on Evenwhen's
part whichever side it sends to, since it cannot tell a stall of its own
from one of that side's. The counterpart's track is laid as its audio
arrives, each stretch at the end of what is laid, or at the first frame
neither sent nor passed by the clock, whichever is later; where the session
times its audio, a stretch its timeline puts after a silence of a frame or
more is laid that many whole frames after the stretch before it, since the
session omits its silences. The agent's track is laid on the agent's own
time: a message whose time, as the side that reaches the agent gives it,
falls less than a frame after the end of the agent's audio before it goes on
from that audio, however late it reached this side, so audio that comes late
mid-word, or several messages at once after a stall, is laid as the agent
said it, with no gap the agent did not leave; a message after a gap of the
agent's own, and its first audio and its first after a ``clear``, is laid as
the counterpart's is. What is laid on the agent's track behind what the
session was already sent is sent to the session next, so the session hears
it late, as a listener on a line that stalled does. Nothing holds either
speaker back while the other speaks.

**The relay.** Each message the agent sends and each frame sent to it carries
when the side that reaches the agent took it or sent it, on that side's clock
(`episodes/agent_line.py`). The line keeps how long the agent's messages took
to reach it and the counterpart's frames to reach the agent, each measured
against its own clock, so the two clocks' difference cancels in their sum: the
relay's round trip (:meth:`Line.relay`). Where the agent is reached from
this side, both are nothing; where its line is carried from another side,
the call's recording is placed on that side's clock with them.
"""
from __future__ import annotations

import math
import statistics
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from evenwhen.authoring.reply import AGENT_SENDER, SIMULATED_USER_SENDER, redacted, redacted_repr
from evenwhen.core.contracts import ATTRIBUTED_TO_EVENWHEN, ATTRIBUTED_TO_THE_AGENT
from evenwhen.core.model_clients import LiveSession
from evenwhen.episodes import voice_channel
from evenwhen.episodes.agent_audio import AgentAudio
from evenwhen.episodes.agent_line import AgentLine, Closed, Received, Sent
from evenwhen.episodes.call_spans import on_the_line
from evenwhen.episodes.seats import AUDIO, HEARD, SAID, SeatFailed, Taken
from evenwhen.episodes.voice_channel import CLOSED_EARLY, AgentFailed, a_time, unframed
from evenwhen.package.spoken import FRAME_BYTES, FRAME_SECONDS
from evenwhen.package.tracks import energies

#: The channel a call or instructions reported in a frame came by.
VIA_CHANNEL = "channel"

#: How a sender behind the line's clock catches up: at most
#: ``BURST_SECONDS`` of audio at once, and the rest no faster than
#: ``CATCH_UP_SPEED`` times real time. A live session takes audio no faster
#: than 1.2 times real time, in bursts of at most 5 seconds, and drops what
#: comes faster; each bound is under the session's, leaving the rest to the
#: network's own jitter, and a burst clears the lag of a stall of up to two
#: seconds at once.
CATCH_UP_SPEED = 1.1
BURST_SECONDS = 2.0

#: How far behind the line's clock a sender may fall, in seconds, before the
#: attempt fails: the other side hears the line that late, so a turn's
#: timing on the tracks is no longer what that side heard.
MOST_BEHIND_SECONDS = 3.0


#: How far, in seconds, an ``at`` may fall before the channel was opened or
#: after its frame arrived, for the offset's error, before it is a time on
#: another clock or in other units.
AT_SLACK_SECONDS = 1.0


class AudioPace:
    """How fast one stream of audio may be sent, a frame at a time: over
    any stretch of time, no more than :data:`BURST_SECONDS` of audio beyond
    :data:`CATCH_UP_SPEED` times its length. A frame may be sent from
    :attr:`earliest`, by :func:`time.monotonic`; each sent puts it a
    frame's time at that speed later, from no earlier than a burst's time
    before the send, so a stream sent as its clock reaches each frame keeps
    a whole burst in hand."""

    def __init__(self) -> None:
        self.earliest = -math.inf

    def sending(self, at: float) -> None:
        """A frame is sent at ``at``, by :func:`time.monotonic`."""
        held = (BURST_SECONDS - FRAME_SECONDS) / CATCH_UP_SPEED
        self.earliest = max(self.earliest, at - held) + FRAME_SECONDS / CATCH_UP_SPEED


def _fell_behind(behind: float, sending: str) -> str:
    """Why a sender ``behind`` seconds behind the line's clock, ``sending``
    what it sends, fails the attempt."""
    return (f"the line fell {behind:.1f} seconds behind sending {sending}, and a sender can catch "
            f"up from at most {MOST_BEHIND_SECONDS:g}")


class Line:
    """The live line between the agent's line, ``agent``
    (:class:`~evenwhen.episodes.agent_line.AgentLine`), and the
    counterpart's ``session``, on the player's clock: the frames of time
    since the line started, by :func:`time.monotonic`. Four threads keep it,
    as the module says: a receiver and a sender for each side. Once the
    agent has closed the channel after its ``done``, or with a normal close,
    the clock goes on, so what it sent plays out; closed otherwise, the
    channel has failed, which the receiver decides once it has read every
    frame the agent sent. A failure is kept with whom it is charged to: the
    channel's to the agent, the session's to Evenwhen. The agent's audio is
    in its format, ``audio``, and its times on its clock, ``offset`` seconds
    ahead of the player's; the player began to open the channel at its Unix
    time ``opened``; and the session has been sent audio at ``pace``."""

    def __init__(self, agent: AgentLine, session: LiveSession, hidden: Sequence[str], *,
                 offset: float, audio: AgentAudio, opened: float, pace: AudioPace) -> None:
        self.agent, self.session = agent, session
        #: How fast each speaker's track is sent to the other side.
        self.paces = {AGENT_SENDER: pace, SIMULATED_USER_SENDER: AudioPace()}
        #: The secret headers' values, which no failure of the line says.
        self.hidden = hidden
        self.offset, self.audio = offset, audio
        #: When the player began to open the channel, as Unix time: no call
        #: of the agent's is made before it.
        self.opened = opened
        self.lock = threading.Lock()
        #: When the line started, by :func:`time.monotonic`, and as Unix
        #: time, against which the agent's times are read.
        self.began, self.began_unix = time.monotonic(), time.time()
        #: Each speaker's track as laid so far.
        self.tracks = {AGENT_SENDER: bytearray(), SIMULATED_USER_SENDER: bytearray()}
        #: How many frames of each speaker's track have been sent to the
        #: other side.
        self.sent = {AGENT_SENDER: 0, SIMULATED_USER_SENDER: 0}
        #: Each stretch of the agent's track laid as silence before a stretch
        #: of its audio, by where it starts and ends, in bytes.
        self._filled: list[tuple[int, int]] = []
        #: Whether the agent has sent ``clear`` since its last audio: the
        #: silence until its next is its own, and not kept.
        self._cleared = False
        #: Where the agent's audio laid so far ends on its own time, as Unix
        #: time on the clock of the side that reaches it; None before its
        #: first audio and after its ``clear``.
        self._agent_ended: float | None = None
        #: The agent's audio laid behind what the session had been sent,
        #: which the session is sent next.
        self._late = bytearray()
        #: Where the session's last stretch of audio ended on its timeline.
        self.audio_ended_ms: float | None = None
        self.calls: list[dict[str, Any]] = []
        self.instructions: list[dict[str, Any]] = []
        #: The fragments of the session's transcripts, by what it heard and
        #: what it said, as it gave them.
        self.transcripts: dict[str, list[Taken]] = {HEARD: [], SAID: []}
        self.done = False
        self.closed = False
        self.failed: tuple[str, str] | None = None
        #: The slot the line ended at: the clock's as it stopped, or after
        #: the last frame either side was sent, whichever is later.
        self.ended = 0
        #: When each frame of the counterpart's was given to the agent's line, by Unix time,
        #: how many of them the line has said it sent, and, for each, how long it took to
        #: reach the agent; and how long each message of the agent's took to reach this side.
        #: Each is measured from one clock to the other.
        self._given: list[float] = []
        self._out: list[float] = []
        self._back: list[float] = []
        self._finished = threading.Event()
        self._threads = [
            threading.Thread(target=self._kept_going, args=(run, charged), name=name,
                             daemon=True)
            for name, run, charged in (
                ("spoken-line-to-the-agent", self._to_the_agent, ATTRIBUTED_TO_THE_AGENT),
                ("spoken-line-from-the-agent", self._from_the_agent, ATTRIBUTED_TO_THE_AGENT),
                ("spoken-line-to-the-session", self._to_the_session, ATTRIBUTED_TO_EVENWHEN),
                ("spoken-line-from-the-session", self._from_the_session,
                 ATTRIBUTED_TO_EVENWHEN))]

    def start(self, at: float | None = None) -> None:
        """Start the line, its clock at ``at``, by :func:`time.monotonic`, or
        at once where it is None. Before ``at`` the clock is at slot -1, so
        no frame is sent before it."""
        began = time.monotonic() if at is None else at
        self.began, self.began_unix = began, time.time() + began - time.monotonic()
        for thread in self._threads:
            thread.start()

    def now(self) -> int:
        """The slot the clock is at: whole frames since the line started."""
        return math.floor((time.monotonic() - self.began) / FRAME_SECONDS)

    def live(self) -> bool:
        """Whether the line goes on: it has not failed, and each of its
        threads is running, but the receiver of a channel the agent closed
        after its ``done``."""
        with self.lock:
            failed, ended = self.failed, self.closed and self.done
        return failed is None and all(
            thread.is_alive() or (thread.name == "spoken-line-from-the-agent" and ended)
            for thread in self._threads)

    def track(self, speaker: str, start: int, until: int) -> bytes:
        """``speaker``'s track from the slot ``start`` to ``until``."""
        with self.lock:
            held = bytes(self.tracks[speaker][start * FRAME_BYTES:until * FRAME_BYTES])
        return held.ljust((until - start) * FRAME_BYTES, b"\0")

    def instruct(self, text: str) -> bool:
        """Append ``text`` to the session's instructions: whether it was
        sent. A session that fails as it is sent fails the line, as
        Evenwhen's."""
        try:
            self.session.instruct(text)
        except SeatFailed as why:
            self._failed(str(why), ATTRIBUTED_TO_EVENWHEN)
            return False
        return True

    def pause(self, seconds: float, quiet: float, within: int) -> tuple[int, float] | None:
        """Put ``seconds`` of silence, in whole frames, into the counterpart's
        track at its first frame not yet played that is no louder than
        ``quiet`` and has a louder one laid within ``within`` frames after
        it, so what the counterpart says from there plays that much later:
        the slot it was put at and the seconds put there, or None where no
        such frame is laid yet."""
        frames = round(seconds / FRAME_SECONDS)
        with self.lock:
            track = self.tracks[SIMULATED_USER_SENDER]
            start = self._unplayed(SIMULATED_USER_SENDER)
            loud = [energy > quiet for energy in energies(bytes(track[start * FRAME_BYTES:]))]
            at = next((at for at, one in enumerate(loud)
                       if not one and any(loud[at + 1:at + 1 + within])), None)
            if at is None:
                return None
            put = (start + at) * FRAME_BYTES
            track[put:put] = bytes(frames * FRAME_BYTES)
        return start + at, round(frames * FRAME_SECONDS, 3)

    def filled(self, until: int) -> list[list[float]]:
        """Each stretch of the agent's track up to the slot ``until`` the
        line filled with silence because the agent's audio had not arrived,
        ``[started, ended]`` in seconds from the line's start, in order:
        each laid before a stretch of its audio (:meth:`_lay`), and the
        stretch from the end of what it sent to ``until``, which
        :meth:`track` reads as silence, unless the agent has cleared its
        audio since."""
        end = until * FRAME_BYTES
        with self.lock:
            held = [*self._filled, *(() if self._cleared
                                     else [(len(self.tracks[AGENT_SENDER]), end)])]
        return [[round(start / FRAME_BYTES * FRAME_SECONDS, 3),
                 round(min(stop, end) / FRAME_BYTES * FRAME_SECONDS, 3)]
                for start, stop in held if start < end]

    def stop(self) -> None:
        """Stop the senders and the receivers, the line ending at the slot
        the clock is at or after the last frame either side was sent,
        whichever is later; the channel and the session are closed by
        whoever opened them."""
        with self.lock:
            self._finished.set()
            self.ended = max(self.now(), *self.sent.values())
        for thread in self._threads:
            if thread.is_alive():
                thread.join(timeout=5)

    def _kept_going(self, run: Callable[[], None], charged: str) -> None:
        """Run one of the line's threads, the line failed where it fails,
        charged as ``charged`` says."""
        try:
            run()
        except (AgentFailed, SeatFailed) as why:
            self._failed(str(why), charged)
        except Exception as why:  # noqa: BLE001 - a line that fails ends the episode
            side = ("the agent's voice channel" if charged == ATTRIBUTED_TO_THE_AGENT
                    else "the simulated user's session")
            self._failed(f"{side} failed: {why}", charged)

    def _failed(self, reason: str, charged: str) -> None:
        with self.lock:
            if self.failed is None:
                self.failed = (redacted(reason, self.hidden), charged)

    def _unplayed(self, speaker: str) -> int:
        """The first frame of ``speaker``'s track neither sent to the other
        side nor passed by the clock. Called under the lock."""
        return max(self.now(), self.sent[speaker])

    def _lay(self, speaker: str, pcm: bytes, *, after: int = 0, at: int | None = None) -> None:
        """Lay ``pcm`` on ``speaker``'s track at the byte ``at`` where it is
        given, which is no earlier than the end of what is laid; otherwise at
        the end of what is laid, ``after`` bytes after it, or at its first
        frame not yet played (:meth:`_unplayed`), whichever is later. The
        stretch before it is laid as silence and, on the agent's track, kept
        (:meth:`filled`) unless the agent cleared its audio since it last sent
        any; what of ``pcm`` falls behind what the session was sent of the
        agent's track is sent to it next. Called under the lock."""
        track = self.tracks[speaker]
        laid = len(track)
        start = at if at is not None else max(laid + after, self._unplayed(speaker) * FRAME_BYTES)
        track.extend(bytes(start - laid))
        if speaker == AGENT_SENDER:
            if len(track) > laid and not self._cleared:
                self._filled.append((laid, len(track)))
            self._cleared = False
            self._late += pcm[:max(0, self.sent[AGENT_SENDER] * FRAME_BYTES - start)]
        track += pcm

    def _send(self, speaker: str, send: Callable[[bytes], None], sending: str) -> None:
        """Send each frame of ``speaker``'s track as the clock reaches it, by
        ``send``, at its pace (:class:`AudioPace`), until the line is stopped or
        has failed; or fail the line, as Evenwhen's, once the clock is more
        than :data:`MOST_BEHIND_SECONDS` past the next frame, ``sending``
        saying what it sends."""
        pace = self.paces[speaker]
        while not self._finished.is_set():
            with self.lock:
                if self.failed is not None or self._finished.is_set():
                    return
                at = self.sent[speaker]
                late = self._late if speaker == AGENT_SENDER else bytearray()
                behind = (self.now() - at) * FRAME_SECONDS
                due = (behind >= 0 or bool(late)) and time.monotonic() >= pace.earliest
                if due and late:
                    frame = bytes(late[:FRAME_BYTES])
                    del late[:FRAME_BYTES]
                elif due and behind <= MOST_BEHIND_SECONDS:
                    frame = bytes(self.tracks[speaker][at * FRAME_BYTES:(at + 1) * FRAME_BYTES])
                    self.sent[speaker] = at + 1
            if behind > MOST_BEHIND_SECONDS:
                self._failed(_fell_behind(behind, sending), ATTRIBUTED_TO_EVENWHEN)
                return
            if not due:
                time.sleep(max(0.0, self.began + at * FRAME_SECONDS - time.monotonic(),
                               pace.earliest - time.monotonic()))
                continue
            pace.sending(time.monotonic())
            send(frame.ljust(FRAME_BYTES, b"\0"))

    def _to_the_agent(self) -> None:
        """Send the counterpart's track to the agent until the channel is
        closed, each frame in the agent's format; whether it closed too early
        is the receiver's to say."""
        def send(frame: bytes) -> None:
            if self.closed:
                return
            said = self.audio.said(frame)
            with self.lock:
                self._given.append(time.time())
            if not self.agent.send(said):
                with self.lock:
                    self._given.pop()
                    self.closed = True
        self._send(SIMULATED_USER_SENDER, send, "the simulated user's audio to the agent")

    def _to_the_session(self) -> None:
        self._send(AGENT_SENDER, self.session.send,
                   "the agent's audio to the simulated user's session")

    def _from_the_agent(self) -> None:
        """Take each frame of the agent's as it arrives, until the line is
        stopped, has failed or the agent has closed the channel and every
        frame it sent before has been taken."""
        while not self._finished.is_set():
            held = self.agent.take(FRAME_SECONDS)
            if held is None:
                continue
            if isinstance(held, Closed):
                self._closed(held)
                return
            if isinstance(held, Sent):
                with self.lock:
                    self._out.append(held.at - self._given[len(self._out)])
                continue
            back = time.time() - held.at
            with self.lock:
                self._back.append(back)
            self._heard(held, back)

    def relay(self) -> tuple[float, float]:
        """How long the counterpart's frames took to reach the agent and the agent's messages
        to reach this side, in seconds, each the median of what was measured, nothing where
        nothing was: each holds the difference between the two sides' clocks, which their sum,
        the relay's round trip, does not."""
        with self.lock:
            return (statistics.median(self._out) if self._out else 0.0,
                    statistics.median(self._back) if self._back else 0.0)

    def _from_the_session(self) -> None:
        """Take what the session gives as it gives it, until the line is
        stopped or has failed: its audio laid on the counterpart's track,
        and the fragments of its transcripts kept."""
        while not self._finished.is_set():
            taken = self.session.take(FRAME_SECONDS)
            if taken is None:
                continue
            with self.lock:
                if taken.kind != AUDIO:
                    self.transcripts[taken.kind].append(taken)
                    continue
                gap = (0.0 if self.audio_ended_ms is None or taken.start_ms is None
                       else (taken.start_ms - self.audio_ended_ms) / 1000)
                self._lay(SIMULATED_USER_SENDER, taken.pcm,
                          after=round(gap / FRAME_SECONDS) * FRAME_BYTES
                          if gap >= FRAME_SECONDS else 0)
                self.audio_ended_ms = taken.end_ms

    def _closed(self, closed: Closed) -> None:
        """The line closed: with the agent's normal close, the end of the
        episode, as ``done`` is; otherwise the failure the close names, the
        agent's unless it says otherwise, unless the agent said ``done``
        first."""
        with self.lock:
            self.closed = True
            if closed.normal:
                self.done = True
            elif not self.done and self.failed is None:
                self.failed = (closed.reason or CLOSED_EARLY, closed.charged_to)

    def _heard(self, received: Received, back: float) -> None:
        """One message of the agent's, which took ``back`` seconds to reach this side. Its
        audio is converted outside the lock, a frame at a time, and each frame laid as it is
        converted, so neither sender waits on the conversion and the first frame of a long
        message is laid at once. A frame laid after a gap, the line's
        clock past the end of the agent's track, starts a stretch of its own:
        the conversion's history is dropped first, so the end of the stretch
        before is not laid at its start."""
        held = received.message
        if isinstance(held, bytes):
            size = self.audio.frame_bytes
            fault = unframed(held, self.audio)
            if fault:
                raise AgentFailed(fault)
            with self.lock:
                start = self._agent_start(received.at)
                self._agent_ended = (max(received.at, self._agent_ended or received.at)
                                     + len(held) // size * FRAME_SECONDS)
                if start > len(self.tracks[AGENT_SENDER]):
                    self.audio.clear()
            for first in range(0, len(held), size):
                pcm = self.audio.heard(held[first:first + size])
                with self.lock:
                    laid = len(self.tracks[AGENT_SENDER])
                    self._lay(AGENT_SENDER, pcm, at=start if first == 0 else laid)
            return
        with self.lock:
            now = self.now()
            report = voice_channel.report(held, self.hidden)
            kind = report.get("type")
            if kind == "clear":
                del self.tracks[AGENT_SENDER][self._unplayed(AGENT_SENDER) * FRAME_BYTES:]
                self.audio.clear()
                self._cleared, self._agent_ended = True, None
                self._late.clear()
            elif kind == "call":
                self.calls.append({"name": str(report.get("name") or ""),
                                   "arguments": report.get("arguments"),
                                   "result": report.get("result"),
                                   "error": (None if report.get("error") is None
                                             else str(report["error"])),
                                   "via": VIA_CHANNEL, "at": self._made_at(report, now, back)})
            elif kind == "instructions":
                self.instructions.append({"text": str(report.get("text") or ""), "tools": [],
                                          "at": self._made_at(report, now, back)})
            elif kind == "done":
                self.done = True
            elif kind != "ready":
                raise AgentFailed("the agent sent a frame of type "
                                   f"{redacted_repr(kind, self.hidden)}, and the channel accepts "
                                   "clear, call, instructions and done")

    def _agent_start(self, at: float) -> int:
        """The byte of the agent's track a message of its audio made at
        ``at``, on the clock of the side that reaches it, is laid from: the
        end of what is laid where ``at`` falls less than a frame after the end
        of the agent's audio before it, however late the message came;
        otherwise, as for its first audio or its first after a ``clear``, the
        end of what is laid or the first frame neither sent nor passed by the
        clock, whichever is later. Called under the lock."""
        laid = len(self.tracks[AGENT_SENDER])
        if self._agent_ended is not None and at - self._agent_ended < FRAME_SECONDS - 1e-6:
            return laid
        return max(laid, self._unplayed(AGENT_SENDER) * FRAME_BYTES)

    def _made_at(self, report: Mapping[str, Any], now: int, back: float) -> float:
        """When the agent made the call, or was given the instructions,
        ``report`` reports, in seconds from the episode's start: its ``at``,
        the agent's Unix time, placed through the clock offset as a span's
        start is (:func:`~evenwhen.episodes.call_spans.on_the_line`), or the
        moment the frame arrived, the
        slot ``now``, where it gives none or one after that. An ``at`` that
        is not a finite number, or that falls more than
        :data:`AT_SLACK_SECONDS` before the channel was opened or after the
        frame arrived, fails as a frame out of the protocol: a time on
        another clock or in other units. The agent's clock is read against the clock of the side
        that reaches it, on which the line began ``back`` seconds earlier, the time the frame
        took to reach this side."""
        arrived = round(now * FRAME_SECONDS, 3)
        if "at" not in report:
            return arrived
        at = report["at"]
        began = self.began_unix - back
        placed = on_the_line(float(at), self.offset, began) if a_time(at) else None
        opened = self.opened - began
        out = ("" if placed is not None
               and opened - AT_SLACK_SECONDS <= placed <= arrived + AT_SLACK_SECONDS
               else ", before the channel was opened" if placed is not None and placed < opened
               else ", after the frame arrived" if placed is not None else "")
        if placed is None or out:
            raise AgentFailed(f"the agent sent a frame of type {report['type']} with at set to "
                               f"{redacted_repr(at, self.hidden)}{out}. at must be its Unix time, "
                               "in seconds, on the clock from its ready message")
        return min(arrived, placed)


class Silence:
    """The line's silence, sent to the counterpart's ``session`` from its
    start until the line starts: a frame as each frame of wall time since
    the session started comes, at :attr:`pace`, which the line's audio to
    the session goes on at, catching up after a send that returned late as
    the line's senders do, and failing as they do once more than
    :data:`MOST_BEHIND_SECONDS` behind. The line's clock starts at the slot
    after the last frame of silence sent (:attr:`ended`), so the session
    hears one stream, its silence and then the line, no frame missing
    between them or laid over another. Its timeline then runs on wall time
    from its start whether or not it moves only while it hears audio, so the
    line places its transcripts on the episode's clock either way."""

    def __init__(self, session: LiveSession) -> None:
        self.session = session
        #: Why the silence failed, where it did: the session failed as it
        #: was sent it, or it fell behind.
        self.failed: str | None = None
        #: How many frames of silence the session has been sent, and how fast.
        self.sent = 0
        self.pace = AudioPace()
        self._stopped = threading.Event()
        self._thread = threading.Thread(target=self._send, name="spoken-session-silence",
                                        daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> str | None:
        """Stop sending, once a send under way has returned: why the
        silence failed, where it did."""
        self._stopped.set()
        self._thread.join()
        return self.failed

    @property
    def ended(self) -> float:
        """The moment, by :func:`time.monotonic`, the frame after the last
        one sent begins: once it has stopped, where the line's clock
        starts."""
        return self.session.started + self.sent * FRAME_SECONDS

    def _send(self) -> None:
        silent = bytes(FRAME_BYTES)
        while not self._stopped.wait(max(0.0, self.ended - time.monotonic(),
                                         self.pace.earliest - time.monotonic())):
            behind = time.monotonic() - self.ended
            if behind > MOST_BEHIND_SECONDS:
                self.failed = _fell_behind(behind, "the simulated user's session its silence")
                return
            self.pace.sending(time.monotonic())
            try:
                self.session.send(silent)
            except SeatFailed as why:
                self.failed = str(why)
                return
            self.sent += 1
