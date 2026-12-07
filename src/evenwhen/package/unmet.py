"""Why the dry run left lines of the requirements files unrun (`package/dry_run.py`): for each
stretch of lines no synthetic conversation ran, the condition that kept every one of them out,
read from the source around it, and the warning that names it once for every stretch and rule
it keeps out.

The condition is the innermost one around the stretch whose own line ran: the test of an ``if``
or a ``while`` the stretch is the body of, or the ``else`` of; the list a ``for`` the stretch is
the body of goes over; the operands before it in an ``and`` or an ``or``; the body of a ``try``
whose handler it is; or, for a function none of whose lines ran, the function, which nothing
called. A stretch with none of these around it, such as the lines after a ``return`` every
conversation reached, keeps its own warning.
"""
from __future__ import annotations

import ast
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from evenwhen.core.report_format import listed

#: How much of a condition's source a warning quotes.
_QUOTED = 90


@dataclass(frozen=True)
class Stretch:
    """Lines of a requirements file no run reached, one after another: the file, by its path in
    the package, the first and the last, and the name of the function they are in, ``within``."""

    file: str
    first: int
    last: int
    within: str


@dataclass(frozen=True)
class Unmet:
    """A condition no synthetic conversation met, wherever it stands: its file, what it says,
    ``said``, each line it stands on, each line a mark acknowledging it goes on, ``marks``, and
    the stretches it kept unrun, a function's that only those stretches call among them."""

    file: str
    said: str
    lines: tuple[int, ...]
    marks: tuple[int, ...]
    stretches: tuple[Stretch, ...]
    #: Whether it is a function nothing called.
    uncalled: bool = False


def unmet(stretches: Sequence[Stretch], sources: Mapping[str, Path],
          ran: Collection[tuple[str, int]]) -> tuple[tuple[Unmet, ...], tuple[Stretch, ...]]:
    """The conditions that kept ``stretches`` unrun, each once, however many lines it stands on,
    with every stretch it kept out, and the stretches no condition is found for; ``sources`` are
    the requirements files by their paths in the package and ``ran`` the lines that ran. A
    function nothing called, every call of which is in a stretch kept out, is kept out by what
    kept out its first call."""
    guards: dict[Stretch, tuple[int, str, int, str | None]] = {}
    alone: list[Stretch] = []
    for stretch in stretches:
        guard = _guard(sources[stretch.file], stretch, {line for file, line in ran
                                                         if file == stretch.file})
        if guard is None:
            alone.append(stretch)
        else:
            guards[stretch] = guard
    found: dict[tuple[str, str], Unmet] = {}
    for stretch in guards:
        cause = _cause(stretch, guards, sources, set())
        line, said, mark, called = guards[cause]
        held = found.get((stretch.file, said))
        lines = (*(held.lines if held else ()), *(() if cause is not stretch else (line,)))
        marks = (*(held.marks if held else ()), *(() if cause is not stretch else (mark,)))
        found[stretch.file, said] = Unmet(stretch.file, said, tuple(dict.fromkeys(lines)),
                                          tuple(dict.fromkeys(marks)),
                                          (*(held.stretches if held else ()), stretch),
                                          called is not None)
    return tuple(found.values()), tuple(alone)


def _cause(stretch: Stretch, guards: Mapping[Stretch, tuple[int, str, int, str | None]],
           sources: Mapping[str, Path], seen: set[Stretch]) -> Stretch:
    """The stretch whose condition keeps ``stretch`` unrun: its own, or, for a function nothing
    called every call of which is in another stretch kept out, that stretch's cause."""
    called = guards[stretch][3]
    if called is None or stretch in seen:
        return stretch
    seen.add(stretch)
    tree, _ = _parsed(sources[stretch.file])
    calls = [node.lineno for node in ast.walk(tree) if isinstance(node, ast.Call)
             and isinstance(node.func, ast.Name) and node.func.id == called]
    within = [next((one for one in guards if one.file == stretch.file
                    and one.first <= line <= one.last), None) for line in calls]
    if not calls or any(one is None for one in within):
        return stretch
    first = within[0]
    assert first is not None
    return _cause(first, guards, sources, seen)


def warning(condition: Unmet, rules: Sequence[str], mark: str) -> str:
    """The warning for ``condition``, naming the ``rules`` it keeps from reaching a check or
    ``judge()`` on every synthetic conversation, and the comment ``mark`` that acknowledges it."""
    others = [one for one in condition.stretches if one.within not in rules]
    count = sum(one.last - one.first + 1 for one in others)
    functions = listed(list(dict.fromkeys(one.within for one in others)))
    unrun = (f"{count} line{'s' if count > 1 else ''} of {functions} "
             f"{'don' if count > 1 else 'doesn'}'t run" if functions else "")
    kept = (f"the rule{'s' if len(rules) > 1 else ''} {listed(list(rules))} "
            f"reach{'' if len(rules) > 1 else 'es'} neither a check nor judge() on any synthetic "
            "conversation" if rules else "")
    where = (f"{condition.file}:{condition.lines[0]}" if len(condition.lines) == 1
             else f"{condition.file}, lines {listed([str(one) for one in condition.lines])}")
    one = len(condition.marks) == 1
    marks = (f"line {condition.marks[0]}" if one
             else f"lines {listed([str(line) for line in condition.marks])}")
    if not set(condition.marks) <= set(condition.lines):
        marks += (", where the statement it stands in starts" if one
                  else ", where the statements it stands in start")
    can = "calls it" if condition.uncalled else "can meet it"
    return (f"{where}: {condition.said}, so {' and '.join(one for one in (kept, unrun) if one)}. "
            "Synthetic conversations take their values from TOOLS and RECORDS alone: if only a "
            f"real conversation {can}, end {marks} with {mark}, or put the comment on a line of "
            f"its own just above {'it' if one else 'each'}")


def _guard(source: Path, stretch: Stretch,
           ran: Collection[int]) -> tuple[int, str, int, str | None] | None:
    """The condition that kept ``stretch`` of ``source`` unrun, as its line, what it says, the
    line a mark acknowledging it goes on and, where it is a function nothing called, the
    function's name; None where none is found."""
    tree, text = _parsed(source)
    statement: ast.stmt | None = None
    found: tuple[int, str, int, str | None] | None = None
    for node in ast.walk(tree):
        if not _holds(node, stretch.first):
            continue
        if isinstance(node, ast.stmt) and (statement is None or _within(node, statement)):
            statement = node
    for node in _around(tree, stretch.first):
        said = _condition(node, stretch.first, text, ran)
        if said is not None:
            line, words = said
            mark = node.lineno if isinstance(node, ast.stmt) else (
                statement.lineno if statement is not None else line)
            called = (node.name if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                      else None)
            found = (line, words, mark, called)
    return found


def _around(tree: ast.AST, line: int) -> list[ast.AST]:
    """Every node that holds ``line``, the outermost first."""
    held: list[ast.AST] = []

    def visit(node: ast.AST) -> None:
        for child in ast.iter_child_nodes(node):
            if _holds(child, line):
                held.append(child)
                visit(child)

    visit(tree)
    return held


def _condition(node: ast.AST, line: int, text: str,
               ran: Collection[int]) -> tuple[int, str] | None:
    """What ``node`` holds back from ``line``, where it is a condition around it whose own line
    ran: its line and what it says; None otherwise."""
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        body = [one for one in range(node.body[0].lineno, (node.end_lineno or 0) + 1)
                if one in ran]
        return None if body else (node.lineno, f"nothing calls {node.name} on any synthetic "
                                               "conversation")
    if node.lineno not in ran or node.lineno == line:
        return None
    if isinstance(node, (ast.If, ast.While)):
        if _in(node.body, line):
            return node.lineno, f"no synthetic conversation meets `{_quoted(node.test, text)}`"
        if _in(node.orelse, line):
            return node.lineno, (f"`{_quoted(node.test, text)}` holds on every synthetic "
                                 "conversation")
    if isinstance(node, (ast.For, ast.AsyncFor)) and _in(node.body, line):
        return node.lineno, f"`{_quoted(node.iter, text)}` is empty on every synthetic conversation"
    if isinstance(node, ast.Try) and any(_in([one], line) for one in node.handlers):
        return node.lineno, "nothing in the try block raises on any synthetic conversation"
    if isinstance(node, ast.BoolOp):
        before = [one for one in node.values if (one.end_lineno or one.lineno) < line]
        if before and len(before) < len(node.values):
            joined = (" and " if isinstance(node.op, ast.And) else " or ").join(
                _quoted(one, text) for one in before)
            if isinstance(node.op, ast.And):
                return before[-1].lineno, f"no synthetic conversation meets `{_short(joined)}`"
            return before[-1].lineno, f"`{_short(joined)}` holds on every synthetic conversation"
    return None


def _parsed(source: Path) -> tuple[ast.Module, str]:
    text = source.read_text(encoding="utf-8")
    return _tree(text), text


@cache
def _tree(text: str) -> ast.Module:
    return ast.parse(text)


def _holds(node: ast.AST, line: int) -> bool:
    first = getattr(node, "lineno", None)
    return first is not None and first <= line <= (getattr(node, "end_lineno", None) or first)


def _within(inner: ast.AST, outer: ast.AST) -> bool:
    return (outer.lineno, -(outer.end_lineno or 0)) <= (inner.lineno, -(inner.end_lineno or 0))


def _in(body: Sequence[ast.AST], line: int) -> bool:
    return any(_holds(one, line) for one in body)


def _quoted(node: ast.AST, text: str) -> str:
    return _short(" ".join((ast.get_source_segment(text, node) or ast.unparse(node)).split()))


def _short(said: str) -> str:
    return said if len(said) <= _QUOTED else said[:_QUOTED - 1].rstrip() + "…"
