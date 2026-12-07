"""The live line of a spoken episode, between the agent's channel and the
counterpart's session, on the player's clock: a send that returns late on
either side moves no frame of the other's, each frame sent as the clock
reaches it, and each track recorded as the other side was sent it; a sender
behind the clock catching up no faster than a live session takes audio,
and one too far behind failing the attempt as Evenwhen's, as the silence
does; the
session's audio laid as it arrives, and after the silences its
timeline puts between its stretches where it times them; each stretch of
the agent's track the line filled with silence kept, but for the silence
after its ``clear``; the agent's audio that reaches the line late and all at
once laid where the agent made it, and heard by the session; the agent's audio
in the format its ready named, converted each way; a close after the
agent's ``done``, or a normal close, no failure, and any other before it
the agent's; the agent's ``clear``, ``instructions`` and ``call`` frames,
each report placed at the time the agent gives; the calls its spans record
placed on the line through the clock offset; and an utterance read as over
by the same count of silent frames the recording's utterances are read
by."""
from __future__ import annotations

import array
import contextlib
import dataclasses
import json
import math
import random
import threading
import time
from itertools import pairwise
from pathlib import Path
from types import SimpleNamespace

import pytest
from websockets.frames import Close
from websockets.sync.server import serve

from evenwhen.authoring import voice_endpoint
from evenwhen.core.contracts import ATTRIBUTED_TO_EVENWHEN
from evenwhen.core.transcript import UNTRANSCRIBED, marked
from evenwhen.episodes import spoken, voice_line
from evenwhen.episodes.agent_audio import AgentAudio, decoded, encoded
from evenwhen.episodes.agent_line import Closed, Received
from evenwhen.episodes.call_interface import AgentReached, CallAsked, CallLimits
from evenwhen.episodes.call_spans import from_spans, spanned
from evenwhen.episodes.call_transcript import transcribed
from evenwhen.episodes.model_prompt import CUT_IN
from evenwhen.episodes.seats import AUDIO, HEARD, SAID, SeatFailed, Taken
from evenwhen.episodes.spoken import Conducting, _Heard, _Playing
from evenwhen.episodes.traces import Span
from evenwhen.episodes.voice_channel import channel_address, open_channel
from evenwhen.episodes.voice_line import VIA_CHANNEL, AudioPace, Line, Silence
from evenwhen.package.speech_measures import measured
from evenwhen.package.spoken import FRAME_BYTES, FRAME_SECONDS, SAMPLE_RATE, spoken_turns, unmarked
from evenwhen.package.tracks import hangover_frames, seconds_of, silent_frames, utterances
from tones import fade

#: One frame of silence.
SILENT_FRAME = bytes(FRAME_BYTES)


def _loud(frames: int = 1) -> bytes:
    """``frames`` frames of a tone loud enough to be speech."""
    samples = array.array("h", (int(8000 * math.sin(2 * math.pi * 440 * at / SAMPLE_RATE))
                                for at in range(frames * FRAME_BYTES // 2)))
    return samples.tobytes()


def _quiet(frames: int) -> bytes:
    """``frames`` frames after speech: the tone's quiet fade
    (:func:`~tones.fade`), then silence."""
    held = fade(frames * FRAME_BYTES // 2, 8000)
    return array.array("h", held).tobytes().ljust(frames * FRAME_BYTES, b"\0")


class _Timed:
    """A side of ``line`` whose other end gives each of ``arrivals``,
    ``(seconds, given)``, as the line's clock reaches it, ``given`` made as
    it is given where it is a function, and whose first send blocks for
    ``stall`` seconds. What it was sent is kept, each with the moment it was
    sent on the line's clock, the slot of the line's clock each arrival was
    given at, and the slot it was at as the line next asked this side for
    what came, by which the line had laid or placed it: a test reads where
    the line laid or placed what it was given between those two slots,
    never against when it was due, since a thread that wakes late gives it
    late and a thread that runs late lays it late."""

    def __init__(self, arrivals=(), stall: float = 0.0) -> None:
        self.arrivals = sorted(arrivals, key=lambda one: one[0])
        self.stall = stall
        self.line: Line | None = None
        self.sent: list[tuple[float, bytes]] = []
        self.given: list[int] = []
        self.taken: list[int] = []
        #: When the stalled send returned, on the line's clock.
        self.unstalled: float | None = None

    def elapsed(self) -> float:
        """The seconds since the line started."""
        return time.monotonic() - self.line.began

    def _sent(self, frame: bytes) -> None:
        if self.stall:
            stall, self.stall = self.stall, 0.0
            time.sleep(stall)
            self.unstalled = self.elapsed()
        self.sent.append((self.elapsed(), frame))

    def _arrived(self, timeout: float):
        """The next arrival, given as soon as it is due, as a socket gives
        what comes while it waits; None where none is due within
        ``timeout`` seconds."""
        if len(self.taken) < len(self.given):
            self.taken.append(self.line.now())
        if self.arrivals and self.arrivals[0][0] - self.elapsed() <= timeout:
            time.sleep(max(0.0, self.arrivals[0][0] - self.elapsed()))
            self.given.append(self.line.now())
            held = self.arrivals.pop(0)[1]
            return held() if callable(held) else held
        time.sleep(timeout)
        return None


def _received(held):
    """What the agent's line gives of ``held``: a message taken from the agent now, or the
    close."""
    return held if held is None or isinstance(held, Closed) else Received(held, time.time())


class _Socket(_Timed):
    """The agent's line, the side that reaches the agent: what it takes is stamped as it is
    taken."""

    def send(self, frame: bytes) -> bool:
        self._sent(frame)
        return True

    def take(self, timeout: float):
        return _received(self._arrived(timeout))


class _Session(_Timed):
    """The counterpart's session."""

    def send(self, pcm: bytes) -> None:
        self._sent(pcm)

    def take(self, timeout: float):
        return self._arrived(timeout)


class _Closing(_Socket):
    """The agent's channel, closed by the agent at ``closes`` seconds, once
    it has sent everything it gives, with the close frame ``close``, or none;
    each frame it sent is taken ``slow`` seconds after the one before it."""

    def __init__(self, arrivals, *, closes: float, slow: float,
                 close: Close | None = None) -> None:
        super().__init__(arrivals)
        self.closes, self.slow, self.close = closes, slow, close

    def _gone(self) -> bool:
        return self.elapsed() >= self.closes

    def _closed(self) -> Closed:
        return Closed(self.close is not None and self.close.code == 1000)

    def send(self, frame: bytes) -> bool:
        if self._gone():
            return False
        return super().send(frame)

    def take(self, timeout: float):
        if self.arrivals and self.elapsed() >= self.arrivals[0][0]:
            time.sleep(self.slow)
            return _received(self.arrivals.pop(0)[1])
        if self._gone():
            return self._closed()
        return super().take(timeout)


def _line(socket: _Socket, session: _Session, audio: AgentAudio | None = None,
          offset: float = 0.0) -> Line:
    """A line between ``socket`` and ``session``, each of them a side of
    it, the agent's audio in the format ``audio``, the line's own where it
    is None, and its clock ``offset`` seconds ahead of the player's."""
    line = Line(socket, session, (), offset=offset,
                 audio=audio or AgentAudio("pcm16", SAMPLE_RATE), opened=time.time(),
                 pace=AudioPace())
    socket.line = session.line = line
    return line


def _played(socket: _Socket, session: _Session, seconds: float,
            audio: AgentAudio | None = None, offset: float = 0.0) -> Line:
    """A line between ``socket`` and ``session``, run for ``seconds``."""
    line = _line(socket, session, audio, offset)
    line.start()
    time.sleep(seconds)
    line.stop()
    return line


def _slots(track: bytes) -> list[int]:
    """The frames of ``track`` that are not silent."""
    return [at for at in range(len(track) // FRAME_BYTES)
            if track[at * FRAME_BYTES:(at + 1) * FRAME_BYTES] != SILENT_FRAME]


def _as_given(at: int, side: _Timed, arrival: int) -> bool:
    """Whether what ``side`` gave as its arrival numbered ``arrival``, from
    0, was laid, or placed, at the slot ``at``: no earlier than the slot it
    was given at, and no later than the slot the line asked that side again
    at, or the next, where the frame of that slot had already been sent."""
    return side.given[arrival] <= at <= side.taken[arrival] + 1


def _slot(at: float) -> int:
    """The slot a time on the line's clock, in seconds, falls in."""
    return round(at / FRAME_SECONDS)


def _sent_at(sent: list[tuple[float, bytes]]) -> list[int]:
    """Which of the frames ``sent`` to a side were not silent, by their
    place among them."""
    return [at for at, (_when, frame) in enumerate(sent) if frame != SILENT_FRAME]


#: How many frames behind the line's clock a sender may be as the line stops
#: and still count as back on it: a fifth of a second, against the second a
#: stall leaves it behind. A sender thread that wakes late on a busy machine
#: is a few frames behind at any moment.
CAUGHT_UP_FRAMES = 10


def _caught_up(sent: list[tuple[float, bytes]], line: Line) -> bool:
    """Whether the frames ``sent`` to a side reach to within
    :data:`CAUGHT_UP_FRAMES` of where ``line`` ended."""
    return len(sent) >= line.ended - CAUGHT_UP_FRAMES


def test_a_send_that_returns_late_to_the_agent_moves_no_frame_of_its_own_or_the_sessions():
    socket = _Socket([(0.70, _loud())], stall=1.0)
    session = _Session([(0.50, Taken(AUDIO, 500, 520, pcm=_loud()))])
    line = _played(socket, session, 1.4)
    [agent] = _slots(line.track("agent", 0, line.ended))
    [counterpart] = _slots(line.track("counterpart", 0, line.ended))
    assert _as_given(agent, socket, 0) and _as_given(counterpart, session, 0)
    # The agent's frame reached the session as it played, before the stalled
    # send to the agent returned, and the sender to the agent caught up: it
    # sent the counterpart's track to the clock.
    [at] = _sent_at(session.sent)
    assert at == agent and session.sent[at][0] < socket.unstalled
    assert _caught_up(socket.sent, line)


def test_a_send_that_returns_late_to_the_session_moves_no_frame_of_the_agents():
    socket = _Socket([(0.70, _loud())])
    session = _Session([(0.40, Taken(AUDIO, 400, 420, pcm=_loud()))], stall=1.0)
    line = _played(socket, session, 1.4)
    [agent] = _slots(line.track("agent", 0, line.ended))
    [counterpart] = _slots(line.track("counterpart", 0, line.ended))
    assert _as_given(agent, socket, 0) and _as_given(counterpart, session, 0)
    [at] = _sent_at(socket.sent)
    assert at == counterpart and socket.sent[at][0] < session.unstalled
    assert _caught_up(session.sent, line)


def _paced(sent: list[tuple[float, bytes]]) -> bool:
    """Whether the frames ``sent`` to a side, each by when it was sent, came
    no faster than a sender catches up: over every stretch between two
    sends, no more than a burst beyond the catch-up speed times its length,
    give or take a frame."""
    times = [when for when, _frame in sent]
    return all((last - first + 1) * FRAME_SECONDS
               <= voice_line.CATCH_UP_SPEED * (times[last] - times[first])
               + voice_line.BURST_SECONDS + FRAME_SECONDS
               for first in range(len(times)) for last in range(first + 1, len(times)))


@pytest.mark.parametrize("stalled", ["session", "agent"])
def test_a_sender_behind_after_a_late_send_catches_up_no_faster_than_its_pace(
        monkeypatch, stalled):
    """A send that returns a second late, with a burst of 0.4 seconds and a
    catch-up speed of 1.5, so the catch-up is short: what follows it comes
    no faster than that, the sender is back on the clock before the line
    ends, and each track holds what the other side was sent, each frame at
    the slot it was laid at."""
    monkeypatch.setattr(voice_line, "BURST_SECONDS", 0.4)
    monkeypatch.setattr(voice_line, "CATCH_UP_SPEED", 1.5)
    socket = _Socket([(0.70, _loud())], stall=1.0 if stalled == "agent" else 0.0)
    session = _Session([(0.50, Taken(AUDIO, 500, 520, pcm=_loud()))],
                       stall=1.0 if stalled == "session" else 0.0)
    line = _played(socket, session, 3.0)
    assert line.failed is None
    behind = session if stalled == "session" else socket
    assert _paced(behind.sent) and _caught_up(behind.sent, line)
    [agent] = _slots(line.track("agent", 0, line.ended))
    [counterpart] = _slots(line.track("counterpart", 0, line.ended))
    assert _as_given(agent, socket, 0) and _as_given(counterpart, session, 0)
    assert _sent_at(session.sent) == [agent] and _sent_at(socket.sent) == [counterpart]
    _recorded_as_sent(line)


@pytest.mark.parametrize("stalled", ["session", "agent"])
def test_a_sender_stalled_past_the_bound_fails_the_attempt_as_evenwhens(monkeypatch, stalled):
    """A send that returns 0.8 seconds late, where a sender may fall 0.5
    behind: the line fails as Evenwhen's, whichever side it sends to, saying
    how far behind it fell, 0.8 seconds or, where its thread woke late, more,
    and the side is sent nothing after the stalled frame."""
    monkeypatch.setattr(voice_line, "MOST_BEHIND_SECONDS", 0.5)
    socket = _Socket(stall=0.8 if stalled == "agent" else 0.0)
    session = _Session(stall=0.8 if stalled == "session" else 0.0)
    line = _played(socket, session, 2.0)
    reason, charged = line.failed
    sending = ("the agent's audio to the simulated user's session" if stalled == "session"
               else "the simulated user's audio to the agent")
    assert charged == ATTRIBUTED_TO_EVENWHEN
    behind = _fell_behind(reason)
    assert reason == (f"the line fell {behind:.1f} seconds behind sending {sending}, and a "
                      "sender can catch up from at most 0.5")
    assert 0.8 <= behind < 2.0
    assert len((session if stalled == "session" else socket).sent) == 1


def _fell_behind(reason: str) -> float:
    """The seconds a failure of the line says it fell behind."""
    return float(reason.removeprefix("the line fell ").split()[0])


class _Silent:
    """A session sent the line's silence, started as it is made, whose first
    send blocks for ``stall`` seconds; when each frame was sent is kept."""

    def __init__(self, stall: float) -> None:
        self.started, self.stall = time.monotonic(), stall
        self.sent: list[float] = []

    def send(self, pcm: bytes) -> None:
        if self.stall:
            stall, self.stall = self.stall, 0.0
            time.sleep(stall)
        self.sent.append(time.monotonic())


def test_silence_stalled_past_the_bound_fails_saying_how_far_behind_it_fell(monkeypatch):
    monkeypatch.setattr(voice_line, "MOST_BEHIND_SECONDS", 0.5)
    session = _Silent(stall=0.8)
    silence = Silence(session)
    silence.start()
    time.sleep(2.0)
    failed = silence.stop()
    behind = _fell_behind(failed)
    assert failed == (f"the line fell {behind:.1f} seconds behind sending the simulated user's "
                      "session its silence, and a sender can catch up from at most 0.5")
    assert 0.8 <= behind < 2.0 and len(session.sent) == 1


def test_silence_behind_after_a_late_send_catches_up_no_faster_than_its_pace(monkeypatch):
    monkeypatch.setattr(voice_line, "BURST_SECONDS", 0.4)
    monkeypatch.setattr(voice_line, "CATCH_UP_SPEED", 1.5)
    session = _Silent(stall=1.0)
    silence = Silence(session)
    silence.start()
    time.sleep(3.0)
    stopping = time.monotonic()
    assert silence.stop() is None
    assert _paced([(when, b"") for when in session.sent])
    assert silence.ended >= stopping - CAUGHT_UP_FRAMES * FRAME_SECONDS


@pytest.mark.parametrize("speaker", ["agent", "counterpart"])
def test_a_frame_laid_at_a_slot_is_sent_as_the_clock_reaches_it(speaker):
    socket, session = _Socket(), _Session()
    line = _line(socket, session)
    line.start()
    time.sleep(0.1)
    with line.lock:
        line._lay(speaker, _loud(), after=20 * FRAME_BYTES)
    time.sleep(0.5)
    line.stop()
    [laid] = _slots(line.track(speaker, 0, line.ended))
    sent = (socket if speaker == "counterpart" else session).sent
    [at] = _sent_at(sent)
    assert laid == at == 20 and sent[at][0] >= laid * FRAME_SECONDS


def test_audio_is_laid_on_the_slot_it_is_sent_in():
    socket, session = _Socket([(0.30, _loud())]), _Session()
    line = _played(socket, session, 0.6)
    [laid] = _slots(line.track("agent", 0, line.ended))
    [at] = _sent_at(session.sent)
    assert _as_given(laid, socket, 0) and at == laid
    assert session.sent[at][0] >= laid * FRAME_SECONDS
    _recorded_as_sent(line)


def _recorded_as_sent(line: Line) -> None:
    """Each track holds, up to the line's end, the frames the other side was
    sent, and nothing else."""
    for speaker, to in (("agent", line.session), ("counterpart", line.agent)):
        sent = b"".join(frame for _when, frame in to.sent)
        assert line.track(speaker, 0, len(to.sent)) == sent
        assert line.ended >= len(to.sent)


def test_the_sessions_audio_is_laid_after_the_silence_its_timeline_puts_before_it():
    session = _Session([(0.10, Taken(AUDIO, 100, 140, pcm=_loud(2))),
                        (0.12, Taken(AUDIO, 640, 660, pcm=_loud())),
                        (0.12, Taken(HEARD, 50, 90, text="Hello")),
                        (0.13, Taken(SAID, 100, 140, text="Hi"))])
    line = _played(_Socket(), session, 0.9)
    first, second, last = _slots(line.track("counterpart", 0, line.ended))
    assert _as_given(first, session, 0) and (second - first, last - second) == (1, 26)
    assert [one.text for one in line.transcripts["heard"]] == ["Hello"]
    assert [one.text for one in line.transcripts["said"]] == ["Hi"]


def test_the_sessions_untimed_audio_is_laid_as_each_stretch_arrives():
    session = _Session([(0.10, Taken(AUDIO, pcm=_loud(2))),
                        (0.10, Taken(AUDIO, pcm=_loud())),
                        (0.60, Taken(AUDIO, pcm=_loud())),
                        (0.60, Taken(AUDIO, 1200, 1220, pcm=_loud()))])
    line = _played(_Socket(), session, 0.9)
    slots = _slots(line.track("counterpart", 0, line.ended))
    assert _as_given(slots[0], session, 0) and _as_given(slots[3], session, 2)
    # Each stretch follows on from the one before it or starts at the frame
    # it arrived at, and a timed stretch after an untimed one keeps no gap.
    assert [one - slots[0] for one in slots[:3]] == [0, 1, 2]
    assert slots[4] - slots[3] == 1


def test_a_close_right_after_done_is_no_failure_whichever_side_sees_it_first():
    # The agent sends a burst, then done, and closes at once; the sender to
    # the agent meets the close long before the slowed receiver has taken
    # the done.
    burst = [(0.05, _loud()) for _ in range(30)] + [(0.05, json.dumps({"type": "done"}))]
    socket = _Closing(burst, closes=0.06, slow=0.01)
    line = _played(socket, _Session(), 0.7)
    assert line.failed is None and line.done and line.closed
    assert len(_slots(line.track("agent", 0, line.now()))) == 30


@pytest.mark.parametrize("close", [None, Close(1011, "internal error")])
def test_a_close_before_done_but_a_normal_one_is_the_agents_failure(close):
    """A close frame of another code, or none, fails the line."""
    socket = _Closing([(0.05, _loud())], closes=0.06, slow=0.01, close=close)
    line = _played(socket, _Session(), 0.4)
    assert line.failed == ("the agent closed its voice channel before the conversation ended",
                           "the agent")
    assert not line.done


def test_a_normal_close_before_done_ends_the_line_as_done_does():
    """The agent's audio, then a close of code 1000 and no ``done``: the
    line is done, has not failed, and goes on, so what was sent plays out."""
    burst = [(0.05, _loud()) for _ in range(30)]
    socket = _Closing(burst, closes=0.06, slow=0.01, close=Close(1000, ""))
    line = _line(socket, _Session())
    line.start()
    deadline = time.monotonic() + 2.0
    while not (line.done or line.failed) and time.monotonic() < deadline:
        time.sleep(0.02)
    assert line.done and line.closed and line.failed is None and line.live()
    time.sleep(max(0.0, line.began + 0.9 - time.monotonic()))
    line.stop()
    assert len(_slots(line.track("agent", 0, line.now()))) == 30


def test_each_stretch_the_line_filled_on_the_agents_track_is_kept_up_to_where_it_is_read():
    """The agent speaks for a tenth of a second at 0.1 s and again at 0.4 s,
    the session in between: the line filled the agent's track before each,
    and from the end of the second to wherever the track is read to, a
    stretch cut where the reading ends; the session's track is not the
    agent's."""
    line = _played(_Socket([(0.10, _loud(5)), (0.40, _loud(5))]),
                   _Session([(0.20, Taken(AUDIO, pcm=_loud(3)))]), 0.8)
    track = line.track("agent", 0, line.ended)
    first, second = _slots(track)[0], _slots(track)[5]
    assert _slots(track) == [*range(first, first + 5), *range(second, second + 5)]

    def at(slot: int) -> float:
        return round(slot * FRAME_SECONDS, 3)

    assert line.filled(line.ended) == [[0.0, at(first)], [at(first + 5), at(second)],
                                       [at(second + 5), at(line.ended)]]
    assert line.filled(first + 7) == [[0.0, at(first)], [at(first + 5), at(first + 7)]]
    assert line.filled(second + 3) == [[0.0, at(first)], [at(first + 5), at(second)]]


def test_the_silence_after_the_agents_clear_is_its_own_and_neither_kept_nor_a_dropout():
    """The agent is truncated: it clears what has not played at 0.4 s, mid-word,
    and speaks again at 0.6 s. The line plays silence in between, after its
    clear, and keeps none of it, though the agent's speech is on both sides
    of it and the session silent; its track after its last audio is kept."""
    line = _played(_Socket([(0.10, _loud(40)), (0.40, json.dumps({"type": "clear"})),
                            (0.60, _loud(10))]), _Session(), 1.2)
    until = line.ended
    tracks = {speaker: line.track(speaker, 0, until) for speaker in ("agent", "counterpart")}
    slots = _slots(tracks["agent"])
    cut = next(at for at, slot in enumerate(slots) if slot != slots[0] + at)
    first, again = slots[0], slots[cut]
    assert again - slots[cut - 1] > 5 and slots[cut:] == list(range(again, again + 10))

    def at(slot: int) -> float:
        return round(slot * FRAME_SECONDS, 3)

    filled = line.filled(until)
    assert filled == [[0.0, at(first)], [at(again + 10), at(until)]]
    speech = {"recordings": {speaker: {"seconds": at(until)} for speaker in tracks},
              "utterances": utterances(tracks, turn_silence=0.7), "agent_filled": filled,
              "transcript": {"words": []}}
    assert measured(speech, tracks)["dropouts"] == {"agent": 0}


def test_clear_drops_the_frames_not_yet_played_and_instructions_are_placed_by_the_clock():
    socket = _Socket([(0.10, _loud(40)), (0.31, json.dumps({"type": "clear"})),
                      (0.40, json.dumps({"type": "instructions", "text": "Help with returns."})),
                      (0.50, json.dumps({"type": "call", "name": "get_orders",
                                         "arguments": {}, "result": {"orders": []}}))])
    line = _played(socket, _Session(), 0.7)
    kept = _slots(line.track("agent", 0, line.ended))
    assert _as_given(kept[0], socket, 0) and kept[-1] <= socket.taken[1] + 1
    [told] = line.instructions
    assert told["text"] == "Help with returns." and _as_given(_slot(told["at"]), socket, 2)
    [call] = line.calls
    assert (call["name"], call["via"]) == ("get_orders", VIA_CHANNEL)
    assert _as_given(_slot(call["at"]), socket, 3)
    assert line.track("agent", kept[-1] + 1, kept[-1] + 2) == SILENT_FRAME
    _recorded_as_sent(line)


#: Each format an agent may name.
FORMATS = [("pcm16", 8000), ("pcm16", 16000), ("pcm16", 24000), ("pcm16", 48000),
           ("mulaw", 8000), ("alaw", 8000)]
#: A sample of silence in each encoding.
SILENCE = {"pcm16": b"\0\0", "mulaw": b"\xff", "alaw": b"\xd5"}


def _tone(pitch: float, rate: int, frames: int) -> list[float]:
    """``frames`` frames at ``rate`` of a tone of ``pitch``, its peak 8000."""
    return [8000 * math.sin(2 * math.pi * pitch * at / rate + 0.3)
            for at in range(round(rate * FRAME_SECONDS) * frames)]


def _coded(encoding: str, samples: list[float]) -> bytes:
    """``samples`` in ``encoding``."""
    if encoding == "pcm16":
        return array.array("h", [round(one) for one in samples]).tobytes()
    return encoded(encoding, samples)


def _uncoded(encoding: str, coded: bytes) -> list[int]:
    """The samples ``coded`` holds in ``encoding``."""
    if encoding != "pcm16":
        return decoded(encoding, coded)
    held = array.array("h")
    held.frombytes(coded)
    return held.tolist()


def _pitch(samples: list[int], rate: int) -> float:
    """A tone's pitch, by how often it crosses zero."""
    crossings = sum(1 for one, other in pairwise(samples) if (one < 0) != (other < 0))
    return crossings / 2 / (len(samples) / rate)


def _peak(samples: list[int]) -> float:
    """A tone's peak, by its root mean square."""
    return math.sqrt(2 * sum(one * one for one in samples) / len(samples))


def test_an_agent_that_names_no_format_is_sent_and_laid_its_audio_byte_for_byte():
    """Noise both ways, which any filter would change."""
    noise = random.Random(7)
    theirs = bytes(noise.randrange(256) for _ in range(10 * FRAME_BYTES))
    mine = bytes(noise.randrange(256) for _ in range(10 * FRAME_BYTES))
    audio = AgentAudio.named_in({"type": "ready", "clock": 0.0})
    socket = _Socket([(0.30, theirs)])
    line = _played(socket, _Session([(0.10, Taken(AUDIO, pcm=mine))]), 0.7, audio)
    assert audio.recorded() == {"encoding": "pcm16", "sample_rate": 24000}
    assert theirs in line.track("agent", 0, line.now())
    assert mine in b"".join(frame for _when, frame in socket.sent)
    _recorded_as_sent(line)


@pytest.mark.parametrize("encoding, rate", FORMATS)
def test_the_agent_hears_and_speaks_in_the_format_its_ready_named(encoding, rate):
    """The counterpart says a tone from 0.1 s, and the agent another from
    0.3 s. The agent is sent frames of its format's size: silence as its
    encoding's own, and the counterpart's tone from the slot it was laid
    in, at its pitch and its peak. The agent's tone is laid on its track at
    the line's rate, as many frames as it sent from the slot it arrived in,
    at its pitch and its peak."""
    audio = AgentAudio(encoding, rate)
    socket = _Socket([(0.30, _coded(encoding, _tone(900, rate, 10)))])
    session = _Session([(0.10, Taken(AUDIO, pcm=_coded("pcm16", _tone(1100, SAMPLE_RATE, 20))))])
    line = _played(socket, session, 0.9, audio)
    frames = [frame for _when, frame in socket.sent]
    assert {len(frame) for frame in frames} == {audio.frame_bytes}
    silent = SILENCE[encoding] * (audio.frame_bytes // len(SILENCE[encoding]))
    spoken = [at for at, frame in enumerate(frames) if frame != silent]
    assert spoken == list(range(spoken[0], spoken[-1] + 1)) and len(spoken) in (20, 21)
    assert _as_given(spoken[0], session, 0) and frames[-1] == silent
    heard = _uncoded(encoding, b"".join(frames[spoken[1]:spoken[-2]]))
    assert _pitch(heard, rate) == pytest.approx(1100, rel=0.01)
    assert _peak(heard) == pytest.approx(8000, rel=0.02)
    track = line.track("agent", 0, line.ended)
    laid = _slots(track)
    assert laid == list(range(laid[0], laid[0] + 10)) and _as_given(laid[0], socket, 0)
    said = _uncoded("pcm16", track[(laid[0] + 1) * FRAME_BYTES:laid[-1] * FRAME_BYTES])
    assert _pitch(said, SAMPLE_RATE) == pytest.approx(900, rel=0.01)
    assert _peak(said) == pytest.approx(8000, rel=0.02)


@pytest.mark.parametrize("encoding, rate, pitch", [
    ("pcm16", 8000, 4400), ("pcm16", 8000, 6000), ("mulaw", 8000, 6000), ("alaw", 8000, 6000),
    ("pcm16", 16000, 9000)])
def test_a_tone_above_half_the_agents_rate_does_not_reach_it(encoding, rate, pitch):
    """A tone the agent's rate cannot carry, which would otherwise fold
    back below half of it, 6 kHz into 2 kHz at 8 kHz: what the agent hears
    while it sounds is no louder than its encoding's least step, 60 dB under
    the tone. Its first and last frames are passed over, where it starts
    and stops at once, which is heard at every pitch."""
    socket = _Socket()
    session = _Session([(0.10, Taken(AUDIO, pcm=_coded("pcm16", _tone(pitch, SAMPLE_RATE, 20))))])
    line = _played(socket, session, 0.8, AgentAudio(encoding, rate))
    sounds = _slots(line.track("counterpart", 0, line.now()))
    assert len(sounds) == 20
    heard = _uncoded(encoding, b"".join(frame for _when, frame in socket.sent[sounds[1]:sounds[-1]]))
    assert len(heard) == 18 * round(rate * FRAME_SECONDS)
    assert max(abs(one) for one in heard) <= 8


@pytest.mark.parametrize("encoding, rate, sent, size", [
    ("mulaw", 8000, 200, 160), ("pcm16", 16000, FRAME_BYTES, 640)])
def test_audio_not_in_whole_frames_of_the_agents_format_fails_naming_their_size(
        encoding, rate, sent, size):
    line = _played(_Socket([(0.05, _loud()[:sent])]), _Session(), 0.2, AgentAudio(encoding, rate))
    assert line.failed == (f"the agent sent {sent} bytes of audio, and its audio, {encoding} at "
                           f"{rate} samples a second, must be sent in frames of {size} bytes",
                           "the agent")


def test_clear_at_8khz_drops_what_had_not_played_and_what_follows_carries_none_of_it():
    """A tone of 40 frames from 0.1 s, cleared at 0.31 s, then silence at
    0.4 s: the track keeps the tone to the clear, and the silence is laid
    silent, with nothing of the tone the conversion held."""
    audio = AgentAudio("pcm16", 8000)
    socket = _Socket([(0.10, _coded("pcm16", _tone(900, 8000, 40))),
                      (0.31, json.dumps({"type": "clear"})),
                      (0.40, bytes(5 * audio.frame_bytes))])
    line = _played(socket, _Session(), 0.7, audio)
    kept = _slots(line.track("agent", 0, line.ended))
    assert _as_given(kept[0], socket, 0) and kept[-1] <= socket.taken[1] + 1
    assert len(line.tracks["agent"]) >= 24 * FRAME_BYTES


#: How far the agent's clock is ahead of the player's.
OFFSET = 100.0
#: A traceparent for a channel opened in a test.
TRACEPARENT = "00-" + "1" * 32 + "-" + "2" * 16 + "-01"


def _reported(kind: str) -> dict:
    """A frame reporting a call, or the instructions the agent runs under."""
    return ({"type": "call", "name": "get_orders", "arguments": {}, "result": {"orders": []}}
            if kind == "call" else {"type": "instructions", "text": "Help with returns."})


@pytest.mark.parametrize("kind", ["call", "instructions"])
@pytest.mark.parametrize("made", [0.20, None, 1.4])
def test_a_report_is_placed_at_the_time_its_at_gives_and_never_after_it_arrived(kind, made):
    """The agent speaks from 0.1 s to 0.3 s and from 0.8 s, and its report
    arrives at 0.6 s. With an ``at`` of 0.2 s on its clock, the report is
    placed there, in its first response; with none, or one after it
    arrived by less than a second, as it arrived, in its second."""
    report = _reported(kind)

    def reported() -> str:
        if made is not None:
            report["at"] = socket.line.began_unix + OFFSET + made
        return json.dumps(report)

    socket = _Socket([(0.10, _loud(10)), (0.60, reported), (0.80, _loud(10))])
    line = _played(socket, _Session(), 1.2, offset=OFFSET)
    [placed] = line.calls if kind == "call" else line.instructions
    first = made == 0.20
    if first:
        assert placed["at"] == 0.2
    else:
        assert _as_given(_slot(placed["at"]), socket, 1)
    spoken = utterances({"agent": line.track("agent", 0, line.ended)}, turn_silence=0.3)
    responses = spoken_turns(spoken, [], line.calls, line.instructions)
    assert len(responses) == 2
    if kind == "call":
        assert [len(one["calls"]) for one in responses] == [int(first), int(not first)]
    else:
        assert [one["instructions"] for one in responses] == [
            "Help with returns." if first else "", "Help with returns."]


@pytest.mark.parametrize("kind", ["call", "instructions"])
@pytest.mark.parametrize("given, said", [
    ('"soon"', "'soon'"), ("true", "True"), ("null", "None"), ("NaN", "nan"),
    ("-Infinity", "-inf")])
def test_an_at_that_is_no_finite_number_is_a_frame_out_of_the_protocol(kind, given, said):
    frame = json.dumps(_reported(kind))[:-1] + f', "at": {given}}}'
    line = _played(_Socket([(0.05, frame)]), _Session(), 0.2)
    assert line.failed == (f"the agent sent a frame of type {kind} with at set to {said}. at must be "
                           "its Unix time, in seconds, on the clock from its ready message", "the agent")


@pytest.mark.parametrize("kind", ["call", "instructions"])
@pytest.mark.parametrize("made, why", [
    (lambda: 0, ", before the channel was opened"),
    (lambda: time.time() + OFFSET - 3.0, ", before the channel was opened"),
    (lambda: (time.time() + OFFSET) * 1000, ", after the frame arrived"),
    (lambda: time.time() + OFFSET + 3.0, ", after the frame arrived")])
def test_an_at_far_from_the_channel_is_a_time_on_another_clock_and_out_of_the_protocol(
        kind, made, why):
    """An ``at`` more than a second before the channel was opened, such as
    0 or a time on another clock, or more than a second after its frame
    arrived, such as one in milliseconds, fails the line as the agent's."""
    report = {**_reported(kind), "at": made()}
    line = _played(_Socket([(0.30, json.dumps(report))]), _Session(), 0.5, offset=OFFSET)
    reason, charged = line.failed
    assert reason.startswith(f"the agent sent a frame of type {kind} with at set to ")
    assert reason.endswith(f"{why}. at must be its Unix time, in seconds, on the clock from its "
                           "ready message")
    assert charged == "the agent"


def test_an_at_too_large_for_a_float_is_out_of_the_protocol():
    frame = json.dumps(_reported("call"))[:-1] + f', "at": {10 ** 400}}}'
    line = _played(_Socket([(0.05, frame)]), _Session(), 0.2)
    reason, charged = line.failed
    assert reason.startswith("the agent sent a frame of type call with at set to 1000")
    assert reason.endswith("0. at must be its Unix time, in seconds, on the clock from its ready message")
    assert charged == "the agent"


def test_an_at_less_than_a_second_before_the_channel_was_opened_is_kept():
    """Half a second before the line started, and so before the channel was
    opened, is within the offset's error: the report is placed there, before
    the episode's start."""
    def reported() -> str:
        return json.dumps({**_reported("call"), "at": socket.line.began_unix + OFFSET - 0.5})

    socket = _Socket([(0.30, reported)])
    line = _played(socket, _Session(), 0.5, offset=OFFSET)
    assert line.failed is None
    [placed] = line.calls
    assert placed["at"] == -0.5


def test_the_offset_is_the_agents_clock_as_ready_arrives_however_long_it_took_to_send(
        monkeypatch):
    """An agent that opens what it needs for 1.2 s before it sends ``ready``
    is read through an offset that time adds nothing to: the offset is
    ``OFFSET`` less the time from the agent's stamping its clock to the
    frame's arrival, which falls between the stamp and the channel's
    return."""
    stamped: list[float] = []

    def agent(socket):
        time.sleep(1.2)
        stamped.append(time.time())
        socket.send(json.dumps({"type": "ready", "clock": stamped[0] + OFFSET}))
        with contextlib.suppress(Exception):
            socket.recv(timeout=2)

    with serve(agent, "127.0.0.1", 0) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        monkeypatch.setenv("AGENT_VOICE_URL", f"ws://127.0.0.1:{server.socket.getsockname()[1]}")
        endpoint = voice_endpoint(url_env_var="AGENT_VOICE_URL", session_id_header="X-Session-Id")
        with contextlib.ExitStack() as held:
            opened = open_channel(held, *channel_address(endpoint, "session", {}, TRACEPARENT))
            returned = time.time()
        server.shutdown()
    assert not isinstance(opened, str), opened
    assert OFFSET - (returned - stamped[0]) <= opened[1] <= OFFSET


def test_the_channel_closes_at_once_though_the_agent_streamed_on_unread(monkeypatch):
    """An agent that streams a frame every 20 ms, as one sending silence
    between what it says does, for a second the line no longer reads: the
    agent's answer to the close is still read, and the channel closes well
    within the client's close timeout."""
    def agent(socket):
        socket.send(json.dumps({"type": "ready", "clock": time.time()}))
        with contextlib.suppress(Exception):
            while True:
                socket.send(bytes(960))
                time.sleep(0.02)

    with serve(agent, "127.0.0.1", 0) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        monkeypatch.setenv("AGENT_VOICE_URL", f"ws://127.0.0.1:{server.socket.getsockname()[1]}")
        endpoint = voice_endpoint(url_env_var="AGENT_VOICE_URL", session_id_header="X-Session-Id")
        with contextlib.ExitStack() as held:
            opened = open_channel(held, *channel_address(endpoint, "session", {}, TRACEPARENT))
            assert not isinstance(opened, str), opened
            time.sleep(1.0)
            began = time.monotonic()
        took = time.monotonic() - began
        server.shutdown()
    assert took < 2


def test_a_stretch_after_a_gap_carries_nothing_of_the_stretch_before():
    """An agent at 8 kHz sends half a second of tone at 0.05 s and, a second
    after it has played, 200 ms of silence and then speech: its second
    utterance starts as the speech does, with nothing of the tone's end laid
    at the silence's start."""
    audio = AgentAudio("pcm16", 8000)
    second = [0.0] * (round(8000 * FRAME_SECONDS) * 10) + _tone(500, 8000, 25)
    socket = _Socket([(0.05, _coded("pcm16", _tone(900, 8000, 25))),
                      (1.55, _coded("pcm16", second))])
    line = _played(socket, _Session(), 2.4, audio)
    spoken = utterances({"agent": line.track("agent", 0, line.ended)}, turn_silence=0.5)
    assert len(spoken) == 2
    assert _as_given(_slot(spoken[1]["started"]) - 10, socket, 1)


class _Stamped(_Socket):
    """The agent's line where each frame carries the time the agent made it, as a media stream's
    timestamp gives it: each arrival ``(seconds, (frame, made))`` is taken as it is due and
    stamped ``made`` seconds after the line began, however late it came."""

    def take(self, timeout: float):
        held = self._arrived(timeout)
        if held is None:
            return None
        frame, made = held
        return Received(frame, self.line.began_unix + made)


def _word_on_the_line(stall: float) -> tuple[bytes, list[int], int]:
    """The agent's track, the slots of its loud frames and how many loud frames the session was
    sent, for a word of 25 frames of tone at 8
    kHz made from 0.1 s, each frame stamped as it was made, the frames from the tenth on
    reaching the line ``stall`` seconds late, all at once."""
    audio = AgentAudio("mulaw", 8000)
    word = _coded("mulaw", _tone(700, 8000, 25))
    size = audio.frame_bytes
    arrivals = []
    for at in range(25):
        made = 0.1 + at * FRAME_SECONDS
        arrives = made if at < 10 else 0.1 + 10 * FRAME_SECONDS + stall
        arrivals.append((arrives, (word[at * size:(at + 1) * size], made)))
    socket, session = _Stamped(arrivals), _Session()
    line = _played(socket, session, 1.2, audio)
    track = line.track("agent", 0, line.ended)
    return track, _slots(track), len(_sent_at(session.sent))


def test_audio_that_reaches_the_line_late_and_all_at_once_is_laid_where_it_was_made():
    """A stall of 300 ms in the middle of the word moves none of it: the word is laid as one
    stretch, the same audio steady delivery lays, and the session hears all of it."""
    steady, steady_slots, heard = _word_on_the_line(0.0)
    stalled, stalled_slots, heard_late = _word_on_the_line(0.3)
    assert heard_late == heard == len(steady_slots)
    assert stalled_slots == list(range(stalled_slots[0], stalled_slots[0] + len(steady_slots)))
    first, last = steady_slots[0], steady_slots[-1] + 1
    begun = stalled_slots[0]
    assert (stalled[begun * FRAME_BYTES:(begun + last - first) * FRAME_BYTES]
            == steady[first * FRAME_BYTES:last * FRAME_BYTES])


def test_a_stretch_sent_ahead_of_its_playing_is_converted_as_one():
    """An agent at 8 kHz that sends a stretch in bursts of 100 ms, each 10 ms
    after the one before, so its track never runs dry, is laid exactly what
    converting its frames one after another gives: nothing of the
    conversion is dropped between them."""
    frames = 25
    tone = _coded("pcm16", _tone(900, 8000, frames))
    size = AgentAudio("pcm16", 8000).frame_bytes
    sent = [tone[at * size:(at + 1) * size] for at in range(frames)]
    bursts = [b"".join(sent[at:at + 5]) for at in range(0, frames, 5)]
    socket = _Socket([(0.05 + at * 0.01, one) for at, one in enumerate(bursts)])
    line = _played(socket, _Session(), 0.8, AgentAudio("pcm16", 8000))
    whole = AgentAudio("pcm16", 8000)
    converted = b"".join(whole.heard(one) for one in sent)
    track = bytes(line.tracks["agent"])
    first = _slots(track)[0]
    assert track[first * FRAME_BYTES:first * FRAME_BYTES + len(converted)] == converted


def test_the_calls_the_agents_spans_record_are_placed_through_the_clock_offset():
    began, offset = 1_700_000_000.0, 2.5
    span = Span(trace_id="t", name="execute_tool get_orders",
                start=int((began + offset + 1.25) * 1e9),
                attributes={"gen_ai.operation.name": "execute_tool",
                            "gen_ai.tool.name": "get_orders",
                            "gen_ai.tool.call.arguments": "{}",
                            "gen_ai.tool.call.result": '{"orders": []}'})
    timed, calls, told = from_spans([span], offset, began)
    assert [at for at, _ in timed] == [1.25]
    assert calls == [{"name": "get_orders", "arguments": {}, "result": {"orders": []},
                      "error": None, "via": "otel", "at": 1.25}]
    assert told == []


def test_each_span_is_put_on_the_agents_utterance_it_started_in():
    turns = [{"sender": "counterpart", "started": 1.0, "ended": 3.0},
             {"sender": "agent", "started": 5.0, "ended": 21.0},
             {"sender": "agent", "started": 23.0, "ended": 26.0}]
    model = Span(trace_id="t", name="chat", start=0,
                 attributes={"gen_ai.operation.name": "chat", "gen_ai.request.model": "m"})
    tool = Span(trace_id="t", name="execute_tool get_orders", start=0,
                attributes={"gen_ai.operation.name": "execute_tool"})
    marked = Span(trace_id="t", name="changed code", start=0,
                  attributes={"evenwhen.fault_ran": True})
    spanned(turns, [(4.8, model), (5.2, tool), (22.0, model), (23.5, marked), (30.0, tool)],
             "00-t-s-01")
    assert [(turn["spans"], len(turn["model_calls"])) for turn in turns[1:]] == [
        (2, 1), (3, 1)]
    assert [turn.get("fault_ran") for turn in turns[1:]] == [None, [True]]


class _Played:
    """A track as a line holds it, for :class:`_Heard`."""

    def __init__(self, pcm: bytes) -> None:
        self.pcm = pcm

    def track(self, _speaker: str, start: int, until: int) -> bytes:
        held = self.pcm[start * FRAME_BYTES:until * FRAME_BYTES]
        return held.ljust((until - start) * FRAME_BYTES, b"\0")


@pytest.mark.parametrize("turn_silence", [round(0.10 + step / 100, 2) for step in range(191)])
def test_the_player_and_the_recording_end_an_utterance_after_the_same_silence(turn_silence):
    silent, hangover = silent_frames(turn_silence), hangover_frames()
    for gap, apart in ((hangover + silent - 1, False), (hangover + silent, True)):
        pcm = _loud(5) + _quiet(gap) + _loud(5)
        recorded = utterances({"agent": pcm}, turn_silence=turn_silence)
        assert (len(recorded) == 2) is apart
        heard = _Heard("agent")
        heard.follow(_Played(pcm), 5 + gap)
        assert (5 + gap - heard.last >= silent) is apart


#: A call as :class:`_Playing` takes it, with no cue, no pause and a call of at most a minute,
#: the turn silence the endpoint's by default.
_ENDPOINT = voice_endpoint(url_env_var="DESK_VOICE_URL", session_id_header="X-Session-Id")
_ASKED = CallAsked(conversation="attempt", brief={"text": "", "given": {}}, manner=None,
                   names=["the agent", "the customer"], agent_opens=False,
                   reached=AgentReached("ws://127.0.0.1:9/v1", {}, None, ()),
                   limits=CallLimits(60.0, _ENDPOINT.turn_silence, _ENDPOINT.done_after_silence),
                   interrupts=None, pauses=None, seed=0)


def _playing(line, *, interrupts: float | None = None) -> _Playing:
    """The call :data:`_ASKED`, its agent's responses cut into at the share ``interrupts``, in
    play on ``line``."""
    return _Playing(line=line, asked=dataclasses.replace(_ASKED, interrupts=interrupts),
                    conducting=Conducting(SimpleNamespace(cut_in=CUT_IN), None, {}, Path()))


class _Both:
    """Two tracks as a line holds them, for :class:`_Heard`, with what the
    counterpart's session says it said, ``said``."""

    def __init__(self, tracks: dict[str, bytes], said: str = "") -> None:
        self.tracks = tracks
        self.lock = threading.Lock()
        self.transcripts = {SAID: [Taken(SAID, 0.0, 0.0, said)]}

    def track(self, speaker: str, start: int, until: int) -> bytes:
        held = self.tracks[speaker][start * FRAME_BYTES:until * FRAME_BYTES]
        return held.ljust((until - start) * FRAME_BYTES, b"\0")


@pytest.mark.parametrize("over_the_customer", [False, True])
@pytest.mark.parametrize("cut_off", [False, True])
def test_the_player_and_the_recording_end_speech_cut_off_at_its_last_loud_frame(
        cut_off, over_the_customer):
    """The agent's speech stops at once, its audio dropped, or fades, with
    the customer silent or speaking over it: the line's reading and the
    recording's end it in the same slot, with the cut-off speech's last loud
    frame and the faded speech's hangover after it."""
    agent = _loud(10) + (SILENT_FRAME * 40 if cut_off else _quiet(40))
    customer = (SILENT_FRAME * 5 + _loud(20) + _quiet(25) if over_the_customer
                else SILENT_FRAME * 50)
    recorded = utterances({"agent": agent, "counterpart": customer}, turn_silence=0.3)
    playing = _playing(_Both({"agent": agent, "counterpart": customer}))
    playing._follow(50, silent_frames(0.3))
    [ended] = [round(one["ended"] / FRAME_SECONDS) for one in recorded
               if one["speaker"] == "agent"]
    assert ended == (10 if cut_off else 10 + hangover_frames())
    assert playing.heard["agent"].last == ended


@pytest.mark.parametrize("after", range(0, 9))
def test_the_player_and_the_recording_cut_a_hangover_where_the_other_side_starts(after):
    """The customer starts ``after`` frames past the agent's last loud
    frame: the line's reading and the recording's end the agent's speech in
    the same slot, and agree on whether the customer started over it."""
    agent = _loud(10) + _quiet(40)
    customer = SILENT_FRAME * (10 + after) + _loud(10) + _quiet(30 - after)
    recorded = utterances({"agent": agent, "counterpart": customer}, turn_silence=0.3)
    playing = _playing(_Both({"agent": agent, "counterpart": customer}))
    playing._follow(50, silent_frames(0.3))
    ended = round(recorded[0]["ended"] / FRAME_SECONDS)
    assert playing.heard["agent"].last == ended
    assert ended == min(10 + after, 10 + hangover_frames())


def test_a_reading_that_comes_late_finds_the_utterances_the_recording_holds():
    """The agent pauses for exactly the turn silence after its hangover and
    speaks again, and the line is read only once both have played, as a
    player that wakes late reads it: the reading still ends the first
    utterance before the second begins, and counts two responses, as the
    recording does."""
    silent, hangover = silent_frames(0.3), hangover_frames()
    agent = _loud(5) + SILENT_FRAME * (hangover + silent) + _loud(5) + SILENT_FRAME * 40
    slots = len(agent) // FRAME_BYTES
    customer = SILENT_FRAME * slots
    recorded = utterances({"agent": agent, "counterpart": customer}, turn_silence=0.3)
    playing = _playing(_Both({"agent": agent, "counterpart": customer}))
    assert len(recorded) == 2
    assert playing._follow(slots, silent) == ["agent", "agent"] and playing.responses == 2


class _Cued(_Both):
    """Two tracks as a line holds them, keeping each instruction the
    counterpart's session is sent, for :meth:`_Playing._cue`."""

    def __init__(self, tracks: dict[str, bytes]) -> None:
        super().__init__(tracks)
        self.told: list[str] = []

    def instruct(self, text: str) -> bool:
        self.told.append(text)
        return True


@pytest.mark.parametrize("skipped, cued", [
    ((), [(30, 1), (130, 2)]), (range(26, 45), [(45, 1), (130, 2)]),
    (range(26, 75), [(130, 2)])],
    ids=["read-every-slot", "read-late-while-it-goes-on", "read-late-once-it-is-over"])
def test_a_cue_is_sent_at_the_first_reading_from_its_due_slot_while_the_response_goes_on(
        monkeypatch, skipped, cued):
    """The agent's two responses run from slot 10 to 50 and from 110 to 150, each
    cued 20 slots in. The line is read at every slot, or, as a player that wakes
    late reads it, not at the slots ``skipped``: each cue is sent at the first
    reading from its due slot on while its response goes on; a response over by
    then is not cued, and its number is spent."""
    monkeypatch.setattr(spoken, "CUE_AFTER_SECONDS", 20 * FRAME_SECONDS)
    agent = (SILENT_FRAME * 10 + _loud(40) + SILENT_FRAME * 60 + _loud(40)
             + SILENT_FRAME * 60)
    slots = len(agent) // FRAME_BYTES
    line = _Cued({"agent": agent, "counterpart": SILENT_FRAME * slots})
    playing = _playing(line, interrupts=1.0)
    for now in range(1, slots + 1):
        if now not in skipped:
            playing._follow(now, silent_frames(0.3))
    assert playing.cues == [{"at": round(at * FRAME_SECONDS, 3), "response": number}
                            for at, number in cued]
    assert line.told == [CUT_IN] * len(cued) and playing.responses == 2


def _hangs_up_at(agent: bytes, caller: bytes) -> int | None:
    """The first slot at which the counterpart, whose goodbye is ``caller``,
    hangs up on ``agent``, read slot by slot as the call plays; None where it
    does not before the tracks end."""
    playing = _playing(_Both({"agent": agent, "counterpart": caller}, " Thanks. Bye."))
    silent = silent_frames(playing.limits.turn_silence)
    for now in range(1, len(agent) // FRAME_BYTES + 1):
        playing._follow(now, silent)
        if all(heard.started is None for heard in playing.heard.values()):
            since = now - max(heard.last for heard in playing.heard.values())
            if playing._hangs_up(now, since):
                return now
    return None


@pytest.mark.parametrize("answers_after", [0.6, 4.9, None])
def test_the_counterpart_hangs_up_after_the_agents_answer_to_its_goodbye(answers_after):
    """The agent answers the goodbye promptly, or 4.9 seconds after it, or
    never: the counterpart hangs up 3 seconds after the answer ends, never
    over it, and 8 seconds after the goodbye where it never comes."""
    goodbye = SILENT_FRAME * 10 + _loud(50) + SILENT_FRAME * 700
    slots = len(goodbye) // FRAME_BYTES
    if answers_after is None:
        agent = SILENT_FRAME * slots
    else:
        start = 60 + round(answers_after / FRAME_SECONDS)
        agent = SILENT_FRAME * start + _loud(50) + SILENT_FRAME * (slots - start - 50)
    hung_up = _hangs_up_at(agent, goodbye)
    spoken_last = round(max(one["ended"] for one in utterances(
        {"agent": agent, "counterpart": goodbye}, turn_silence=0.7)) / FRAME_SECONDS)
    waited = spoken.HANG_UP_SECONDS if answers_after is not None else (
        spoken.UNANSWERED_GOODBYE_SECONDS)
    assert hung_up == spoken_last + silent_frames(waited)


class _Hears:
    """A transcriber that gives ``whole`` for the first track it is sent and
    ``again`` for each one after, or fails on those where it ``fails``; each
    unit it is called under and how long what it was sent lasts are kept."""

    model = "a transcriber"

    def __init__(self, whole, again=(), *, fails=False) -> None:
        self.whole, self.again, self.fails = whole, again, fails
        self.sent: list[tuple[str, float]] = []

    def transcribe(self, pcm: bytes, *, log, unit: str) -> list[dict]:
        self.sent.append((unit, seconds_of(pcm)))
        if len(self.sent) == 1:
            return [dict(one) for one in self.whole]
        if self.fails:
            raise SeatFailed("the transcriber could not be reached")
        return [dict(one) for one in self.again]


#: A track of 6 seconds that speaks from 0.5 to 1.5 s and from 3.0 to 4.0 s.
TWO_SAID = (SILENT_FRAME * 25 + _loud(50) + _quiet(75) + _loud(50) + _quiet(100))
#: The words a transcriber hears of the first, and none of the second.
FIRST_HEARD = [{"text": "Hello", "started": 0.5, "ended": 1.0, "confidence": 0.9},
               {"text": "there.", "started": 1.0, "ended": 1.5, "confidence": 0.9}]


def test_speech_the_transcriber_dropped_is_transcribed_again_on_its_own_and_placed():
    """The second utterance, 3.0 to 4.12 s with its hangover, is sent again
    with 0.2 s of the track either side, and its words are placed on the
    track."""
    heard = _Hears(FIRST_HEARD, [{"text": "Refund?", "started": 0.3, "ended": 0.9,
                                  "confidence": 0.8}])
    words, retried = transcribed(heard, TWO_SAID, log=None, unit="a:transcriber:agent",
                                 turn_silence=0.7)
    assert words == [*FIRST_HEARD, {"text": "Refund?", "started": 3.1, "ended": 3.7,
                                    "confidence": 0.8}]
    assert retried == [{"started": 3.0, "ended": 4.12, "words": 1}]
    assert heard.sent == [("a:transcriber:agent", 6.0), ("a:transcriber:agent:retry:1", 1.52)]


@pytest.mark.parametrize("fails", [False, True])
def test_speech_still_not_transcribed_is_marked_in_its_turn_and_in_no_word(fails):
    """Transcribed again, the stretch gives no words, or its call fails: the
    turn's text holds the mark over it, and the transcript's words don't."""
    heard = _Hears(FIRST_HEARD, fails=fails)
    words, retried = transcribed(heard, TWO_SAID, log=None, unit="a:transcriber:agent",
                                 turn_silence=0.7)
    assert words == FIRST_HEARD
    assert retried == [{"started": 3.0, "ended": 4.12, "words": 0}]
    assert len(heard.sent) == 2
    transcript = {"words": [{"speaker": "agent", **one} for one in words],
                  "retried": [{"speaker": "agent", **one} for one in retried]}
    spoken = utterances({"agent": TWO_SAID}, turn_silence=0.7)
    turns = spoken_turns(spoken, marked(transcript["words"], transcript["retried"]), [])
    assert [turn["text"] for turn in turns] == ["Hello there.", UNTRANSCRIBED]
    assert [unmarked(turn["text"]) for turn in turns] == ["Hello there.", ""]


def test_a_track_whose_speech_the_words_cover_is_transcribed_once():
    heard = _Hears([*FIRST_HEARD, {"text": "Bye.", "started": 3.0, "ended": 4.0,
                                   "confidence": 0.9}])
    words, retried = transcribed(heard, TWO_SAID, log=None, unit="a:transcriber:agent",
                                 turn_silence=0.7)
    assert len(words) == 3 and retried == [] and len(heard.sent) == 1
