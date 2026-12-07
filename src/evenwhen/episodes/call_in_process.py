"""The simulated caller in the engine's process (`episodes/call_interface.py`).

The caller conducts each call on a live session of its own, told its instructions by the engine
(`episodes/model_prompt.py`): its brief and the manner the call drew under the fixed words of a
phone call, the opening where it opens the call, and the cue that has it cut into the agent's
response. It plays the call (`episodes/spoken.py`), hears its recording with its transcriber, and
keeps its record of the run in the run's own folder, as the lab keeps the judge's
(`evaluation/run_records.py`): the live session's and the transcriber's call logs, and each call's
recording, staged as the call ends and kept once the pass publishes its row. The record is read
back by :class:`~evenwhen.evaluation.call_record_in_process.InProcessCallRecord`.
"""
from __future__ import annotations

import shutil
import threading
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any

from evenwhen.authoring.reply import AGENT_SENDER, COUNTERPART_SENDER
from evenwhen.core.call_log import CallLog
from evenwhen.core.contracts import COUNTERPART_STAGE, TRANSCRIBER_STAGE
from evenwhen.core.model_clients import Transcription
from evenwhen.core.refusal import Refusal
from evenwhen.episodes.agent_line import AgentLine
from evenwhen.episodes.call_interface import (
    CallAsked,
    CallEnded,
    CallStopped,
    NotConducted,
    TurnEnded,
    Unheard,
    by_telephone,
)
from evenwhen.episodes.model_prompt import (
    CUT_IN,
    OPENING,
    SPOKEN_PROMPT_VERSION,
    spoken_instructions,
)
from evenwhen.episodes.seats import LiveCounterpart, LiveSession
from evenwhen.episodes.shown_brief import render_brief
from evenwhen.episodes.spoken import Conducting, PlayStopped, Untranscribed, play_spoken
from evenwhen.episodes.voice_channel import ChannelLine
from evenwhen.runs import artifacts as run_artifacts


class InProcessCaller:
    """The simulated caller played by ``live``, a live counterpart, its recordings heard by
    ``transcriber``."""

    #: What the session is sent, appended to its instructions, to cut into the agent's response.
    cut_in = CUT_IN

    def __init__(self, live: LiveCounterpart, transcriber: Transcription) -> None:
        self.live, self.transcriber = live, transcriber
        self._logs: dict[str, CallLog] = {}
        self._staged: Path | None = None
        self._kept: Path | None = None
        self._calls: dict[str, Conducting] = {}
        self._lock = threading.Lock()

    @property
    def stage(self) -> str:
        return self.live.stage

    def describe(self) -> dict[str, Any]:
        return {"counterpart": self.live.describe(), "transcriber": self.transcriber.describe()}

    def begin(self, run: str, *, resume: bool) -> None:
        """Log the pass's calls in the run's call logs of the simulated user and the
        transcriber, emptied first unless the pass resumes the run, and stage its recordings in
        the run's folder, clearing what a pass that never finished left staged."""
        folder = Path(run)
        self._logs = {stage: CallLog(run_artifacts.call_log(folder, stage), truncate=not resume)
                      for stage in (COUNTERPART_STAGE, TRANSCRIBER_STAGE)}
        self._kept = folder / run_artifacts.RECORDINGS_DIR
        self._staged = self._kept / run_artifacts.STAGED_DIR
        shutil.rmtree(self._staged, ignore_errors=True)

    def end(self) -> None:
        for log in self._logs.values():
            log.close()

    def open(self, brief: Mapping[str, Any], *, manner: str | None, opens: bool, log: CallLog,
             unit: str, wait: float) -> LiveSession:
        """A session of the caller's for one call, told ``brief``, as its author wrote it, and
        ``manner``, None where the call drew none, and given the opening where it ``opens``
        the call; recorded in ``log`` under ``unit``, open within ``wait`` seconds."""
        return self.live.open(spoken_instructions(brief=render_brief(brief), manner=manner,
                                                  opens=opens),
                              opening=OPENING if opens else None,
                              template_version=SPOKEN_PROMPT_VERSION, log=log, unit=unit,
                              wait=wait)

    def call(self, asked: CallAsked, line: AgentLine | None = None
             ) -> Iterator[TurnEnded | CallEnded | NotConducted | Unheard | CallStopped]:
        if self._staged is None:
            raise RuntimeError("a call was asked before the pass began")
        if line is None and by_telephone(asked.reached.url):
            raise Refusal(f"the agent is at {asked.reached.url}, a phone number or SIP address, "
                          "and the engine in this process calls an agent only at a WebSocket "
                          "address",
                          ". Evenwhen's service calls a phone number or SIP address; give the "
                          "agent's WebSocket address to run here.")
        conducting = Conducting(self, self.transcriber, self._logs, self._staged)
        with self._lock:
            self._calls[asked.conversation] = conducting
        try:
            ended = yield from play_spoken(asked, line or ChannelLine(asked.reached),
                                           conducting)
        except PlayStopped:
            yield CallStopped()
            return
        except Untranscribed as unheard:
            yield Unheard(str(unheard))
            return
        finally:
            with self._lock:
                self._calls.pop(asked.conversation, None)
        yield ended

    def turn_read(self, conversation: str, failed: str | None) -> None:
        with self._lock:
            self._calls[conversation].answers.append(failed)

    def hang_up(self, conversation: str) -> None:
        with self._lock:
            held = self._calls.get(conversation)
        if held is not None:
            held.stop.set()

    def keep(self, conversations: Sequence[str]) -> None:
        if self._staged is None or self._kept is None:
            return
        for conversation in conversations:
            for speaker in (AGENT_SENDER, COUNTERPART_SENDER):
                name = Path(run_artifacts.recording(conversation, speaker)).name
                staged = self._staged / name
                if staged.is_file():
                    staged.replace(self._kept / name)
