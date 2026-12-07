"""A package's own Python run in a child process: the host (`package/host.py`) that keeps the
package's code out of the engine's own process.

Each package loaded this way gets a child of its own: this Python, started as the module
`package/child.py` of this same engine, which imports the package once, on the load, and answers
each operation after it. A launcher starts it (:data:`Launcher`): :func:`start_child` by default,
or the caller's, which can wrap the command and choose the child's environment, told by
:class:`ChildLaunch` what to run and what the child imports and reads. Requests and answers
are one line of JSON each, on the child's standard input and output; what the child writes on
its standard error, the package's own prints among it, is passed through to this process's. One
request is in flight at a time. While it loads the package, the child asks this process for each
call of the library of standards it needs, which this process answers from the library it reaches
(`package/library.py`); while it reads a call, for what is read from the call's recording, which
this process answers from the record of calls it reaches (`package/fetched_readings.py`).

A child that ends, takes longer than :data:`ANSWER_SECONDS` to answer, or answers with anything
but the answer asked for fails loudly with :class:`HostFailed`, naming the operation; the child is
stopped. So is a child whose package is no longer held.

Only a package with a ``registration.json`` can be loaded here for a job that plays it: without
one, its agent, its accounts and its records are reached through functions of its own, which run
in the engine's own process only. A job that reaches none of them loads any package here.
"""
from __future__ import annotations

import contextlib
import json
import os
import select
import subprocess
import sys
import threading
import time
import weakref
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import evenwhen
from evenwhen.authoring.scenario import Brief
from evenwhen.package import registration as registered
from evenwhen.package.connections import ConnectionPolicy
from evenwhen.package.fetched_readings import answered as readings_answered
from evenwhen.package.host import (
    CodeFaulted,
    Reading,
    brief_from_json,
    fault_from_json,
    reading_from_json,
)
from evenwhen.package.library import library
from evenwhen.package.library_client import answered as library_answered
from evenwhen.package.loaded import Package, Refused, StepFailed, package_from_json
from evenwhen.package.running import VoiceExtraMissing

#: How long the child may take to answer one request, its load among them, in seconds.
ANSWER_SECONDS = 600.0

#: The module the child runs.
CHILD_MODULE = "evenwhen.package.child"


@dataclass(frozen=True)
class ChildLaunch:
    """What a launcher starts: ``command``, run with its standard input and output as pipes and
    its standard error passed through; ``engine``, the directory this engine is imported from,
    which the child must have first on its import path; and ``package``, the package's
    directory, which the child reads. Its Python is this process's, whose own library and
    installed packages it imports. On a spoken conversation the child also reads the recording's
    tracks in the run's directory, and the local speech models' files."""

    command: tuple[str, ...]
    engine: Path
    package: Path


#: What starts the child a package's code runs in, given what to start: the child, its standard
#: input and output pipes.
Launcher = Callable[[ChildLaunch], subprocess.Popen[bytes]]


def start_child(launch: ChildLaunch) -> subprocess.Popen[bytes]:
    """The child started with this process's environment, ``launch.engine`` first on its import
    path whatever the environment's path holds."""
    path = os.pathsep.join([str(launch.engine), *filter(None, [os.environ.get("PYTHONPATH")])])
    return subprocess.Popen(list(launch.command), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            env={**os.environ, "PYTHONPATH": path})


class HostFailed(RuntimeError):
    """The child process a package's code runs in ended, didn't answer in time, or answered with
    something other than an answer to what it was asked."""


class ChildProcess:
    """The host that runs a package's code in ``process``, a child process
    (:meth:`loaded` starts one)."""

    def __init__(self, process: subprocess.Popen[bytes], name: str) -> None:
        self._process = process
        self._name = name
        self._lock = threading.Lock()
        self._stop = weakref.finalize(self, _stopped, process)

    @classmethod
    def loaded(cls, directory: Path, *, with_dry_run: bool, copied: Sequence[str],
               origin: str | None, launcher: Launcher,
               connections: ConnectionPolicy, plays: bool = True) -> Package:
        """The package in ``directory`` loaded in a child process of its own, which ``launcher``
        starts (:func:`~evenwhen.package.loader.load`), with that child as its host. The child
        is told which addresses written in the registration ``connections`` allows, since the
        policy itself stays in this process. A package with no registration is refused only
        where the job ``plays`` it."""
        if plays and directory.is_dir() and not (directory / registered.FILE).is_file():
            raise Refused([f"{directory.name} has no {registered.FILE}, so its agent, its "
                           "accounts and its records are reached through functions in agent.py "
                           "and environment.py, which can only run in Evenwhen's own process, "
                           "not in a separate one"])
        engine = Path(evenwhen.__file__).resolve().parents[1]
        child = cls(launcher(ChildLaunch((sys.executable, "-P", "-m", CHILD_MODULE), engine,
                                         directory)), directory.name)
        allowed = [one for one in registered.named_addresses(directory, origin)
                   if connections.allowed(one)]
        answer = child._asked("load", {"directory": str(directory), "with_dry_run": with_dry_run,
                                       "copied": list(copied), "origin": origin,
                                       "allowed": allowed}, ("package",))
        if "refused" in answer:
            child.close()
            refused = answer["refused"]
            raise Refused(refused["reasons"], refused["warnings"])
        return replace(package_from_json(answer["package"]), host=child)

    def read(self, conversation: Mapping[str, Any], rules: Sequence[str]) -> Reading:
        """What the package's code reads of ``conversation``
        (:meth:`~evenwhen.package.host.PackageHost.read`)."""
        answer = self._asked("read", {"conversation": conversation, "rules": list(rules)},
                             ("reading", "voice_extra_missing"))
        if "voice_extra_missing" in answer:
            raise VoiceExtraMissing(answer["voice_extra_missing"])
        return reading_from_json(answer["reading"])

    def set_up(self, scenario: str, account: Any, names: tuple[str, str],
               manners: Sequence[str], speaks: bool) -> tuple[Brief, Any]:
        """The scenario's body run on ``account``
        (:meth:`~evenwhen.package.host.PackageHost.set_up`): the account it left is a new one, of
        the kind ``account`` was."""
        answer = self._asked("set_up", {"scenario": scenario, "account": account,
                                        "names": list(names), "manners": list(manners),
                                        "speaks": speaks}, ("brief", "fault", "step_failed"))
        if "fault" in answer:
            raise CodeFaulted(fault_from_json(answer["fault"]))
        if "step_failed" in answer:
            raise StepFailed(answer["step_failed"])
        left = answer["account"]
        return (brief_from_json(answer["brief"]),
                registered.Account(left) if isinstance(account, registered.Account) else left)

    @property
    def reply(self) -> Callable[..., Any] | None:
        """None: a package loaded here reaches its agent through its registration."""
        return None

    @property
    def environment(self) -> Any:
        """None: a package loaded here reaches its systems through its registration."""
        return None

    def close(self) -> None:
        """Stop the child."""
        self._stop()

    def _asked(self, operation: str, request: Mapping[str, Any],
               kinds: Sequence[str]) -> dict[str, Any]:
        """The child's answer to ``operation``, ``request``: an object holding one of ``kinds``,
        or ``refused`` to a load; any other answer, or none in time, is :class:`HostFailed`."""
        line = json.dumps({"operation": operation, **request}).encode("utf-8") + b"\n"
        with self._lock:
            try:
                assert self._process.stdin is not None
                self._process.stdin.write(line)
                self._process.stdin.flush()
            except (BrokenPipeError, ValueError):
                raise self._ended(operation) from None
            answered = self._line(operation)
            while answered.startswith((b'{"library"', b'{"call_record"')):
                self._parent_answered(operation, answered)
                answered = self._line(operation)
        try:
            answer = json.loads(answered)
        except ValueError:
            self.close()
            raise HostFailed(f"the process running the package {self._name} answered "
                             f"{operation} with something that isn't JSON: "
                             f"{answered[:200]!r}") from None
        if isinstance(answer, dict) and "failed" in answer:
            self.close()
            raise HostFailed(f"the process running the package {self._name} failed on "
                             f"{operation}:\n{answer['failed']}")
        allowed = (*kinds, "refused") if operation == "load" else kinds
        if not isinstance(answer, dict) or not any(kind in answer for kind in allowed):
            self.close()
            raise HostFailed(f"the process running the package {self._name} answered "
                             f"{operation} with {str(answer)[:200]}, which isn't an answer to it")
        return answer

    def _parent_answered(self, operation: str, asked: bytes) -> None:
        """Answer the child's call of the library or of the record of calls, ``asked``, made
        while it does ``operation``."""
        held = json.loads(asked)
        answer = (library_answered(library(), str(held["library"]), str(held["body"]))
                  if "library" in held else readings_answered(str(held["body"])))
        try:
            assert self._process.stdin is not None
            self._process.stdin.write(json.dumps({"answer": answer}).encode("utf-8") + b"\n")
            self._process.stdin.flush()
        except (BrokenPipeError, ValueError):
            raise self._ended(operation) from None

    def _line(self, operation: str) -> bytes:
        """The child's next line, within :data:`ANSWER_SECONDS`."""
        assert self._process.stdout is not None
        descriptor = self._process.stdout.fileno()
        deadline = time.monotonic() + ANSWER_SECONDS
        received = bytearray()
        while b"\n" not in received:
            left = deadline - time.monotonic()
            if left <= 0:
                self.close()
                raise HostFailed(f"the process running the package {self._name} didn't answer "
                                 f"{operation} within {ANSWER_SECONDS:g} seconds, so it was "
                                 "stopped")
            ready, _, _ = select.select([descriptor], [], [], left)
            if ready:
                chunk = os.read(descriptor, 1 << 16)
                if not chunk:
                    raise self._ended(operation)
                received += chunk
        return bytes(received[:received.index(b"\n")])

    def _ended(self, operation: str) -> HostFailed:
        status = self._process.wait()
        self.close()
        return HostFailed(f"the process running the package {self._name} ended during "
                          f"{operation}, with status {status}; what it wrote is above")


def _stopped(process: subprocess.Popen[bytes]) -> None:
    """Stop ``process``: its input closed, which ends it, and killed where it hasn't ended in a
    second. A child that has already ended leaves nothing to write a buffered request to, and
    closing its input then raises ``BrokenPipeError``, which changes nothing here."""
    for stream in (process.stdin, process.stdout):
        if stream is not None:
            with contextlib.suppress(BrokenPipeError):
                stream.close()
    try:
        process.wait(timeout=1)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()
