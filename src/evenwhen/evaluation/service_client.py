"""The engine's side of Evenwhen's service (`evaluation/service.py`): the simulated user, the
simulated caller and its record of calls, the judge, the estimate and the library of standards,
each reached through JSON text alone, whatever carries it. Each turns a call of
its interface into a call of the service, a name and its JSON text, and its answer back, and
holds nothing else. What carries the text raises
:class:`~evenwhen.episodes.stops.ServiceFailed` where the service could not be reached or broke
off a call, and a judging pass whose texts end before the pass finished or what stopped it broke
off too."""
from __future__ import annotations

import dataclasses
import json
from collections.abc import Callable, Iterator, Mapping, Sequence
from typing import Any

from evenwhen.episodes.agent_line import AgentLine
from evenwhen.episodes.call_interface import CallAsked, TurnEnded, address_only
from evenwhen.episodes.call_json import Given, recording_from_json, timing_from_json
from evenwhen.episodes.call_json import asked_as_json as call_asked_as_json
from evenwhen.episodes.call_json import given_from_json as call_given_from_json
from evenwhen.episodes.simulated_user import Asked, Message
from evenwhen.episodes.simulated_user_json import as_json as simulated_user_json
from evenwhen.episodes.simulated_user_json import message_from_json
from evenwhen.episodes.stops import ServiceFailed
from evenwhen.evaluation.estimate_interface import JudgingToEstimate, RunToEstimate
from evenwhen.evaluation.estimate_json import as_json as estimate_json
from evenwhen.evaluation.estimate_json import figures_from_json, passed_as_json
from evenwhen.evaluation.judge_interface import (
    ConversationJudged,
    JudgingFinished,
    JudgingModel,
    JudgingRequest,
)
from evenwhen.evaluation.judging_json import (
    description_from_json,
    given_from_json,
    request_as_json,
    stop_as_json,
)
from evenwhen.package.call_readings import CallReadings, readings_from_json
from evenwhen.package.call_record import Timing
from evenwhen.package.library_client import LibraryClient

#: What carries a call to the service: its name and its JSON text, to the JSON text of its answer.
Send = Callable[[str, str], str]

#: What carries a simulated call: the JSON text it is asked with and the agent's line where the
#: caller of the engine supplies one, to the JSON text of each thing the call gives back. A line
#: is carried beside the texts (:mod:`~evenwhen.episodes.carried_line`).
CarryCall = Callable[[str, AgentLine | None], Iterator[str]]


class ServiceClient:
    """The service, reached through ``send``, through ``stream`` for a judging pass, which
    takes the request's JSON text to the JSON text of each thing the pass gives back, and
    through ``call`` for a call, which does the same for what the call gives back."""

    def __init__(self, send: Send, stream: Callable[[str], Iterator[str]],
                 call: Callable[[str], Iterator[str]] | None = None) -> None:
        self._send, self._stream, self._call = send, stream, call

    def simulated_user(self) -> _SimulatedUser:
        """The simulated user it serves."""
        return _SimulatedUser(self._send)

    def judge(self) -> _Judge:
        """The judge it serves."""
        return _Judge(self._send, self._stream)

    def estimates(self) -> _Estimates:
        """The estimate it serves."""
        return _Estimates(self._send)

    def library(self) -> LibraryClient:
        """The library of standards it serves."""
        return LibraryClient(self._send)

    def simulated_caller(self) -> _Caller:
        """The simulated caller it serves."""
        if self._call is None:
            raise ValueError("this service is reached with no way to carry a call")
        return _Caller(self._send, self._call)

    def call_record(self) -> _CallRecord:
        """The record of calls it serves."""
        return _CallRecord(self._send)


class _Caller:
    def __init__(self, send: Send, call: CarryCall) -> None:
        self._send, self._call = send, call

    def describe(self) -> dict[str, Any]:
        return json.loads(self._send("caller.describe", "{}"))

    def begin(self, run: str, *, resume: bool) -> None:
        self._send("caller.begin", json.dumps({"resume": resume}))

    def end(self) -> None:
        self._send("caller.end", "{}")

    def call(self, asked: CallAsked, line: AgentLine | None = None) -> Iterator[Given]:
        """The call ``asked``; over ``line`` where one is supplied, which this side opens, so
        what the line is opened with stays here."""
        if line is not None:
            asked = dataclasses.replace(asked, reached=address_only(asked.reached))
        for text in self._call(call_asked_as_json(asked), line):
            given = call_given_from_json(text)
            yield given
            if not isinstance(given, TurnEnded):
                return
        raise ServiceFailed("Evenwhen's simulated caller broke off the call before it ended")

    def turn_read(self, conversation: str, failed: str | None) -> None:
        self._send("caller.turn_read", json.dumps({"conversation": conversation,
                                                   "failed": failed}))

    def hang_up(self, conversation: str) -> None:
        self._send("caller.hang_up", json.dumps({"conversation": conversation}))

    def keep(self, conversations: Sequence[str]) -> None:
        self._send("caller.keep", json.dumps({"conversations": list(conversations)}))


class _CallRecord:
    def __init__(self, send: Send) -> None:
        self._send = send

    def recording(self, run: str, recordings: Mapping[str, Any]) -> bytes:
        return recording_from_json(self._send("call_record.recording", json.dumps(
            {"run": run, "recordings": recordings})))

    def measured(self, run: str, speech: Mapping[str, Any]) -> dict[str, Any]:
        return json.loads(self._send("call_record.measured", json.dumps(
            {"run": run, "speech": speech}, ensure_ascii=False)))

    def timing(self, run: str, speech: Mapping[str, Any], turn_silence: float) -> Timing:
        return timing_from_json(self._send("call_record.timing", json.dumps(
            {"run": run, "speech": speech, "turn_silence": turn_silence}, ensure_ascii=False)))

    def readings(self, run: str, speech: Mapping[str, Any], turn_silence: float | None,
                 cut_off: Mapping[str, Any] | None) -> CallReadings:
        return readings_from_json(self._send("call_record.readings", json.dumps(
            {"run": run, "speech": speech, "turn_silence": turn_silence, "cut_off": cut_off},
            ensure_ascii=False)))

    def read_again(self, run: str, row: Mapping[str, Any], turn_silence: float
                   ) -> dict[str, Any]:
        return json.loads(self._send("call_record.read_again", json.dumps(
            {"run": run, "row": row, "turn_silence": turn_silence}, ensure_ascii=False)))


class _SimulatedUser:
    def __init__(self, send: Send) -> None:
        self._send = send

    def describe(self) -> dict[str, Any]:
        return json.loads(self._send("simulated_user.describe", "{}"))

    def begin(self, run: str, *, resume: bool) -> None:
        self._send("simulated_user.begin", json.dumps({"resume": resume}))

    def end(self) -> None:
        self._send("simulated_user.end", "{}")

    def next_message(self, asked: Asked) -> Message:
        return message_from_json(self._send("simulated_user.next_message",
                                            simulated_user_json(asked)))

    def end_conversation(self, conversation: str) -> None:
        self._send("simulated_user.end_conversation", json.dumps({"conversation": conversation}))


class _Judge:
    def __init__(self, send: Send, stream: Callable[[str], Iterator[str]]) -> None:
        self._send, self._stream = send, stream
        self._models, self._from_answers_file, self._version = description_from_json(
            send("judge.describe", "{}"))

    @property
    def models(self) -> tuple[JudgingModel, ...]:
        return self._models

    @property
    def from_answers_file(self) -> bool:
        return self._from_answers_file

    @property
    def version(self) -> str:
        return self._version

    def cost(self, run: str, *, whole_run: bool) -> Mapping[str, Any]:
        return json.loads(self._send("judge.cost", json.dumps({"run": run,
                                                               "whole_run": whole_run})))

    def stop(self, run: str, asked_in: str, cancelled: str | None = None) -> None:
        self._send("judge.stop", stop_as_json(run, asked_in, cancelled))

    def judged(self, request: JudgingRequest
               ) -> Iterator[ConversationJudged | JudgingFinished]:
        for text in self._stream(request_as_json(request)):
            given = given_from_json(text)
            yield given
            if isinstance(given, JudgingFinished):
                return
        raise ServiceFailed("Evenwhen's judge broke off the pass before it finished")


class _Estimates:
    def __init__(self, send: Send) -> None:
        self._send = send

    def run(self, request: RunToEstimate) -> dict[str, Any]:
        return figures_from_json(self._send("estimate.run", estimate_json(request)))

    def judging(self, request: JudgingToEstimate) -> dict[str, Any]:
        return figures_from_json(self._send("estimate.judging", estimate_json(request)))

    def price(self, request: JudgingToEstimate) -> dict[str, Any]:
        return figures_from_json(self._send("estimate.price", estimate_json(request)))

    def passed(self, run: str, asked_in: str, estimate: Mapping[str, Any]) -> None:
        self._send("estimate.passed", passed_as_json(run, asked_in, estimate))
