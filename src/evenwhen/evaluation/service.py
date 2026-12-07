"""What Evenwhen's service answers, each call of the engine's interfaces to it by its name and its
JSON text: the simulated user's (`episodes/simulated_user.py`), the simulated caller's and its
record's (`episodes/call_interface.py`), the judge's (`evaluation/judge_interface.py`), the
estimate's (`evaluation/estimate_interface.py`) and the library's (`package/library.py`). It holds
an implementation of each and nothing of the caller's, and is what carries them to another process,
whatever carries the text (:class:`~evenwhen.evaluation.service_client.ServiceClient` is its
caller's side).

The calls are ``simulated_user.describe``, ``.begin``, ``.end``, ``.next_message`` and
``.end_conversation``; ``judge.describe``, ``.cost`` and ``.stop``, and a pass, which answers
with a sequence of JSON texts (:meth:`Service.judged`); ``estimate.run``, ``.judging``,
``.price`` and ``.passed``; ``library.listing``, ``.copied`` and ``.dry_run``;
``caller.describe``, ``.begin``, ``.end``, ``.turn_read``, ``.hang_up`` and ``.keep``, and a call,
which answers with a sequence of JSON texts (:meth:`Service.called`); and
``call_record.recording``, ``.measured``, ``.timing``, ``.readings`` and ``.read_again``. The JSON
of each is in `episodes/simulated_user_json.py`, `episodes/call_json.py`,
`package/call_readings.py`, `evaluation/judging_json.py`, `evaluation/estimate_json.py` and
`package/library_json.py`.
"""
from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

from evenwhen.core.provider_errors import ProviderRefusedError
from evenwhen.episodes.agent_line import AgentLine
from evenwhen.episodes.call_interface import SimulatedCaller
from evenwhen.episodes.call_json import asked_from_json as call_asked_from_json
from evenwhen.episodes.call_json import given_as_json as call_given_as_json
from evenwhen.episodes.call_json import recording_as_json, timing_as_json
from evenwhen.episodes.simulated_user import NoMessage, SimulatedUser
from evenwhen.episodes.simulated_user_json import as_json as simulated_user_json
from evenwhen.episodes.simulated_user_json import asked_from_json
from evenwhen.evaluation.estimate_interface import Estimating, JudgingToEstimate, RunToEstimate
from evenwhen.evaluation.estimate_json import as_json as estimate_json
from evenwhen.evaluation.estimate_json import passed_from_json
from evenwhen.evaluation.estimate_json import request_from_json as estimate_request_from_json
from evenwhen.evaluation.judge_interface import Judging
from evenwhen.evaluation.judging_json import (
    description_as_json,
    given_as_json,
    raised_as_json,
    request_from_json,
    stop_from_json,
)
from evenwhen.package.call_readings import readings_as_json
from evenwhen.package.call_record import CallRecord
from evenwhen.package.library import Library
from evenwhen.package.library_client import answered as library_answered


class Service:
    """The service of ``simulated_user``, its call log kept under ``simulated_user_folder``,
    of ``caller``, its record kept under the same folder, and of the record of calls
    ``call_record``, of ``judge``, of ``estimates`` and of ``library``, each None where it
    serves none."""

    def __init__(self, *, simulated_user: SimulatedUser | None = None,
                 simulated_user_folder: Path | None = None,
                 caller: SimulatedCaller | None = None, call_record: CallRecord | None = None,
                 judge: Judging | None = None, estimates: Estimating | None = None,
                 library: Library | None = None) -> None:
        self._simulated_user, self._folder = simulated_user, simulated_user_folder
        self._caller, self._call_record = caller, call_record
        self._judge, self._estimates, self._library = judge, estimates, library

    def answer(self, call: str, body: str) -> str:
        """The JSON text that answers the call named ``call`` of JSON text ``body``."""
        seat, _, name = call.partition(".")
        if seat == "simulated_user" and self._simulated_user is not None:
            return self._simulated_user_answer(self._simulated_user, name, body)
        if seat == "judge" and self._judge is not None:
            return self._judge_answer(self._judge, name, body)
        if seat == "estimate" and self._estimates is not None:
            return self._estimate_answer(self._estimates, name, body)
        if seat == "library" and self._library is not None:
            return library_answered(self._library, call, body)
        if seat == "caller" and self._caller is not None:
            return self._caller_answer(self._caller, name, body)
        if seat == "call_record" and self._call_record is not None:
            return _call_record_answer(self._call_record, name, body)
        raise ValueError(f"no such call: {call}")

    def called(self, body: str, line: AgentLine | None = None) -> Iterator[str]:
        """The JSON text of each thing the call the JSON text ``body`` asks for gives back, in
        order, the last how it ended, conducted over ``line`` where one is given, such as the
        developer's line carried to this side
        (:class:`~evenwhen.episodes.carried_line.CarriedLine`). The caller waits on each turn
        that ended until it is answered (``caller.turn_read``)."""
        if self._caller is None:
            raise ValueError("no caller is served")
        for given in self._caller.call(call_asked_from_json(body), line):
            yield call_given_as_json(given)

    def _caller_answer(self, caller: SimulatedCaller, name: str, body: str) -> str:
        held = json.loads(body)
        if name == "describe":
            return json.dumps(caller.describe())
        if name == "begin":
            caller.begin(str(self._folder), resume=held["resume"])
        elif name == "end":
            caller.end()
        elif name == "turn_read":
            caller.turn_read(held["conversation"], held["failed"])
        elif name == "hang_up":
            caller.hang_up(held["conversation"])
        elif name == "keep":
            caller.keep(held["conversations"])
        else:
            raise ValueError(f"no such call: caller.{name}")
        return "{}"

    def judged(self, body: str) -> Iterator[str]:
        """The JSON text of each thing the judging pass the JSON text ``body`` asks for gives
        back, in order, the last what stopped it where it stopped."""
        if self._judge is None:
            raise ValueError("no judge is served")
        try:
            for given in self._judge.judged(request_from_json(body)):
                yield given_as_json(given)
        except GeneratorExit:
            raise
        except BaseException as stopped:
            yield raised_as_json(stopped)

    def _simulated_user_answer(self, played: SimulatedUser, name: str, body: str) -> str:
        held = json.loads(body)
        if name == "describe":
            return json.dumps(played.describe())
        if name == "begin":
            played.begin(str(self._folder), resume=held["resume"])
        elif name == "end":
            played.end()
        elif name == "end_conversation":
            played.end_conversation(held["conversation"])
        elif name == "next_message":
            try:
                return simulated_user_json(played.next_message(asked_from_json(body)))
            except (NoMessage, ProviderRefusedError) as answered:
                return simulated_user_json(answered)
        else:
            raise ValueError(f"no such call: simulated_user.{name}")
        return "{}"

    def _judge_answer(self, judge: Judging, name: str, body: str) -> str:
        if name == "describe":
            return description_as_json(judge.models, judge.from_answers_file, judge.version)
        if name == "cost":
            held = json.loads(body)
            return json.dumps(judge.cost(held["run"], whole_run=held["whole_run"]))
        if name == "stop":
            judge.stop(*stop_from_json(body))
            return "{}"
        raise ValueError(f"no such call: judge.{name}")

    def _estimate_answer(self, estimates: Estimating, name: str, body: str) -> str:
        if name == "run":
            return estimate_json(estimates.run(estimate_request_from_json(RunToEstimate, body)))
        if name == "judging":
            return estimate_json(estimates.judging(
                estimate_request_from_json(JudgingToEstimate, body)))
        if name == "price":
            return estimate_json(estimates.price(
                estimate_request_from_json(JudgingToEstimate, body)))
        if name == "passed":
            estimates.passed(*passed_from_json(body))
            return "{}"
        raise ValueError(f"no such call: estimate.{name}")


def _call_record_answer(record: CallRecord, name: str, body: str) -> str:
    held = json.loads(body)
    if name == "recording":
        return recording_as_json(record.recording(held["run"], held["recordings"]))
    if name == "measured":
        return json.dumps(record.measured(held["run"], held["speech"]))
    if name == "timing":
        return timing_as_json(record.timing(held["run"], held["speech"], held["turn_silence"]))
    if name == "readings":
        return readings_as_json(record.readings(held["run"], held["speech"], held["turn_silence"],
                                                held["cut_off"]))
    if name == "read_again":
        return json.dumps(record.read_again(held["run"], held["row"], held["turn_silence"]),
                          ensure_ascii=False, allow_nan=False)
    raise ValueError(f"no such call: call_record.{name}")
