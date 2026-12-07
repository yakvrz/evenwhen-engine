"""What the load checks of the scenarios from their source. A scenario's body
reaches the package's own systems, so the load never runs it; it reads
``scenarios.py`` instead.

- **``brief`` is reached exactly once on every path through a body.** A path
  runs through the body's statements in order: each branch of an ``if``, a
  ``match`` or a ``try`` is a path of its own, a ``return`` ends a path, and
  a ``raise`` ends one that is never played. A function ``scenarios.py``
  defines that the body calls is followed, its paths joined to the body's.
  ``brief`` in a loop or a comprehension may be reached no times or several,
  and is refused as such.
- **No label ``brief`` gives is the agent's or the counterpart's name,** case
  and spacing aside: each text written as a key of the dict it is given.
- **The manners ``brief`` names are some of ``MANNERS``:** a list or a tuple
  of one or more of its texts, none named twice, where the source shows
  them. ``manners=`` in a package that declares no ``MANNERS`` is refused,
  unless the source shows it is None.
- **Each share ``brief`` gives, as ``interrupts`` or ``pauses``, is a number
  above 0 and at most 1,** never ``True`` or ``False``, where the source
  shows it. Either in a package that declares no ``speaks`` is refused,
  unless the source shows it is None.
- **The fields a body reads are ones ``RECORDS`` declares:** each text used
  as a key of what an operation of ``environment.py`` returned, or of an
  item or a field of it. One ``RECORDS`` declares nowhere is warned of.

The source shows a value given to ``brief`` where it is a constant written
in the call, a number with its sign among them, a list or a tuple written
there whose every item the source shows, or a name the file binds at its
top to None, a text, a number or a tuple, read as the import left it, where
the function does not bind it itself and no function of the file declares
it ``global``.

The first four refuse the package, since every episode of the scenario
would fault on them; the fifth is warned of, as every other text the
schemas do not declare is (`package/undeclared.py`). An error the source
cannot show, such as manners or a share a body builds as it runs, is a
fault on the episode whose body raises it.

What a scenario is played from in its file is read here too
(:func:`played_from`), for a run to record beside its episodes.
"""
from __future__ import annotations

import ast
import inspect
import symtable
import textwrap
from collections.abc import Callable, Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any

from evenwhen.authoring.scenario import drawn_from, share_cued
from evenwhen.authoring.words import folded
from evenwhen.package.undeclared import a_text

#: The module the words are imported from.
_AUTHORING = "evenwhen.authoring"

#: How many briefs a path reaches, as far as the check tells them apart: none,
#: one, or more than one.
_NONE, _ONCE, _MORE = 0, 1, 2

#: A value the source does not show: one a body builds as it runs.
_UNREAD = object()


def checked(path: Path, scenarios: Sequence[str], names: tuple[str, str],
            records: Mapping[str, Any], manners: Sequence[str], speaks: bool,
            bound: Mapping[str, Any]) -> tuple[list[str], list[str]]:
    """What ``scenarios.py`` at ``path`` is refused for, and what it is
    warned of, for the ``@scenario`` functions named ``scenarios``, whose
    agent and counterpart go by ``names``, in a package whose ``MANNERS``
    are ``manners`` and that declares ``speaks`` where ``speaks`` is True.
    ``bound`` is what the file binds at its top, as its import left it."""
    text = path.read_text(encoding="utf-8")
    tree = ast.parse(text, filename=str(path))
    source = _Source(path.name, tree, symtable.symtable(text, str(path), "exec"))
    reasons: list[str] = []
    for function in source.functions.values():
        if function.name in scenarios:
            reasons += source.briefed_once(function)
    reasons += source.labels(names)
    reasons += source.manners(manners, bound)
    reasons += source.shares(speaks, bound)
    return reasons, source.fields(_declared_fields(records))


class _Source:
    """``scenarios.py``, read: the functions it defines, each with the names
    it binds itself, the spellings it imports ``brief`` under, and the
    operations it imports from ``environment.py``."""

    def __init__(self, file: str, tree: ast.Module, table: symtable.SymbolTable) -> None:
        self.file = file
        self.tree = tree
        self.functions = {node.name: node for node in tree.body
                          if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}
        self.scopes = {one.get_name(): one for one in table.get_children()
                       if one.get_type() == "function"}
        self.rebound = _declared_global(table)
        self.brief_names: set[str] = set()
        self.authoring_modules: set[str] = set()
        self.operations: set[str] = set()
        self.environment_modules: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module == _AUTHORING:
                self.brief_names |= {one.asname or one.name for one in node.names
                                     if one.name == "brief"}
            elif isinstance(node, ast.ImportFrom) and node.module == "environment":
                self.operations |= {one.asname or one.name for one in node.names}
            elif isinstance(node, ast.Import):
                for one in node.names:
                    if one.name == _AUTHORING:
                        self.authoring_modules.add(one.asname or one.name)
                    elif one.name == "environment":
                        self.environment_modules.add(one.asname or one.name)

    # -- brief, exactly once -------------------------------------------------------

    def briefed_once(self, function: ast.FunctionDef | ast.AsyncFunctionDef) -> list[str]:
        """Why a scenario's body does not reach ``brief`` exactly once on
        every path: that one may reach it no times, or more than once, or
        reaches it in a loop."""
        looped: list[str] = []
        ends = self._through(function.body, {_NONE}, looped, (function.name,))
        where = f"{self.file}:{function.lineno}: the scenario {function.name}"
        reasons = [f"{where} calls brief(...) {one}, where it may run no times or several. A "
                   "scenario's function gives the simulated user its input exactly once"
                   for one in dict.fromkeys(looped)]
        if _NONE in ends:
            reasons.append(f"{where} may finish without calling brief(...). A scenario's function "
                           "gives the simulated user its input exactly once, on every path")
        if _MORE in ends:
            reasons.append(f"{where} may call brief(...) more than once. A scenario's function "
                           "gives the simulated user its input exactly once, on every path")
        return reasons

    def _through(self, body: Sequence[ast.stmt], counts: set[int], looped: list[str],
                 following: tuple[str, ...]) -> set[int]:
        """The counts of briefs the paths through ``body`` finish on, from
        paths that reached it on ``counts``: those that run off its end and
        those that return."""
        ends: set[int] = set()
        for statement in body:
            counts, returned = self._statement(statement, counts, looped, following)
            ends |= returned
            if not counts:
                break
        return ends | counts

    def _statement(self, statement: ast.stmt, counts: set[int], looped: list[str],
                   following: tuple[str, ...]) -> tuple[set[int], set[int]]:
        """The counts the paths through one statement go on with, and those
        of the paths it returns on."""
        if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            return counts, set()
        if isinstance(statement, ast.Return):
            return set(), self._reached(statement, counts, looped, following)
        if isinstance(statement, ast.Raise):
            return set(), set()
        if isinstance(statement, ast.If):
            counts = self._reached(statement.test, counts, looped, following)
            return self._branches([statement.body, statement.orelse], counts, looped, following)
        if isinstance(statement, ast.Match):
            counts = self._reached(statement.subject, counts, looped, following)
            last = statement.cases[-1] if statement.cases else None
            unmatched = [] if last is not None and last.guard is None and isinstance(
                last.pattern, ast.MatchAs) and last.pattern.pattern is None else [[]]
            return self._branches([case.body for case in statement.cases] + unmatched, counts,
                                  looped, following)
        if isinstance(statement, (ast.For, ast.AsyncFor, ast.While)):
            head = statement.test if isinstance(statement, ast.While) else statement.iter
            counts = self._reached(head, counts, looped, following)
            if self._briefs_in(statement.body, following):
                looped.append(f"at line {statement.lineno}, inside a loop")
            going, returned = self._branches([statement.body, statement.orelse], counts, [],
                                             following)
            return going | counts, returned
        if isinstance(statement, (ast.Try, ast.TryStar)):
            # A handler may take over anywhere in the body: from where the
            # body began, or from where it ran off.
            ran, returned = self._branches([statement.body], counts, looped, following)
            going = ran
            if statement.orelse:
                going, back = self._branches([statement.orelse], ran, looped, following)
                returned |= back
            for handler in statement.handlers:
                handled, back = self._branches([handler.body], counts | ran, looped, following)
                going, returned = going | handled, returned | back
            if statement.finalbody:
                going, back = self._branches([statement.finalbody], going, looped, following)
                returned |= back
            return going, returned
        if isinstance(statement, (ast.With, ast.AsyncWith)):
            for item in statement.items:
                counts = self._reached(item.context_expr, counts, looped, following)
            return self._branches([statement.body], counts, looped, following)
        return self._reached(statement, counts, looped, following), set()

    def _branches(self, bodies: Sequence[Sequence[ast.stmt]], counts: set[int],
                  looped: list[str], following: tuple[str, ...]) -> tuple[set[int], set[int]]:
        """Each of ``bodies`` a path of its own from ``counts``: the counts
        they go on with, and those they return on."""
        going: set[int] = set()
        returned: set[int] = set()
        for body in bodies:
            reached = counts
            for statement in body:
                reached, back = self._statement(statement, reached, looped, following)
                returned |= back
                if not reached:
                    break
            going |= reached
        return going, returned

    def _reached(self, node: ast.AST, counts: set[int], looped: list[str],
                 following: tuple[str, ...]) -> set[int]:
        """The counts after the briefs one expression or simple statement
        reaches: each call of ``brief``, and each function ``scenarios.py``
        defines that it calls, followed."""
        for call in _calls(node):
            if self._is_brief(call.func):
                counts = {min(count + 1, _MORE) for count in counts}
            elif isinstance(call.func, ast.Name) and call.func.id in self.functions \
                    and call.func.id not in following:
                helper = self.functions[call.func.id]
                inner: list[str] = []
                ends = self._through(helper.body, {_NONE}, inner, (*following, helper.name))
                looped += [f"{one} of {helper.name}" for one in inner]
                counts = {min(count + end, _MORE) for count in counts for end in ends}
        for inside in _loops_within(node):
            if any(self._is_brief(call.func) for call in _calls(inside, into_loops=True)):
                looped.append(f"at line {inside.lineno}, inside a comprehension")
        return counts

    def _briefs_in(self, body: Sequence[ast.stmt], following: tuple[str, ...]) -> bool:
        """Whether a path through ``body`` may reach ``brief``."""
        return bool(self._through(body, {_NONE}, [], following) - {_NONE})

    def _is_brief(self, func: ast.expr) -> bool:
        if isinstance(func, ast.Name):
            return func.id in self.brief_names
        return (isinstance(func, ast.Attribute) and func.attr == "brief"
                and isinstance(func.value, ast.Name)
                and func.value.id in self.authoring_modules)

    # -- the labels ------------------------------------------------------------------

    def labels(self, names: tuple[str, str]) -> list[str]:
        """Each label written as a key of the dict a ``brief`` is given that
        is the name of the agent or the counterpart."""
        named = {folded(name): name for name in names}
        reasons = []
        for call in ast.walk(self.tree):
            if not isinstance(call, ast.Call) or not self._is_brief(call.func):
                continue
            given = call.args[1] if len(call.args) > 1 else next(
                (one.value for one in call.keywords if one.arg == "given"), None)
            if not isinstance(given, ast.Dict):
                continue
            for key in given.keys:
                if isinstance(key, ast.Constant) and isinstance(key.value, str) \
                        and folded(key.value) in named:
                    reasons.append(
                        f"{self.file}:{key.lineno}: brief(...) labels a thing {key.value!r}, which "
                        "is the name of the agent or the simulated user, "
                        f"{named[folded(key.value)]!r}. The texts use their names, so no label can "
                        "be one")
        return reasons

    # -- the manners and the share -----------------------------------------------------

    def manners(self, declared: Sequence[str], bound: Mapping[str, Any]) -> list[str]:
        """Why the manners a ``brief`` names are not some of ``declared``,
        the package's ``MANNERS``
        (:func:`~evenwhen.authoring.scenario.drawn_from`): each ``manners=``
        the source does not show is None where it declares none, and each the
        source shows where it declares some."""
        reasons = []
        for given, value in self._given("manners", bound):
            if value is _UNREAD and declared:
                continue
            try:
                drawn_from(value, declared)
            except (TypeError, ValueError) as error:
                reasons.append(f"{self.file}:{given.lineno}: {error}")
        return reasons

    def shares(self, speaks: bool, bound: Mapping[str, Any]) -> list[str]:
        """Why a share a ``brief`` gives as ``interrupts`` or ``pauses`` is
        not one (:func:`~evenwhen.authoring.scenario.share_cued`): each the
        source does not show is None where the package declares no
        ``speaks``, and each the source shows where it declares one."""
        reasons = []
        for keyword in ("interrupts", "pauses"):
            for given, value in self._given(keyword, bound):
                if value is _UNREAD and speaks:
                    continue
                try:
                    share_cued(value, speaks, keyword)
                except (TypeError, ValueError) as error:
                    reasons.append(f"{self.file}:{given.lineno}: {error}")
        return reasons

    def _given(self, keyword: str, bound: Mapping[str, Any]
               ) -> Iterator[tuple[ast.keyword, Any]]:
        """Each ``keyword=`` a ``brief`` is given, with its value where the
        source shows it (:func:`_shown`), :data:`_UNREAD` where it does not.
        A name the file binds at its top is read only where its value cannot
        change after the import: None, a text, a number or a tuple, that no
        function declares ``global``."""
        own = {id(call): self.scopes.get(function.name)
               for function in self.functions.values() for call in _calls(function)}
        fixed = {name: value for name, value in bound.items() if name not in self.rebound
                 and (value is None or isinstance(value, (str, int, float, tuple)))}
        for call in ast.walk(self.tree):
            if not isinstance(call, ast.Call) or not self._is_brief(call.func):
                continue
            for given in call.keywords:
                if given.arg == keyword:
                    yield given, _shown(given.value, own.get(id(call)), fixed)

    # -- the fields ------------------------------------------------------------------

    def fields(self, declared: set[str]) -> list[str]:
        """Each text used as a field of what an operation of
        ``environment.py`` returned that ``RECORDS`` declares nowhere."""
        warnings = []
        for function in self.functions.values():
            for key, line, operation in self._read(function):
                if key not in declared:
                    warnings.append(
                        f"{self.file}:{line}: {key!r} is read as a field of what {operation} "
                        "returned, but RECORDS declares no field with that name")
        return warnings

    def _read(self, function: ast.FunctionDef | ast.AsyncFunctionDef
              ) -> Iterator[tuple[str, int, str]]:
        """Each text used as a key of a value that came from an operation of
        ``environment.py`` in ``function``, with its line and the operation.
        A name came from one where every value it is bound to in the
        function did."""
        bindings: dict[str, list[ast.expr]] = {}
        for node in ast.walk(function):
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    for name in _bound(target):
                        bindings.setdefault(name, []).append(node.value)
            elif isinstance(node, (ast.AnnAssign, ast.AugAssign, ast.NamedExpr)) \
                    and node.value is not None:
                for name in _bound(node.target):
                    bindings.setdefault(name, []).append(node.value)
            elif isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)):
                for name in _bound(node.target):
                    bindings.setdefault(name, []).append(node.iter)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                for argument in node.args.args + node.args.kwonlyargs:
                    bindings.setdefault(argument.arg, []).append(ast.Constant(None))
        came_from: dict[str, str] = {}
        changed = True
        while changed:
            changed = False
            for name, values in bindings.items():
                operations = [self._from_an_operation(value, came_from) for value in values]
                if name not in came_from and operations and all(operations):
                    came_from[name] = operations[0]
                    changed = True
        for node in ast.walk(function):
            if isinstance(node, ast.Subscript):
                operation, key = self._from_an_operation(node.value, came_from), a_text(node.slice)
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                    and node.func.attr == "get" and node.args:
                operation = self._from_an_operation(node.func.value, came_from)
                key = a_text(node.args[0])
            else:
                continue
            if operation and key is not None:
                yield key, node.lineno, operation

    def _from_an_operation(self, node: ast.expr, came_from: Mapping[str, str]) -> str:
        """The operation of ``environment.py`` a value came from, where it is
        one's result, a name bound to one, or an item or a field of one."""
        if isinstance(node, ast.Name):
            return came_from.get(node.id, "")
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name) and func.id in self.operations:
                return func.id
            if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) \
                    and func.value.id in self.environment_modules:
                return func.attr
            return ""
        if isinstance(node, ast.Subscript):
            return self._from_an_operation(node.value, came_from)
        return ""


def _declared_fields(schema: Any) -> set[str]:
    """Every field name ``RECORDS`` declares, at any depth."""
    found: set[str] = set()
    if isinstance(schema, Mapping):
        properties = schema.get("properties")
        if isinstance(properties, Mapping):
            found |= set(properties)
            for inner in properties.values():
                found |= _declared_fields(inner)
        found |= _declared_fields(schema.get("items"))
        for word in ("anyOf", "oneOf", "allOf"):
            for inner in schema.get(word) or ():
                found |= _declared_fields(inner)
    return found


def _shown(node: ast.expr, scope: symtable.SymbolTable | None,
           bound: Mapping[str, Any]) -> Any:
    """The value ``node`` is where the source shows it: a constant written
    there, a number with its sign among them; a list or a tuple written
    there, each item one the source shows; or a name the file binds at its
    top, as ``bound`` holds it, that ``scope``, the function it is read in,
    does not bind itself. :data:`_UNREAD` where it is not."""
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)) \
            and isinstance(node.operand, ast.Constant) \
            and isinstance(node.operand.value, (int, float)) \
            and not isinstance(node.operand.value, bool):
        return -node.operand.value if isinstance(node.op, ast.USub) else node.operand.value
    if isinstance(node, (ast.List, ast.Tuple)):
        items = [_shown(one, scope, bound) for one in node.elts]
        if any(one is _UNREAD for one in items):
            return _UNREAD
        return list(items) if isinstance(node, ast.List) else tuple(items)
    if isinstance(node, ast.Name) and scope is not None and node.id in bound:
        try:
            symbol = scope.lookup(node.id)
        except KeyError:
            return _UNREAD
        if symbol.is_global():
            return bound[node.id]
    return _UNREAD


def _declared_global(table: symtable.SymbolTable) -> set[str]:
    """The names a scope of ``table``, or of any scope within it, declares
    ``global``: names a function may rebind at the top of the file."""
    found = {one.get_name() for one in table.get_symbols() if one.is_declared_global()}
    for child in table.get_children():
        found |= _declared_global(child)
    return found


def _calls(node: ast.AST, *, into_loops: bool = False) -> list[ast.Call]:
    """The calls ``node`` makes, in source order, not reaching into a
    function or a class it defines, nor — unless ``into_loops`` — into a
    comprehension or a lambda."""
    found = []
    stack = [node]
    while stack:
        current = stack.pop()
        if isinstance(current, ast.Call):
            found.append(current)
        for child in ast.iter_child_nodes(current):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                continue
            if not into_loops and isinstance(child, (ast.ListComp, ast.SetComp, ast.DictComp,
                                                     ast.GeneratorExp, ast.Lambda)):
                continue
            stack.append(child)
    return sorted(found, key=lambda call: (call.lineno, call.col_offset))


def _loops_within(node: ast.AST) -> list[ast.expr]:
    """The comprehensions and lambdas directly within ``node``."""
    return [child for child in ast.walk(node)
            if isinstance(child, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp,
                                  ast.Lambda))]


def _bound(target: ast.expr) -> list[str]:
    if isinstance(target, ast.Name):
        return [target.id]
    if isinstance(target, (ast.Tuple, ast.List)):
        return [name for one in target.elts for name in _bound(one)]
    return []


def played_from(function: Callable[..., Any]) -> str | None:
    """The source a scenario's episodes are played from in its file: the
    lines that define ``function``, decorators and all, and after them each
    statement at the top of the file that binds a name it uses — a helper, a
    constant, an import — and each that binds a name those use in turn, in
    the order the file holds them, each once. A name is followed wherever it
    is used, so a local that shares a name with the file's own brings its
    statement in too. None where no file holds the function."""
    try:
        own = inspect.getsource(function)
        file = inspect.getsourcefile(function)
    except (OSError, TypeError):
        return None
    if file is None:
        return own
    text = Path(file).read_text(encoding="utf-8")
    lines = text.splitlines(keepends=True)
    binders: dict[str, list[ast.stmt]] = {}
    for statement in ast.parse(text, filename=file).body:
        if _first_line(statement) == function.__code__.co_firstlineno:
            continue
        for name in _binds(statement):
            binders.setdefault(name, []).append(statement)
    reached: dict[int, ast.stmt] = {}
    pending: list[ast.AST] = [ast.parse(textwrap.dedent(own))]
    while pending:
        used = {node.id for node in ast.walk(pending.pop()) if isinstance(node, ast.Name)}
        for name in sorted(used):
            for statement in binders.get(name, ()):
                if _first_line(statement) not in reached:
                    reached[_first_line(statement)] = statement
                    pending.append(statement)
    return own + "".join(
        "\n" + "".join(lines[first - 1:statement.end_lineno])
        for first, statement in sorted(reached.items()))


def _first_line(statement: ast.stmt) -> int:
    """A statement's first line, its decorators' included."""
    decorated = getattr(statement, "decorator_list", None) or ()
    return min([statement.lineno, *(one.lineno for one in decorated)])


def _binds(statement: ast.stmt) -> set[str]:
    """The names a statement at the top of a file binds there."""
    if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return {statement.name}
    if isinstance(statement, (ast.Import, ast.ImportFrom)):
        return {one.asname or one.name.split(".")[0] for one in statement.names}
    bound: set[str] = set()
    for node in ast.walk(statement):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            bound.add(node.id)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            bound.add(node.name)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            bound |= {one.asname or one.name.split(".")[0] for one in node.names}
    return bound
