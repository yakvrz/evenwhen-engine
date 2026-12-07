"""The simulated user, the simulated caller and its record of calls, the judge, the estimate and the
library of standards reached through JSON text alone, as they are in another process: each played in this process behind Evenwhen's service
(`evaluation/service.py`), reached through the service's client
(`evaluation/service_client.py`), the text handed from one to the other in this process. An
agent's line the caller supplies crosses as messages (`episodes/carried_line.py`), over a queue
each way, its far end answering on a thread of its own.
"""
from __future__ import annotations

import queue
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from evenwhen.episodes.agent_line import AgentLine
from evenwhen.episodes.call_interface import SimulatedCaller
from evenwhen.episodes.carried_line import CarriedLine, LineCarrier, Message
from evenwhen.episodes.simulated_user import SimulatedUser
from evenwhen.evaluation.estimate_interface import Estimating
from evenwhen.evaluation.judge_interface import Judging
from evenwhen.evaluation.service import Service
from evenwhen.evaluation.service_client import ServiceClient
from evenwhen.package.call_record import CallRecord
from evenwhen.package.library import Library


class Kept:
    """``service``, keeping every request it took, in order: each call's name and JSON text,
    a judging pass as ``judge.judged``."""

    def __init__(self, service: Service) -> None:
        self.service = service
        self.requests: list[tuple[str, str]] = []
        #: What each call gave back, each JSON text in order.
        self.answers: list[str] = []
        #: Each text of a supplied line that crossed, either way, and how many frames of audio.
        self.line_texts: list[str] = []
        self.line_frames = 0

    def answer(self, call: str, body: str) -> str:
        self.requests.append((call, body))
        return self.service.answer(call, body)

    def judged(self, body: str) -> Iterator[str]:
        self.requests.append(("judge.judged", body))
        return self.service.judged(body)

    def called(self, body: str, line: AgentLine | None = None) -> Iterator[str]:
        self.requests.append(("caller.call", body))
        crossing = None if line is None else _Crossing(line, self)
        try:
            for given in self.service.called(body, None if crossing is None
                                             else crossing.carried):
                self.answers.append(given)
                yield given
        finally:
            if crossing is not None:
                crossing.close()


class _Crossing:
    """``line`` carried as messages: :attr:`carried` is the line on the service's side, and
    every message that crosses either way is kept in ``kept``, each text in ``line_texts`` and
    the number of binary frames in ``line_frames``."""

    def __init__(self, line: AgentLine, kept: Kept) -> None:
        self.kept = kept
        self.to_line: queue.Queue[Message | None] = queue.Queue()
        self.to_service: queue.Queue[Message] = queue.Queue()
        self.carrier = LineCarrier(line, self._back)
        self.carried = CarriedLine(self._out, self._received)
        self.handing = threading.Thread(target=self._handed, daemon=True)
        self.handing.start()

    def _crossed(self, message: Message) -> None:
        if isinstance(message, bytes):
            self.kept.line_frames += 1
        else:
            self.kept.line_texts.append(message)

    def _out(self, message: Message) -> None:
        self._crossed(message)
        self.to_line.put(message)

    def _back(self, message: Message) -> None:
        self._crossed(message)
        self.to_service.put(message)

    def _received(self, timeout: float) -> Message | None:
        try:
            return self.to_service.get(timeout=timeout)
        except queue.Empty:
            return None

    def _handed(self) -> None:
        while (message := self.to_line.get()) is not None:
            if not self.carrier.handle(message):
                raise AssertionError(f"not a message of the line: {message!r}")

    def close(self) -> None:
        self.to_line.put(None)
        self.handing.join()
        self.carrier.close()


def _client(service: Service) -> tuple[ServiceClient, Kept]:
    kept = Kept(service)
    return ServiceClient(kept.answer, kept.judged, kept.called), kept


def simulated_user_over_json(played: SimulatedUser, folder: Path) -> tuple[Any, Kept]:
    """``played`` behind the service, its call log kept under ``folder``, and what reaches it."""
    client, kept = _client(Service(simulated_user=played, simulated_user_folder=folder))
    return client.simulated_user(), kept


def caller_over_json(caller: SimulatedCaller, folder: Path) -> tuple[Any, Kept]:
    """``caller`` behind the service, its record kept under ``folder``, and what reaches it."""
    client, kept = _client(Service(caller=caller, simulated_user_folder=folder))
    return client.simulated_caller(), kept


def call_record_over_json(record: CallRecord) -> tuple[Any, Kept]:
    """``record`` behind the service, and what reaches it."""
    client, kept = _client(Service(call_record=record))
    return client.call_record(), kept


def judge_over_json(judge: Judging) -> tuple[Any, Kept]:
    """``judge`` behind the service, and what reaches it."""
    client, kept = _client(Service(judge=judge))
    return client.judge(), kept


def estimates_over_json(estimates: Estimating) -> tuple[Any, Kept]:
    """``estimates`` behind the service, and what reaches it."""
    client, kept = _client(Service(estimates=estimates))
    return client.estimates(), kept


def library_over_json(library: Library) -> tuple[Any, Kept]:
    """``library`` behind the service, and what reaches it."""
    client, kept = _client(Service(library=library))
    return client.library(), kept
