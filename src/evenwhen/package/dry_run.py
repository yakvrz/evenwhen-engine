"""The dry run at load: every requirement and metric run on the package's synthetic
episodes (`package/synthetic.py`) before any episode is played.

A requirement's code runs with no model, so each runs once on each synthetic
episode, and what it reaches there is what its code computes from the
episode's values.

What the run finds:

- **A fault** — an error in the package's code — names the requirement or metric, the
  synthetic episode and the line. The rules a package takes from a standard by name run on the
  same episodes behind the library's interface
  (:meth:`~evenwhen.package.library.Library.dry_run`), each call's success as the package's tools
  give it; a fault their code meets is named alike. A tool's ``succeeded_when`` is run on each
  synthetic result of its tool too, since the page says of every call it
  shows whether it succeeded, and a fault there names the tool.
- **A requirement that reaches neither a check nor** ``judge()`` on any
  synthetic episode, nor stops at ``cant_tell(...)``: the dry run cannot tell what decides it.
- **The lines of the requirements files no run reached**, in a requirement
  or a helper, found by tracing the lines each run executes: the dry run
  cannot vouch for them. A line counts where a function's code runs on it; a
  docstring, a blank line, a comment and the lines that run as the module
  is imported, its own and a class body's, do not. A comment :data:`UNREACHED`
  after code acknowledges its line and every line of each statement that
  begins on it, a block's body among them; on a line of its own, it does the
  same for the next line that holds code. The lines it acknowledges are
  counted, not named. A mark none of whose lines went unreached is named,
  since it no longer says anything, and so is a mark that covers no line
  code runs on.
"""
from __future__ import annotations

import ast
import inspect
import io
import linecache
import re
import sys
import tokenize
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import CodeType, FrameType
from typing import Any

from evenwhen.authoring.conversation import Call
from evenwhen.authoring.voice import VoiceEndpoint
from evenwhen.authoring.words import Metric, Requirement
from evenwhen.package.library import (
    DryRunAsked,
    SyntheticRead,
    TakenDryRun,
    TakenRule,
    library,
)
from evenwhen.package.recorded import Recorded
from evenwhen.package.running import (
    Fault,
    RequirementRun,
    fault_of,
    metric_value,
    package_line,
    succeeded_on,
)
from evenwhen.package.synthetic import Synthesis, named_by
from evenwhen.package.unmet import Stretch, Unmet, unmet

#: The comment that acknowledges lines of a requirements file no synthetic
#: episode runs: written after code, it covers that line and every line of
#: each statement that begins on it; on a line of its own, the next line of
#: code and every line of each statement that begins there.
UNREACHED = "# evenwhen: unreached"
_UNREACHED = re.compile(r"#\s*evenwhen:\s*unreached\b")


@dataclass(frozen=True)
class Unreached:
    """Lines of a requirements file no run of the dry run reached, one after
    another among the lines code runs on: the file, by its path in the
    package, the first and the last, and the function they are in."""

    file: str
    first: int
    last: int
    function: str

    def __str__(self) -> str:
        lines = (f"{self.first}" if self.first == self.last else f"{self.first}-{self.last}")
        what = "this line" if self.first == self.last else "these lines"
        them = "it" if self.first == self.last else "them"
        return (f"{self.file}:{lines}: no synthetic conversation ran {what} of {self.function}, so "
                f"the dry run doesn't cover {them}")


@dataclass(frozen=True)
class DryRun:
    """What the dry run found: the faults (:func:`_fault`), the requirements
    that reached neither a check nor ``judge()`` on any synthetic episode,
    and the lines of the requirements files no run reached that no
    :data:`UNREACHED` mark covers. ``acknowledged`` counts the lines no run
    reached that a mark covers, and
    ``stale`` holds each line marked whose lines every run that could reach
    them did, by its file and its number, and ``empty`` each line marked that covers no line
    code runs on. ``unconditional`` holds the
    requirements :func:`unconditional` picks."""

    faults: tuple[str, ...]
    untested: tuple[str, ...]
    unreached: tuple[Unreached, ...]
    acknowledged: int
    stale: tuple[tuple[str, int], ...]
    unconditional: tuple[str, ...] = ()
    #: Each mark that covers no line a function's code runs on, by its file and its number.
    empty: tuple[tuple[str, int], ...] = ()
    #: Each condition no synthetic episode met that keeps lines of :attr:`unreached` unrun, with
    #: the requirements of :attr:`untested` whose own code it keeps from a check and ``judge()``
    #: (`package/unmet.py`).
    unmet: tuple[tuple[Unmet, tuple[str, ...]], ...] = ()
    #: The requirements of :attr:`untested` whose lines no synthetic episode ran are each marked
    #: :data:`UNREACHED`: acknowledged, so noted rather than warned of.
    acknowledged_rules: tuple[str, ...] = ()

    def unexplained(self) -> tuple[tuple[str, ...], tuple[Unreached, ...]]:
        """The requirements of :attr:`untested`, and the stretches of :attr:`unreached`, that no
        condition of :attr:`unmet` accounts for, and that no mark acknowledges."""
        explained = {name for _, rules in self.unmet for name in rules}
        stretches = {(one.file, one.first, one.last) for condition, _ in self.unmet
                     for one in condition.stretches}
        return (tuple(one for one in self.untested
                      if one not in explained and one not in self.acknowledged_rules),
                tuple(one for one in self.unreached
                      if (one.file, one.first, one.last) not in stretches))


def dry_run(requirements: Sequence[Requirement], *, tools: Mapping[str, Mapping[str, Any]],
            records: Mapping[str, Any], sources: Mapping[str, Path],
            written: bool = True, speaks: VoiceEndpoint | None = None,
            metrics: Sequence[Metric] = (), taken: Sequence[TakenRule] = ()) -> DryRun:
    """Every requirement, each rule ``taken`` from a standard by name and each of ``metrics``
    run on the synthetic episodes of a package whose
    ``TOOLS`` and ``RECORDS`` are ``tools`` and ``records``: those made as
    text episodes where it is ``written``, reaching its agent by ``reply``,
    and those made as spoken ones where it reaches it by ``speaks``, a voice
    endpoint. ``sources`` are its requirements files, each by its path in
    the package: ``requirements.py``, or every file under
    ``requirements/``, and ``metrics.py``, whose lines each run reaches are traced. The rules
    ``taken`` run behind the library's interface, after the package's own."""
    synthesis = Synthesis(tools, records, named_by(tools))
    smallest = [Recorded(one.turns, one.snapshots, tools, records, ended=one.ended)
                for one in synthesis.smallest(spoken=not written)]
    recorded = [Recorded(one.turns, one.snapshots, tools, records, ended=one.ended)
                for one in (*(synthesis.episodes() if written else ()),
                            *(synthesis.spoken(speaks.turn_silence)
                              if speaks is not None else ()))]
    faults = _tools_faults(recorded, tools)
    untested: list[str] = []
    only_judged: list[Requirement] = []
    reached = _Reached(sources)
    with reached:
        for requirement in requirements:
            ran = ran_on(requirement, recorded)
            if ran.error is not None and ran.faulted_on is not None:
                faults.append(_fault(f"the rule {requirement.name}", requirement.name,
                                     ran.faulted_on, ran.error))
                continue
            if not ran.tested:
                untested.append(requirement.name)
            if ran.only_judged:
                only_judged.append(requirement)
        found_taken = _taken_run(taken, recorded, smallest, tools, records)
        faults += [f"the rule {one.name} fails on synthetic conversation {one.faulted_on + 1}, "
                   f"at {one.fault.where or 'the package'}: {one.fault.error}"
                   for one in found_taken if one.fault is not None and one.faulted_on is not None]
        for metric in metrics:
            for turn, episode in enumerate(recorded):
                found = metric_value(metric, episode)
                if isinstance(found, Fault):
                    faults.append(f"the metric {metric.name} fails on synthetic conversation "
                                  f"{turn + 1}, at {found.where or 'the package'}: {found.error}")
                    break
    marks = {(file, line): {(file, one) for one in covers}
             for file, path in sources.items() for line, covers in _marked(path).items()}
    covered = {line for lines in marks.values() for line in lines}
    missed = reached.missed()
    said, *called = smallest
    unrun = reached.unreached(covered)
    conditions, _ = unmet([Stretch(one.file, one.first, one.last, one.function)
                           for one in unrun], sources, reached.ran)
    where = {one.name: reached.where(one) for one in requirements if one.name in untested}
    acknowledged = tuple(name for name, (file, function) in where.items()
                         if (lines := reached.of(file, function) & missed) and lines <= covered)
    runs_on = reached.runs_on()
    return DryRun(tuple(faults), tuple(untested), unrun, len(missed & covered),
                  tuple(line for line, lines in marks.items()
                        if lines & runs_on and not lines & missed),
                  (*(one.name for one in only_judged if unconditional(one, said, called)),
                   *(one.name for one in found_taken if one.unconditional)),
                  tuple(line for line, lines in marks.items() if not lines & runs_on),
                  tuple((condition, tuple(
                      name for name, held in where.items() if name not in acknowledged
                      and any((one.file, one.within) == held for one in condition.stretches)))
                        for condition in conditions),
                  acknowledged)


@dataclass(frozen=True)
class RanOn:
    """What one rule's code met on the synthetic episodes: the error it raised, on the episode at
    ``faulted_on``, after which it ran on no other, None for none; and, where it raised none,
    whether it reached a check, ``judge()`` or ``cant_tell(...)`` on any, ``tested``, and whether
    it reached ``judge()`` on every one and no check on any, ``only_judged``."""

    error: Exception | None
    faulted_on: int | None
    tested: bool
    only_judged: bool


def ran_on(requirement: Requirement, recorded: Sequence[Recorded]) -> RanOn:
    """``requirement``'s code run on each synthetic episode of ``recorded``, in order, until it
    raises."""
    tested, checked, always_judged = False, False, True
    for turn, episode in enumerate(recorded):
        run = RequirementRun(episode)
        try:
            run.through(requirement)
        except Exception as error:
            return RanOn(error, turn, False, False)
        tested = tested or bool(run.checks or run.judged or run.unsettled)
        checked = checked or bool(run.checks)
        always_judged = always_judged and bool(run.judged)
    return RanOn(None, None, tested, always_judged and not checked)


def _taken_run(taken: Sequence[TakenRule], recorded: Sequence[Recorded],
               smallest: Sequence[Recorded], tools: Mapping[str, Mapping[str, Any]],
               records: Mapping[str, Any]) -> tuple[TakenDryRun, ...]:
    """What the library's dry run found of each rule ``taken`` on the synthetic episodes
    ``recorded`` and the ``smallest`` ones, each call's success as the package's tools give it;
    nothing where the package takes no rule by name."""
    if not taken:
        return ()
    said, *called = (_read(one) for one in smallest)
    return library().dry_run(DryRunAsked(
        tuple(taken), {name: {part: value for part, value in tool.items()
                              if part != "succeeded_when"} for name, tool in tools.items()},
        records, tuple(_read(one) for one in recorded), said, tuple(called)))


def _read(recorded: Recorded) -> SyntheticRead:
    """A synthetic episode as the library's dry run reads it."""
    return SyntheticRead(recorded.turns, recorded.snapshots, recorded.ended,
                         succeeded_on(recorded))


def unconditional(requirement: Requirement, said: Recorded, called: Sequence[Recorded]) -> bool:
    """Whether ``requirement``, which reached ``judge()`` on every synthetic episode and no check
    on any, has no condition beyond the agent having done something: it reaches ``judge()`` on the
    smallest conversation where the agent only says something, ``said``, or on each where it only
    calls one tool, ``called``. A condition these conversations can't meet, on a record or a
    particular call, stops it there; so does an error, since code that reads what they don't hold
    is looking for more than that."""
    def judged(recorded: Recorded) -> bool:
        run = RequirementRun(recorded)
        try:
            run.through(requirement)
        except Exception:
            return False
        return bool(run.judged)

    return judged(said) or (bool(called) and all(judged(one) for one in called))


def _marked(source: Path) -> dict[int, set[int]]:
    """Each line of ``source`` whose comment is :data:`UNREACHED`, in order, with the lines it
    covers. A comment after code covers its own line and every line of each statement that
    begins on it; a comment on a line of its own covers the next line that holds code, and every
    line of each statement that begins there, none where no code follows it."""
    text = source.read_text(encoding="utf-8")
    tokens = list(tokenize.generate_tokens(io.StringIO(text).readline))
    code = {line for token in tokens if token.type not in _NOT_CODE
            for line in range(token.start[0], token.end[0] + 1)}
    starts: dict[int, set[int]] = {}
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.stmt):
            lines = set(range(node.lineno, (node.end_lineno or node.lineno) + 1))
            first = min([node.lineno, *(one.lineno for one in getattr(node, "decorator_list", ()))])
            for start in {node.lineno, first}:
                starts.setdefault(start, set()).update(lines | set(range(first, node.lineno)))
    marks: dict[int, set[int]] = {}
    for token in tokens:
        if token.type != tokenize.COMMENT or not _UNREACHED.search(token.string):
            continue
        line = token.start[0]
        target = line if line in code else next((one for one in sorted(code) if one > line), None)
        marks[line] = set() if target is None else {target, *starts.get(target, ())}
    return marks


#: The tokens that hold no code.
_NOT_CODE = frozenset({tokenize.COMMENT, tokenize.NL, tokenize.NEWLINE, tokenize.INDENT,
                       tokenize.DEDENT, tokenize.ENCODING, tokenize.ENDMARKER})


def _fault(subject: str, name: str, turn: int, error: Exception) -> str:
    """An error in the package's code the dry run met, ``subject`` a
    requirement's run or a tool's ``succeeded_when``, ``name`` the
    requirement's or the tool's, on the synthetic episode after ``turn``
    others: where it was met and, where it met a null, what was null on that line and what the
    synthetic conversations hold."""
    fault = fault_of(name, error)
    said = (f"{subject} fails on synthetic conversation {turn + 1}, at "
            f"{fault.where or 'the package'}: {fault.error}")
    null = _null_on_the_line(error)
    if not null and "NoneType" not in str(error):
        return said
    return (said + (f". On that line, {null}" if null else "")
            + ". The synthetic conversations take every value the package's schemas allow, null "
              "wherever a field may be null: the code has to handle each, or the schema has to "
              "rule it out")


def _null_on_the_line(error: Exception) -> str:
    """What was null on the package's line ``error`` was raised on: each name the line reads that
    held None, each ``name["key"]`` it reads whose value was None, and the tool of each call a name
    of that frame held; empty where none was."""
    last = package_line(error)
    if last is None:
        return ""
    line = linecache.getline(last.tb_frame.f_code.co_filename, last.tb_lineno)
    read = set(re.findall(r"[A-Za-z_]\w*", line))
    held = last.tb_frame.f_locals
    null = [f"{name} is null" for name, value in held.items() if name in read and value is None]
    null += [f'{name}["{key}"] is null' for name, value in held.items()
             if name in read and isinstance(value, dict)
             for key, inner in value.items() if inner is None and isinstance(key, str)
             and re.search(rf"\b{re.escape(name)}\[['\"]{re.escape(key)}['\"]\]", line)]
    if not null:
        return ""
    calls = sorted({value._name for value in held.values() if isinstance(value, Call)})
    return (" and ".join(null)
            + (f", in the call to {' and '.join(calls)}" if calls else ""))


class _Reached:
    """The lines of the requirements files the code run inside them
    executes, each by its file in the package and its number: with
    ``sys.monitoring`` where Python has it, which watches those files' code
    alone and each line only until it first runs, and otherwise with
    ``sys.settrace``, restoring the tracer in place before."""

    def __init__(self, sources: Mapping[str, Path]) -> None:
        self.sources = dict(sources)
        #: Each file's path in the package, by the name its code is
        #: compiled under.
        self.files = {str(path): file for file, path in self.sources.items()}
        self.ran: set[tuple[str, int]] = set()
        self._tool: int | None = None
        self._before: Callable[..., Any] | None = None

    def __enter__(self) -> _Reached:
        if not self.sources:
            return self
        monitoring = getattr(sys, "monitoring", None)
        if monitoring is not None:
            self._tool = self._monitor(monitoring)
        if self._tool is None:
            self._before = sys.gettrace()
            sys.settrace(self._called)
        return self

    def __exit__(self, *_exc: Any) -> None:
        if not self.sources:
            return
        if self._tool is not None:
            monitoring = sys.monitoring  # type: ignore[attr-defined]
            monitoring.set_events(self._tool, 0)
            monitoring.register_callback(self._tool, monitoring.events.LINE, None)
            monitoring.free_tool_id(self._tool)
        else:
            sys.settrace(self._before)
        for file, path in self.sources.items():
            for element, conditions in _filtered_comprehensions(path):
                if any((file, line) in self.ran for line in conditions):
                    self.ran |= {(file, line) for line in element}

    def _monitor(self, monitoring: Any) -> int | None:
        """Watch every line of the files' code, on a tool id no one holds."""
        for tool in range(6):
            try:
                monitoring.use_tool_id(tool, "evenwhen dry run")
            except ValueError:
                continue
            monitoring.register_callback(tool, monitoring.events.LINE, self._ran)
            monitoring.set_events(tool, monitoring.events.LINE)
            return tool
        return None

    def _ran(self, code: CodeType, line: int) -> Any:
        file = self.files.get(code.co_filename)
        if file is not None:
            self.ran.add((file, line))
        return sys.monitoring.DISABLE  # type: ignore[attr-defined]

    def _called(self, frame: FrameType, event: str, arg: Any) -> Any:
        return self._line if frame.f_code.co_filename in self.files else None

    def _line(self, frame: FrameType, event: str, arg: Any) -> Any:
        if event == "line":
            self.ran.add((self.files[frame.f_code.co_filename], frame.f_lineno))
        return self._line

    def _lines(self) -> dict[tuple[str, int], str]:
        return {(file, line): function for file, path in self.sources.items()
                for line, function in lines_code_runs_on(path).items()}

    def where(self, requirement: Requirement) -> tuple[str, str]:
        """The file, by its path in the package, and the function a requirement's code is."""
        code = requirement.function.__code__
        return self.files.get(code.co_filename, code.co_filename), code.co_name

    def of(self, file: str, function: str) -> set[tuple[str, int]]:
        """The lines code runs on in ``function`` of ``file``."""
        return {line for line, named in self._lines().items() if line[0] == file
                and named == function}

    def runs_on(self) -> set[tuple[str, int]]:
        """The lines code runs on."""
        return set(self._lines())

    def missed(self) -> set[tuple[str, int]]:
        """The lines code runs on that no run reached."""
        return self.runs_on() - self.ran

    def unreached(self, covered: set[tuple[str, int]]) -> tuple[Unreached, ...]:
        """The lines code runs on that no run reached, apart from those
        ``covered``, each stretch of them one after another in one function
        of one file together."""
        lines = self._lines()
        found: list[Unreached] = []
        for file, line in sorted(lines):
            if (file, line) in self.ran or (file, line) in covered:
                continue
            last = found[-1] if found else None
            between = [one for one_file, one in lines if last is not None
                       and one_file == last.file and last.last < one < line]
            if (last is not None and last.file == file and last.function == lines[file, line]
                    and not between):
                found[-1] = Unreached(file, last.first, line, last.function)
            else:
                found.append(Unreached(file, line, line, lines[file, line]))
        return tuple(found)


def lines_code_runs_on(source: Path) -> dict[int, str]:
    """Each line of ``source`` a function's code runs on, with the function's
    name: its own lines and those of the comprehensions and lambdas inside
    it, and not the line a function starts on, which only enters it. The
    lines that run as the module is imported are not among them: the
    module's own, a class body's, and a comprehension's within either."""
    lines: dict[int, str] = {}

    def within(code: CodeType, function: str, imported: bool) -> None:
        for held in code.co_consts:
            if not isinstance(held, CodeType):
                continue
            named = function if held.co_name.startswith("<") else held.co_name
            runs_as_imported = imported and (not held.co_flags & inspect.CO_OPTIMIZED
                                             or held.co_name in _COMPREHENSIONS)
            if not runs_as_imported:
                for _start, _end, line in held.co_lines():
                    if line is not None and line != held.co_firstlineno:
                        lines.setdefault(line, named)
            within(held, named, runs_as_imported)

    within(compile(source.read_text(encoding="utf-8"), str(source), "exec"), "", True)
    return lines


def _filtered_comprehensions(source: Path) -> list[tuple[range, set[int]]]:
    """Each comprehension of ``source`` with an ``if``: the lines of the value
    it collects, and the lines of its conditions. Its value's lines count as
    reached once a condition is, whether or not the condition held: Python
    3.12 and later report the value's line as run when it tests the condition,
    and Python 3.11 only when it holds, so the lines reached would otherwise
    depend on the version."""
    found: list[tuple[range, set[int]]] = []
    for node in ast.walk(ast.parse(source.read_text(encoding="utf-8"))):
        if not isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
            continue
        conditions = {line for generator in node.generators for condition in generator.ifs
                      for line in range(condition.lineno, (condition.end_lineno or 0) + 1)}
        if not conditions:
            continue
        values = (node.key, node.value) if isinstance(node, ast.DictComp) else (node.elt,)
        found.append((range(min(one.lineno for one in values),
                            max(one.end_lineno or one.lineno for one in values) + 1), conditions))
    return found


#: The names of the code of a comprehension, which runs where it stands.
_COMPREHENSIONS = frozenset({"<genexpr>", "<listcomp>", "<setcomp>", "<dictcomp>"})


def _tools_faults(recorded: Sequence[Recorded],
                  tools: Mapping[str, Mapping[str, Any]]) -> list[str]:
    """The first fault of each tool's ``succeeded_when`` on the synthetic
    results of its tool."""
    faults: dict[str, str] = {}
    for turn, episode in enumerate(recorded):
        for call in episode.conversation().calls:
            name = call.name
            if name in faults or not tools.get(name, {}).get("succeeded_when"):
                continue
            try:
                _ = call.succeeded  # runs the tool's succeeded_when on the result
            except Exception as error:
                faults[name] = _fault(f"the succeeded_when of the tool {name}", name, turn,
                                      error)
    return list(faults.values())
