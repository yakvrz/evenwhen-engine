"""A rule of a standard written out as one of a package's own rules: a ``def``
under ``@requirement``, in the words a package is written in
(`evenwhen/authoring/`), for the package's author to read and change as any
rule they wrote.

Its statement is the rule's sentence as the package would take it: the agent
and the person named by the package's names, and each parameter's value
written in. Its body is the rule function's own, as its module's source holds
it, with each value the body reads assigned at its top, so the copy decides
as the standard's rule does until it is changed. Each name the code reaches
outside itself is written as follows:

- a word of ``evenwhen.authoring``, imported from there;
- a module of Python's standard library, or a name from one, imported as the
  rule's module imports it;
- a helper or a constant of the rule's module, of another module of its
  standard, or of the module the standards share helpers in (`occasions.py`),
  written into the copy beside the rule, each once, read the same way in turn;
- a constant of the words' own modules, such as what a check's record calls
  the conversation, written as its value;
- ``current(...)``, the reading a measure of the call is asked of, written as
  ``conversation``, which asks the same reading.

Any other name is refused, naming it, since the copy would not run outside
Evenwhen's own code (:class:`NotCopied`).
"""
from __future__ import annotations

import ast
import builtins
import importlib
import importlib.util
import inspect
import json
import re
import sys
from collections.abc import Mapping, Sequence
from types import ModuleType
from typing import Any

import evenwhen.authoring as words
from evenwhen.standards.kinds import AGENT, PERSON, REFERENCES, TOOLS
from evenwhen.standards.standard import Rule, Standard
from evenwhen.standards.written import WIDTH, Copied, NotCopied

#: The modules a standard's helpers are written into a copy from: any module
#: of ``evenwhen.standards`` but those a standard and its parameters are declared with.
_STANDARDS = __name__.rsplit(".", 1)[0]
_DECLARED_WITH = (f"{_STANDARDS}.standard", f"{_STANDARDS}.kinds")

#: The modules of the words a package is written in.
_WORDS = words.__name__

#: A Sphinx role in a docstring, such as ``:data:`BACK_CHANNEL_SECONDS```,
#: written in a copy as plain code.
_ROLE = re.compile(r":(?:data|func|class|meth|attr|mod):`~?(?:[\w.]+\.)?(\w+)`")


def copied(standard: Standard, one: Rule, values: Mapping[str, Any], names: tuple[str, str],
           references: Mapping[str, str]) -> Copied:
    """``one``, a rule of ``standard``, written out as a package's own rule:
    its statement the sentence with the agent and the person named by
    ``names``, the package's ``AGENT_NAME`` and ``SIMULATED_USER_NAME``, and the
    ``values`` set, each by its parameter's name; ``references`` the name each
    reference among the values is bound to in the package, by the reference's
    name. A name its code reaches that the module says can't be written is
    :class:`NotCopied`."""
    made = Copied(one.name)
    module = sys.modules[one.function.__module__]
    reading = _read(module)
    node = reading.defined(one.name)
    if not isinstance(node, ast.FunctionDef):
        raise NotCopied(f"{one.name} isn't a def in {module.__name__}")
    found = _Found(made, module.__name__, _modules_of(standard))
    signature_end = max([node.lineno, *(argument.end_lineno or node.lineno
                                        for argument in node.args.args)])
    body = reading.rewritten(node, found, start=signature_end + 1, walked=node.body)
    read = {name.id for part in node.body for name in ast.walk(part)
            if isinstance(name, ast.Name) and isinstance(name.ctx, ast.Load)}
    assigned = [f"    {name} = {_literal(values[name], kind, references)}\n"
                for name, kind in one.parameters.items() if name in read]
    named = dict(zip((AGENT, PERSON), names, strict=True))
    statement = one.said(named, values)
    given = [references[held.name] for name, kind in one.parameters.items()
             if kind is REFERENCES for held in values[name]]
    given += [word for word, held in (("INSTRUCTIONS", one.instructions),
                                      ("RECORDING", one.recording)) if held]
    made.imports.add((_WORDS, "requirement"))
    made.imports |= {(_WORDS, word) for word in given if word in ("INSTRUCTIONS", "RECORDING")}
    lines = [f"# From the standard {standard.label}.\n", "@requirement(\n",
             _statement(statement)]
    if given:
        lines.append(f"    given={_tuple(given)},\n")
    lines += [")\n", f"def {one.name}():\n", *assigned, body]
    made.rule = "".join(lines)
    while found.pending:
        module, name = found.pending.pop(0)
        made.helpers.append((name, _read(module).helper(name, found)))
    made.helpers.sort(key=lambda helper: found.order[helper[0]])
    return made


def _statement(statement: str) -> str:
    """``statement=...`` as the copy writes it: split at spaces into strings
    of a line each, every one but the last ending with its space."""
    lead = "    statement="
    room = WIDTH - len(lead) - 2
    pieces: list[str] = []
    line = ""
    for word in statement.split(" "):
        tried = f"{line} {word}" if line else word
        if line and len(json.dumps(tried + " ", ensure_ascii=False)) - 2 > room:
            pieces.append(line + " ")
            line = word
        else:
            line = tried
    pieces.append(line)
    written = [json.dumps(piece, ensure_ascii=False) for piece in pieces]
    indent = " " * len(lead)
    return lead + f"\n{indent}".join(written) + ",\n"


def _literal(value: Any, kind: Any, references: Mapping[str, str]) -> str:
    """A parameter's value as Python the copy assigns."""
    if kind is REFERENCES:
        return _tuple([references[one.name] for one in value])
    if kind is TOOLS:
        return _tuple([json.dumps(one) for one in value])
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    return repr(value)


def _tuple(items: Sequence[str]) -> str:
    """A tuple of ``items``, each written as Python."""
    return f"({items[0]},)" if len(items) == 1 else f"({', '.join(items)})"


def _modules_of(standard: Standard) -> str:
    """What the modules a standard is written in are named by: its module,
    ``<name>_<version>``, and the modules of its parts beside it,
    ``<name>_<version>_<part>``."""
    return f"{_STANDARDS}.{standard.name.lower().replace(' ', '_')}_{standard.version}"


class _Found:
    """What a copy's code reaches as it is read: the helpers still to write,
    each ``(module, name)``, and the order each helper is written in, by its
    name: those of the modules every standard shares first, then those of the
    other modules of the rule's standard, named by ``standard``, then those of
    ``rules``, the rule's own module, each in the order its module holds them."""

    def __init__(self, made: Copied, rules: str, standard: str) -> None:
        self.made = made
        self.rules = rules
        self.standard = standard
        self.pending: list[tuple[ModuleType, str]] = []
        self.order: dict[str, tuple[int, int]] = {}
        self.modules: dict[str, str] = {}

    def helper(self, module: ModuleType, name: str, line: int) -> None:
        """Write the helper ``name``, at ``line`` of ``module``, into the copy,
        once."""
        held = self.modules.get(name)
        if held == module.__name__:
            return
        if held is not None:
            raise NotCopied(f"its code reaches two helpers named {name}, in {held} and "
                            f"{module.__name__}")
        self.modules[name] = module.__name__
        held_by = module.__name__
        self.order[name] = (2 if held_by == self.rules else 1 if held_by == self.standard
                            or held_by.startswith(f"{self.standard}_") else 0, line)
        self.pending.append((module, name))


class _Module:
    """A module of ``evenwhen.standards`` as its source reads: what each name it
    binds at its top level is, and the source of each."""

    def __init__(self, module: ModuleType) -> None:
        self.module = module
        self.source = inspect.getsource(module)
        self.lines = self.source.encode("utf-8").splitlines(keepends=True)
        self.tree = ast.parse(self.source)
        self.imported: dict[str, tuple[str, str | None]] = {}
        self.top: dict[str, ast.stmt] = {}
        for node in self.tree.body:
            if isinstance(node, ast.ImportFrom):
                origin = importlib.util.resolve_name(
                    "." * node.level + (node.module or ""), module.__package__ or "")
                for alias in node.names:
                    self.imported[alias.asname or alias.name] = (origin, alias.name)
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    self.imported[alias.asname or alias.name] = (alias.name, None)
            elif isinstance(node, (ast.FunctionDef, ast.ClassDef)):
                self.top[node.name] = node
            elif isinstance(node, (ast.Assign, ast.AnnAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                for target in targets:
                    if isinstance(target, ast.Name):
                        self.top[target.id] = node

    def defined(self, name: str) -> ast.stmt:
        """The statement at the module's top level that binds ``name``."""
        if name not in self.top:
            raise NotCopied(f"{self.module.__name__} binds no {name} at its top level")
        return self.top[name]

    def helper(self, name: str, found: _Found) -> str:
        """The source of the helper ``name``, the comment lines just above it
        among it, read as the module says."""
        node = self.defined(name)
        if isinstance(node, ast.ClassDef) or getattr(node, "decorator_list", None):
            raise NotCopied(f"its code reaches {name}, which isn't a plain function or value")
        start = node.lineno
        while start > 1 and self.lines[start - 2].lstrip().startswith(b"#"):
            start -= 1
        return _ROLE.sub(r"``\1``", self.rewritten(node, found, start=start))

    def rewritten(self, node: ast.stmt, found: _Found, *, start: int,
                  walked: Sequence[ast.AST] = ()) -> str:
        """The source of ``node`` from the line ``start`` to its end, each name
        it reaches outside itself written as the module says: in ``walked``, the
        parts of it written, or else in the whole of it."""
        local = _bound_within(node)
        reached = [one for part in (walked or [node]) for one in ast.walk(part)]
        replaced: list[tuple[int, int, int, int, str]] = []
        for one in reached:
            if (isinstance(one, ast.Call) and isinstance(one.func, ast.Name)
                    and one.func.id not in local
                    and self.imported.get(one.func.id) == (f"{_WORDS}.reading", "current")):
                found.made.imports.add((_WORDS, "conversation"))
                replaced.append(_span(one, "conversation"))
        for one in reached:
            if not isinstance(one, ast.Name) or not isinstance(one.ctx, ast.Load):
                continue
            if one.id in local or any(_within(one, span) for span in replaced):
                continue
            if isinstance(node, ast.FunctionDef) and one.id == node.name:
                continue
            written = self.reached(one.id, found)
            if written is not None:
                replaced.append(_span(one, written))
        return _spliced(self.lines, start, node.end_lineno or node.lineno, replaced)

    def reached(self, name: str, found: _Found) -> str | None:
        """How the copy writes ``name``, which the code reaches outside itself:
        None where it stands as it is, imported or written beside it, and
        otherwise what stands in its place."""
        if name in self.imported:
            origin, held = self.imported[name]
            if held is None:
                if origin.split(".")[0] not in sys.stdlib_module_names:
                    raise NotCopied(f"its code reaches the module {origin}, which a package "
                                    "can't import")
                found.made.imports.add((origin, None))
                return None
            if origin == _WORDS or origin.startswith(f"{_WORDS}."):
                public = getattr(words, held, None)
                value = getattr(importlib.import_module(origin), held)
                if held in words.__all__ and public is value and held == name:
                    found.made.imports.add((_WORDS, held))
                    return None
                if isinstance(value, (str, int, float)) and not isinstance(value, bool):
                    return json.dumps(value) if isinstance(value, str) else repr(value)
                raise NotCopied(f"its code reaches {held} of {origin}, which isn't a word of "
                                f"{_WORDS}")
            if origin.startswith(f"{_STANDARDS}.") and origin not in _DECLARED_WITH:
                if held != name:
                    raise NotCopied(f"its code reaches {held} of {origin} as {name}")
                shared = importlib.import_module(origin)
                found.helper(shared, held, _read(shared).defined(held).lineno)
                return None
            if origin.split(".")[0] in sys.stdlib_module_names:
                found.made.imports.add((origin, held))
                return None
            raise NotCopied(f"its code reaches {held} of {origin}, which a package can't import")
        if name in self.top:
            value = getattr(self.module, name, None)
            if isinstance(value, (Rule, Standard)):
                raise NotCopied(f"its code reaches {name}, another rule or a standard")
            found.helper(self.module, name, self.top[name].lineno)
            return None
        if hasattr(builtins, name):
            return None
        raise NotCopied(f"its code reaches {name}, which {self.module.__name__} doesn't bind")


#: Each module read, by its name.
_READ: dict[str, _Module] = {}


def _read(module: ModuleType) -> _Module:
    """``module`` as its source reads, read once."""
    if module.__name__ not in _READ:
        _READ[module.__name__] = _Module(module)
    return _READ[module.__name__]


def _bound_within(node: ast.stmt) -> set[str]:
    """Each name ``node``, a function or an assignment, binds for itself: its
    parameters and every name it stores, its nested functions' and its
    comprehensions' among them."""
    if not isinstance(node, ast.FunctionDef):
        return set()
    bound = set()
    for one in ast.walk(node):
        if isinstance(one, ast.arg):
            bound.add(one.arg)
        elif isinstance(one, ast.Name) and isinstance(one.ctx, (ast.Store, ast.Del)):
            bound.add(one.id)
        elif isinstance(one, (ast.FunctionDef, ast.AsyncFunctionDef)) and one is not node:
            bound.add(one.name)
    return bound


def _span(node: ast.expr, text: str) -> tuple[int, int, int, int, str]:
    return (node.lineno, node.col_offset, node.end_lineno or node.lineno,
            node.end_col_offset or node.col_offset, text)


def _within(node: ast.expr, span: tuple[int, int, int, int, str]) -> bool:
    line, column, end_line, end_column, _ = span
    return ((node.lineno, node.col_offset) >= (line, column)
            and (node.end_lineno or node.lineno, node.end_col_offset or 0)
            <= (end_line, end_column))


def _spliced(lines: Sequence[bytes], start: int, end: int,
             replaced: Sequence[tuple[int, int, int, int, str]]) -> str:
    """The lines ``start`` to ``end`` of a source, each span of ``replaced``,
    ``(line, column, end line, end column, text)``, its columns in bytes as the
    parser gives them, written as its text."""
    held = [bytearray(line) for line in lines]
    for line, column, end_line, end_column, text in sorted(replaced, reverse=True):
        if line != end_line:
            raise NotCopied("a name to write over spans more than one line")
        held[line - 1][column:end_column] = text.encode("utf-8")
    return b"".join(held[start - 1:end]).decode("utf-8")
