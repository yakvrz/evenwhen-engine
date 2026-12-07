"""A requirement's function run on one recorded episode, with no model.

:func:`run_of` runs it and gives what it met as a :class:`Run`, or the :class:`Fault` it raised.
:class:`RequirementRun` is the reading one run of a requirement's function
is under: it serves the records, records each ``check`` the run reaches as
yes or no, with the fields the code read on the way, and records each place
the run reaches ``judge()``. No model answers anything in a run: a check is
code's, always. An error in the package's code is a :class:`Fault`, placed
at the last line of the package's code it passed through, never an outcome.
:func:`metric_value` runs a quality metric's function under the same reading, which refuses
``check`` and ``judge``, so no outcome can rest on a metric. What the run met
decides the requirement's outcome (`package/outcomes.py`).
"""
from __future__ import annotations

import math
import sysconfig
import types
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from evenwhen.authoring.conversation import named, span
from evenwhen.authoring.reading import Stopped, Unsettled, Where, reading
from evenwhen.authoring.values import as_json
from evenwhen.authoring.words import AGENT, PERSON, Metric, Requirement
from evenwhen.core.refusal import Refusal
from evenwhen.package.page_labels import AT_THE_END, AT_THE_START
from evenwhen.package.recorded import Recorded

#: Where the engine's own code lies, so a fault is placed in the package's;
#: and where the standards' rules lie, whose code is a requirement's too.
_ENGINE = Path(__file__).resolve().parents[1]
_STANDARDS = _ENGINE / "standards"

#: Where Python's standard library and installed libraries lie: a fault raised in their code is
#: placed at the package's line that called them.
_LIBRARIES = frozenset(Path(sysconfig.get_paths()[name]).resolve()
                       for name in ("stdlib", "platstdlib", "purelib", "platlib"))

#: What a fault's error says where it passed through no line of the package's code.
OUTSIDE_THE_PACKAGE = "raised outside the package's code"


class VoiceExtraMissing(Refusal):
    """A reading of a call's recording needs the ``voice`` extra, and it isn't installed: no
    error of the package's."""


@dataclass(frozen=True)
class Read:
    """One field the code read on the way to a check: of what, where in it,
    and what it held; or that it was missing there; or, for a large list or
    record read whole, how many ``items`` or ``fields`` it held."""

    subject: str
    path: tuple[Any, ...]
    value: Any = None
    missing: bool = False
    items: int | None = None
    fields: int | None = None


#: How many characters of a value read a rendered report keeps.
SHORT_TEXT = 80


@dataclass(frozen=True)
class Check:
    """One check as it was recorded: yes or no, where it stands, and the
    fields the code read on the way since the check before it. Code decided
    it: no model answers anything in a run."""

    holds: bool
    reads: tuple[Read, ...]
    where: Where


@dataclass(frozen=True)
class Moment:
    """One moment a run handed on to the judge (``judge(*events, found=...)``):
    the events it is in, each by the name a check's record gives it, in the order
    the code gave them; what the code ``found`` there, in its words, naming the agent
    ``{agent}`` and the person ``{person}``; the fields the code read on the way since
    the check before it; and where it reached ``judge()``."""

    events: tuple[str, ...]
    found: str
    reads: tuple[Read, ...]
    where: Where

    def said(self, names: tuple[str, str]) -> str:
        """What the code found, the agent and the person named by ``names``, the
        package's ``AGENT_NAME`` and ``SIMULATED_USER_NAME``, as a page states it."""
        return stated_with(self.found, names)


def stated_with(found: str, names: tuple[str, str]) -> str:
    """What a rule's code ``found`` at a moment, naming the agent ``{agent}`` and the person
    ``{person}``, with the agent and the person named by ``names``."""
    return found.format_map(dict(zip((AGENT, PERSON), names, strict=True)))


@dataclass(frozen=True)
class Run:
    """The requirement's code, run on the episode with no model: the checks
    it recorded, each place it reached ``judge()``, in order, why a read
    stopped it, where one did, and each moment it handed on, in order."""

    checks: tuple[Check, ...]
    judged: tuple[Where, ...]
    stopped: str = ""
    moments: tuple[Moment, ...] = ()


@dataclass(frozen=True)
class Fault:
    """An error in the package's code, where a requirement's run met it."""

    requirement: str
    error: str
    where: str


def fault_of(requirement: str, error: BaseException) -> Fault:
    """The fault an error is, placed at the last line of the package's code,
    or of a standard's rule, it passed through, never in the engine, Python's
    standard library or an installed library; a syntax error in a file, at
    its own file and line, since no code of that file ran. An error that
    passed through no such line is placed nowhere, and its error says it was
    :data:`OUTSIDE_THE_PACKAGE`."""
    if (isinstance(error, SyntaxError) and error.filename and error.lineno
            and not error.filename.startswith("<")):
        return Fault(requirement, f"{type(error).__name__}: {error.msg}",
                     f"{Path(error.filename).name}:{error.lineno}")
    last = package_line(error)
    place = f"{Path(last.tb_frame.f_code.co_filename).resolve().name}:{last.tb_lineno}" \
        if last is not None else ""
    said = f"{type(error).__name__}: {error}"
    return Fault(requirement, said if place else f"{said} ({OUTSIDE_THE_PACKAGE})", place)


def package_line(error: BaseException) -> types.TracebackType | None:
    """The traceback entry of the last line of the package's code, or of a standard's rule, the
    error passed through; None where it passed through none."""
    trace, last = error.__traceback__, None
    while trace is not None:
        named = trace.tb_frame.f_code.co_filename
        if not named.startswith("<frozen") and _in_the_package(Path(named).resolve()):
            last = trace
        trace = trace.tb_next
    return last


def _in_the_package(file: Path) -> bool:
    """Whether ``file`` is the package's code or a standard's rule: in neither the engine, nor
    Python's standard library, nor an installed library."""
    if _STANDARDS in file.parents:
        return True
    return _ENGINE not in file.parents and not _LIBRARIES.intersection(file.parents)


def run_of(requirement: Requirement, recorded: Recorded) -> Run | Fault:
    """``requirement``'s code run on the episode ``recorded`` holds, with no model: what it met,
    each value it read as JSON carries it (:func:`~evenwhen.authoring.values.as_json`). An error in
    the package's code is a fault; a missing ``voice`` extra is no error of the package's, and is
    raised."""
    held = RequirementRun(recorded)
    try:
        stopped = held.through(requirement)
    except VoiceExtraMissing:
        raise
    except Exception as error:
        return fault_of(requirement.name, error)
    return Run(tuple(_carried(one) for one in held.checks), tuple(held.judged), stopped,
               tuple(_carried(one) for one in held.moments))


def succeeded_on(recorded: Recorded) -> tuple[bool | Fault, ...]:
    """For each call of the episode ``recorded`` holds, in order, whether it succeeded, or the
    fault its tool's ``succeeded_when`` raised."""
    found: list[bool | Fault] = []
    for call in recorded.conversation().calls:
        try:
            found.append(call.succeeded)
        except Exception as error:
            found.append(fault_of("", error))
    return tuple(found)


def _carried(found: Check | Moment) -> Any:
    """A check or a moment with each value it read as JSON carries it."""
    reads = tuple(Read(one.subject, tuple(as_json(list(one.path))), as_json(one.value),
                       one.missing, one.items, one.fields) for one in found.reads)
    if isinstance(found, Check):
        return Check(found.holds, reads, Where(*found.where))
    return Moment(found.events, found.found, reads, Where(*found.where))


class RequirementRun:
    """One run of a requirement's function on a recorded episode, with no
    model: the reading its words are under. It keeps each check the run
    reaches, and each place it reaches ``judge()``, in order, with each moment
    it hands on there, once."""

    def __init__(self, recorded: Recorded) -> None:
        self.recorded = recorded
        self.conversation = recorded.conversation()
        self.schema = recorded.schema
        self.checks: list[Check] = []
        self.judged: list[Where] = []
        self.moments: list[Moment] = []
        #: Whether the run reached ``judge()`` with nothing.
        self._judged_whole = False
        #: Whether the run stopped at ``cant_tell(...)``.
        self.unsettled = False
        self._reads: list[Read] = []
        #: The lists and records read whole since the last check, each kept
        #: once, by what it was read from and its path.
        self._read_whole: set[tuple[str, tuple[Any, ...]]] = set()

    def through(self, requirement: Requirement) -> str:
        """Run the function to its end, or to what stops it: why it stopped,
        or ``""`` where it ran to its end. An error in the package's code is
        raised."""
        with reading(self):
            try:
                requirement.function()
            except Stopped as stop:
                self.unsettled = isinstance(stop, Unsettled)
                return stop.reason
        return ""

    def records(self, point: tuple[str, Any]) -> Any:
        word, value = point
        recorded = self.recorded
        if word == "at":
            at = 0 if value == "start" else len(recorded.taken_at) - 1
            return recorded.state(at, AT_THE_START if value == "start" else AT_THE_END)
        first, last = span(value, f"records({word}=...)")
        where = f"{word} {named(value)}"
        point = first if word == "before" else last + 1
        at = recorded.showing(point)
        if at is None:
            side = ("after the last snapshot before that point" if word == "before"
                    else "before the first snapshot after that point")
            raise Stopped(f"no snapshot shows the records {where}: "
                          f"{recorded.hiding(point, before=word == 'before')} could have changed "
                          f"them, and it ran {side}")
        return recorded.state(at, f"the records {where}")

    def check(self, truth: bool, where: Where) -> None:
        self.checks.append(Check(truth, tuple(self._reads), where))
        self._reads.clear()
        self._read_whole.clear()

    def judge(self, where: Where, events: tuple[str, ...] = (), found: str = "") -> None:
        if (self.moments if not events else self._judged_whole):
            raise TypeError("this rule's run reached judge() both with a moment and with "
                            "nothing. One run either hands on the moments its code found, each "
                            "as judge(*events, found=...), or asks the judge about the whole "
                            "conversation with judge()")
        self.judged.append(where)
        if not events:
            self._judged_whole = True
            return
        if all((one.events, one.found) != (events, found) for one in self.moments):
            self.moments.append(Moment(events, found, tuple(self._reads), where))
        self._reads.clear()
        self._read_whole.clear()

    def agent_voice(self) -> tuple[Any, ...]:
        return self.recorded.agent_voice()

    def agent_language(self) -> tuple[Any, ...]:
        return self.recorded.agent_language()

    def agent_numbers(self) -> tuple[Any, ...]:
        return self.recorded.agent_numbers()

    def agent_filled(self) -> tuple[tuple[float, float], ...]:
        return self.recorded.agent_filled()

    def person_sound(self) -> tuple[tuple[float, float], ...]:
        return self.recorded.person_sound()

    def ended_by(self) -> str | None:
        ending = self.recorded.ending
        return ending["sender"] if ending else None

    def read(self, subject: str, path: tuple[Any, ...], value: Any, *, whole: bool,
             missing: bool, items: int | None, fields: int | None) -> None:
        if whole:
            if (subject, path) in self._read_whole:
                return
            self._read_whole.add((subject, path))
        self._reads.append(Read(subject, path, value, missing, items, fields))


class _MetricRun(RequirementRun):
    """The reading a metric's function is under: it reads as a requirement's does, and an attempt
    to decide anything is an error in its code."""

    def check(self, truth: bool, where: Where) -> None:
        raise TypeError("a metric returns a number, and check() belongs to a rule")

    def judge(self, where: Where, events: tuple[str, ...] = (), found: str = "") -> None:
        raise TypeError("a metric returns a number, and judge() belongs to a rule")


def metric_value(metric: Metric, recorded: Recorded) -> int | float | Fault | None:
    """What ``metric`` comes to on the episode ``recorded`` holds, with no model: its number, a
    yes or no as 1 or 0; None where it returns None or a read stopped it, since the conversation
    doesn't show what it asks; a :class:`Fault` where its code raises, or returns anything else."""
    with reading(_MetricRun(recorded)):
        try:
            value = metric.function()
        except Stopped:
            return None
        except Exception as error:
            return fault_of(metric.name, error)
    if value is None:
        return None
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, float)) and math.isfinite(value):
        return value
    code = metric.function.__code__
    return Fault(metric.name, f"it returned {value!r}, and a metric returns a finite number, or "
                              "None where it doesn't apply",
                 f"{Path(code.co_filename).name}:{code.co_firstlineno}")


def _names_in(code: types.CodeType) -> set[str]:
    """Every name ``code`` and the functions nested in it refer to."""
    names = set(code.co_names)
    for inner in code.co_consts:
        if isinstance(inner, types.CodeType):
            names |= _names_in(inner)
    return names


def can_reach_the_judge(requirement: Requirement) -> bool:
    """Whether ``requirement``'s code can reach ``judge()`` on some conversation, read from the
    code and running none of it: its body names ``judge``, or a function it names does, directly,
    through a module, or held in a closure, as an adopted standard's rule holds its body. The
    upper bound of a run's price rests on this, and a dry run can't give it: the dry run reaches
    only what its synthetic conversations reach, and a real one can reach more. It errs toward
    yes, since any name ``judge`` counts."""
    seen = set()
    pending: list[Any] = [requirement.function]
    while pending:
        one = pending.pop()
        one = getattr(one, "function", one)
        if not isinstance(one, types.FunctionType) or one in seen:
            continue
        seen.add(one)
        names = _names_in(one.__code__)
        if "judge" in names:
            return True
        held = [one.__globals__.get(name) for name in names]
        pending += held + [cell.cell_contents for cell in one.__closure__ or ()]
        pending += [getattr(module, name, None) for module in held
                    if isinstance(module, types.ModuleType) for name in names]
    return False
