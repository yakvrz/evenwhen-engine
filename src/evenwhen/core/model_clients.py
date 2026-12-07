"""The model clients the engine calls, and the one value that makes them.

A job is given a :class:`ModelClients` and asks it for every client it uses: a text client for
each stage that calls a text model, the live session that plays the simulated caller of a spoken
run, and the transcriber that hears it. The protocols below are what the engine calls on each,
so an implementation may reach the models any way it likes, as long as it answers these calls.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from evenwhen.core.call_log import CallLog
from evenwhen.core.completion import ProviderCompletion

#: The stage a client of the second pass is asked for. Its calls are logged as the judge's,
#: since it is asked the judge's prompts.
SECOND_PASS_STAGE = "second_pass"

#: The voice the counterpart speaks in where none is named: the Live API's
#: own.
DEFAULT_VOICE = "marin"


@dataclass(frozen=True)
class TextModel:
    """A text model as a job names it: the model, the route its calls go to and the dialect
    that route speaks (:mod:`~evenwhen.core.route_dialects`), the environment variable that
    holds its key on that route, and how it is called."""

    model: str
    base_url: str
    route_dialect: str
    key_env: str
    temperature: float
    max_tokens: int
    timeout_seconds: float
    reasoning_effort: str


@dataclass(frozen=True)
class SpeechModel:
    """A speech model as a job names it: the model, its route, the environment variable that
    holds its key there, and, for the live simulated caller, the voice it speaks in."""

    model: str
    base_url: str
    key_env: str
    voice: str | None = None


class TextClient(Protocol):
    """A text model the engine calls."""

    model: str
    reasoning_effort: str

    @property
    def route(self) -> str:
        """Where its calls are sent, as a run records it."""

    def to_run_parameters(self) -> dict[str, object]:
        """How it is configured, as a run records it."""

    def complete_with_metadata(self, prompt: str, *, system: str,
                               schema: Mapping[str, Any] | None = None,
                               session: str | None = None, cached_prefix: int = 0,
                               earlier_breakpoints: Sequence[int] = (),
                               audio: bytes | None = None) -> ProviderCompletion:
        """One call: ``system`` and ``prompt``, a reply in ``schema`` where one is given, sent
        under the routing ``session``, with ``audio`` where the model hears a recording."""


class LiveSession(Protocol):
    """A live session of the simulated caller, open for one conversation."""

    def connected(self) -> None:
        """The call has connected: where the caller opens it, it speaks first."""

    def instruct(self, text: str) -> None:
        """Add ``text`` to its instructions, taken up at once."""

    def send(self, pcm: bytes) -> None:
        """Send it the agent's audio as it plays."""

    def take(self, timeout: float) -> Any:
        """What it gives next, within ``timeout`` seconds: audio it spoke or a fragment of its
        transcript, as :class:`~evenwhen.episodes.seats.Taken`; None where it gives nothing
        used."""

    def close(self, wait: float, failed: str | None = None) -> tuple[list[Any], str | None]:
        """Close it, reading what it gives for up to ``wait`` seconds unless it has ``failed``,
        and record its call: the fragments it gave as it closed, and why it failed."""


class LiveCaller(Protocol):
    """The simulated caller of a spoken run: a live speech model, one session a conversation."""

    model: str

    @property
    def stage(self) -> str:
        """The stage its calls are logged under."""

    def describe(self) -> dict[str, Any]:
        """What a run records of it."""

    def open(self, instructions: str, *, opening: str | None, log: CallLog, unit: str,
             wait: float) -> LiveSession:
        """A session started with ``instructions`` and, where the caller opens the call,
        ``opening``, open within ``wait`` seconds; its calls logged in ``log`` under
        ``unit``."""


class Transcription(Protocol):
    """The transcriber of a spoken run: a recorded track to its words."""

    model: str

    def describe(self) -> dict[str, Any]:
        """What a run records of it."""

    def transcribe(self, pcm: bytes, *, log: CallLog, unit: str) -> list[dict[str, Any]]:
        """The words heard in ``pcm``, each ``{"text", "started", "ended", "confidence"}``,
        logged in ``log`` under ``unit``."""


class ModelClients(Protocol):
    """Makes every model client a job uses."""

    def text(self, stage: str, model: TextModel) -> TextClient:
        """The client of ``model`` for ``stage``: the judge, the second pass
        (:data:`SECOND_PASS_STAGE`), the brief check, the simulated user of a written run or the
        audio judge."""

    def live_caller(self, model: SpeechModel) -> LiveCaller:
        """The live simulated caller of a spoken run."""

    def transcriber(self, model: SpeechModel) -> Transcription:
        """The transcriber of a spoken run."""

    def missing_key(self, client: object) -> str | None:
        """The name of the key a call of ``client``, one this made, would fail for want of;
        None where it would not."""
