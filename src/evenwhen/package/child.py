"""The child process a package's code runs in (`package/child_process.py`): run as
``python -m evenwhen.package.child``, it reads one request a line on its standard input and
writes one answer a line on its standard output, each JSON.

The first request loads the package, which imports it once and checks it as the engine's own
process does, an address written in its registration allowed where the request lists it. Where
the load needs the library of standards (`package/library.py`), the child asks its parent: it
writes the call as a line ``{"library", "body"}`` and reads the answer as the next line on its
input, ``{"answer"}``. Each later request reads a conversation
or sets a scenario up, served as in the engine's own process (`package/in_process.py`). Where a
rule's code reads a call's recording, the child asks its parent for what is read from it the
same way, writing ``{"call_record", "body"}`` (`package/fetched_readings.py`). What the
package's code prints goes to the standard error, never among the answers. An error the child
doesn't expect is answered as ``failed``, with its traceback, and the child goes on.
"""
from __future__ import annotations

import json
import os
import sys
import traceback
from collections.abc import Callable, Mapping
from typing import Any, TextIO

from evenwhen.core.json_contracts import strict_json_dumps
from evenwhen.package import registration as registered
from evenwhen.package.connections import ConnectionPolicy
from evenwhen.package.fetched_readings import ReadingsOf, asking
from evenwhen.package.host import CodeFaulted, brief_as_json, fault_as_json, reading_as_json
from evenwhen.package.in_process import InProcess
from evenwhen.package.library import used
from evenwhen.package.library_client import LibraryClient
from evenwhen.package.loaded import Refused, StepFailed, carried
from evenwhen.package.loader import authored
from evenwhen.package.running import VoiceExtraMissing


class _Serving:
    """The child's package, once loaded, and its answer to each request; ``parent`` reaches the
    library through the process that started the child, and ``readings_of`` what is read from a
    call's recording."""

    def __init__(self, parent: LibraryClient, readings_of: ReadingsOf) -> None:
        self.host: InProcess | None = None
        self.parent = parent
        self.readings_of = readings_of

    def answer(self, request: Mapping[str, Any]) -> dict[str, Any]:
        operation = request["operation"]
        if operation == "load":
            return self.load(request)
        if self.host is None:
            raise RuntimeError(f"{operation} was asked before the package was loaded")
        if operation == "read":
            try:
                found = self.host.read(request["conversation"], request["rules"])
            except VoiceExtraMissing as missing:
                return {"voice_extra_missing": str(missing)}
            return {"reading": reading_as_json(found)}
        if operation == "set_up":
            return self.set_up(request)
        raise ValueError(f"no operation is called {operation!r}")

    def load(self, request: Mapping[str, Any]) -> dict[str, Any]:
        try:
            with used(self.parent):
                package, code = authored(request["directory"],
                                         with_dry_run=request["with_dry_run"],
                                         copied=request["copied"], origin=request["origin"],
                                         connections=ConnectionPolicy(
                                             allowed=frozenset(request["allowed"]).__contains__))
        except Refused as refused:
            return {"refused": {"reasons": list(refused.reasons),
                                "warnings": list(refused.warnings)}}
        self.host = InProcess(code, package.records, package.turn_silence, self.readings_of)
        return {"package": package.as_json()}

    def set_up(self, request: Mapping[str, Any]) -> dict[str, Any]:
        """The scenario's body run on the account, which a package loaded here has from its
        registration's set-up hook; an account it leaves that JSON can't carry fails the step, as
        :func:`~evenwhen.package.loaded.carried` says."""
        assert self.host is not None
        account = request["account"]
        if isinstance(account, dict):
            account = registered.Account(account)
        try:
            brief, left = self.host.set_up(request["scenario"], account, tuple(request["names"]),
                                           request["manners"], request["speaks"])
        except CodeFaulted as faulted:
            return {"fault": fault_as_json(faulted.fault)}
        try:
            strict_json_dumps(left)
        except ValueError:
            try:
                carried(left, "the scenario's body left")
            except StepFailed as failed:
                return {"step_failed": str(failed)}
            raise
        return {"brief": brief_as_json(brief), "account": left}


def _asking_the_parent(answers: TextIO, kind: str) -> Callable[[str, str], str]:
    """A call of the parent's, ``kind`` being ``library`` or ``call_record``, written to it on
    ``answers`` and answered on the standard input."""
    def send(call: str, body: str) -> str:
        answers.write(json.dumps({kind: call, "body": body}) + "\n")
        answers.flush()
        return str(json.loads(sys.stdin.readline())["answer"])

    return send


def main() -> None:
    """Answer each request on the standard input with one line on the standard output."""
    answers = os.fdopen(os.dup(1), "w", encoding="utf-8")
    os.dup2(2, 1)
    serving = _Serving(LibraryClient(_asking_the_parent(answers, "library")),
                       asking(_asking_the_parent(answers, "call_record")))
    for line in sys.stdin:
        try:
            answer = serving.answer(json.loads(line))
        except Exception:
            answer = {"failed": traceback.format_exc()}
        answers.write(json.dumps(answer) + "\n")
        answers.flush()


if __name__ == "__main__":
    main()
