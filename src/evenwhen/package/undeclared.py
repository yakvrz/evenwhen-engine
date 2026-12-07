"""The texts a package's source uses as a field, an argument or a tool name
that ``RECORDS`` and ``TOOLS`` do not declare: shown as warnings, found in
the source wherever the text sits, reached by the dry run or not.

A text is warned of only where it is plainly used as one of those names:

- a key subscripting what the language gives — ``records(...)``, anything
  read from it, and a call's ``arguments`` or ``result`` — where no schema
  the value may have declares the field;
- a text compared with a call's ``name``, where ``TOOLS`` declares no tool
  of that name;
- a text passed to a helper whose parameter is compared with a call's
  ``name``, where ``TOOLS`` declares no tool of that name.

What a value is, is followed within one function: what ``records(...)``
gives, a field read from it, an item of a list iterated in a ``for`` or a
comprehension, a list a comprehension makes of them, and a name bound to one
of these. A call is what iterating a ``.calls`` gives. A value that could be
anything, and a text that could be ordinary text, stay silent. An object
schema that declares its ``properties`` declares every field it has, unless
it allows ``additionalProperties``.
"""
from __future__ import annotations

import ast
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any

#: The modules the words are imported from.
_MODULES = ("evenwhen.authoring", "evenwhen.authoring.words")

#: What stands for a value whose schema could be anything.
_OPEN: Any = None


def undeclared(directory: Path, paths: Sequence[Path], tools: Mapping[str, Mapping[str, Any]],
               records: Mapping[str, Any]) -> list[str]:
    """Each place in ``paths``, the files of the package in ``directory``,
    where a text is used as a field, an argument or a tool name that
    ``records`` (``RECORDS``) and ``tools`` (``TOOLS``) do not declare, as
    ``<file>:<line>: <what>``, the file by its path in the package."""
    found: list[str] = []
    for path in paths:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        reader = _Reader(tree, tools, records)
        found += [f"{path.relative_to(directory).as_posix()}:{line}: {what}"
                  for line, what in reader.found()]
    return found


class _Reader:
    """One module read for the names it uses."""

    def __init__(self, tree: ast.Module, tools: Mapping[str, Mapping[str, Any]],
                 records: Mapping[str, Any]) -> None:
        self.tree = tree
        self.tools = tools
        self.records = records
        self.words, self.modules = _imported(tree)
        #: Module-level names bound to a tuple, list or set of texts.
        self.constants = _constants(tree)
        #: For each module-level helper, the places of its parameters it
        #: compares with a call's name.
        self.helpers: dict[str, tuple[str, ...]] = {}

    def found(self) -> list[tuple[int, str]]:
        functions = [node for node in ast.walk(self.tree)
                     if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))]
        for function in functions:
            compared = _Scope(self, function).parameters_compared_with_a_name()
            if compared and function in self.tree.body:
                self.helpers[function.name] = compared
        seen: list[tuple[int, str]] = []
        for scope in [self.tree, *functions]:
            for one in _Scope(self, scope).warnings():
                if one not in seen:
                    seen.append(one)
        return sorted(seen)

    def is_records(self, node: ast.AST) -> bool:
        """Whether ``node`` calls ``records``."""
        if not isinstance(node, ast.Call):
            return False
        called = node.func
        if isinstance(called, ast.Name):
            return called.id in self.words
        return (isinstance(called, ast.Attribute) and called.attr == "records"
                and _dotted(called.value) in self.modules)

    def called_schemas(self, part: str) -> list[Any]:
        """Every tool's ``arguments`` or ``result`` schema."""
        return [tool.get(part) for tool in self.tools.values()]


#: What opens a scope of its own, and a comprehension, which opens one inside
#: the scope it stands in.
_SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)
_COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)


class _Scope:
    """One function, the module or a comprehension, and what each of its
    names holds; a comprehension reads the names of the scope it stands in."""

    def __init__(self, reader: _Reader, scope: ast.AST,
                 outer: _Scope | None = None) -> None:
        self.reader = reader
        self.scope = scope
        self.outer = outer
        #: For each name, the schemas its value may have, or ``_OPEN``.
        self.shapes: dict[str, Any] = {}
        #: The names that hold a call.
        self.calls: set[str] = set()
        self._bind()

    def _statements(self) -> Iterator[ast.AST]:
        """Every node of the scope, and none of a scope inside it; a
        comprehension inside it is given whole."""
        held = list(ast.iter_child_nodes(self.scope))
        while held:
            node = held.pop(0)
            if isinstance(node, _SCOPES):
                continue
            yield node
            if not isinstance(node, _COMPREHENSIONS):
                held.extend(ast.iter_child_nodes(node))

    def _inner(self, comprehension: ast.AST) -> _Scope:
        return _Scope(self.reader, comprehension, outer=self)

    def _holds_a_call(self, name: str) -> bool:
        if name in self.shapes:
            return name in self.calls
        return self.outer is not None and self.outer._holds_a_call(name)

    def _bound_here(self, name: str) -> bool:
        return name in self.shapes or (self.outer is not None and self.outer._bound_here(name))

    def _bind(self) -> None:
        """What each name holds: a name bound more than once holds every value
        it is bound to, and a name bound to what could be anything could be
        anything."""
        bindings: dict[str, list[Any]] = {}
        for _round in range(3):
            bindings.clear()
            self.calls = set()
            for node in self._statements():
                for target, shape, a_call in self._bound(node):
                    bindings.setdefault(target, []).append(shape)
                    if a_call:
                        self.calls.add(target)
            self.shapes = {name: (_OPEN if any(one is _OPEN for one in held)
                                  else [schema for one in held for schema in one])
                           for name, held in bindings.items()}

    def _bound(self, node: ast.AST) -> Iterator[tuple[str, Any, bool]]:
        """Each name ``node`` binds, what it holds, and whether it is a call."""
        if isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)):
            if isinstance(node.target, ast.Name):
                yield (node.target.id, _items(self.shape(node.iter)),
                       _an_attribute(node.iter, "calls"))
            else:
                for name in _names(node.target):
                    yield name, _OPEN, False
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    yield target.id, self.shape(node.value), False
                else:
                    for name in _names(target):
                        yield name, _OPEN, False
        elif isinstance(node, (ast.AnnAssign, ast.AugAssign, ast.NamedExpr)):
            if isinstance(node.target, ast.Name):
                value = getattr(node, "value", None)
                yield (node.target.id, self.shape(value) if value is not None
                       and not isinstance(node, ast.AugAssign) else _OPEN, False)
        elif isinstance(node, (ast.With, ast.AsyncWith)):
            for item in node.items:
                for name in _names(item.optional_vars) if item.optional_vars else ():
                    yield name, _OPEN, False
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                yield (alias.asname or alias.name).split(".")[0], _OPEN, False
        elif isinstance(node, ast.arguments):
            for argument in [*node.posonlyargs, *node.args, *node.kwonlyargs,
                             *([node.vararg] if node.vararg else []),
                             *([node.kwarg] if node.kwarg else [])]:
                yield argument.arg, _OPEN, False
        elif isinstance(node, ast.ExceptHandler) and node.name:
            yield node.name, _OPEN, False

    def shape(self, node: ast.AST | None) -> Any:
        """The schemas the value of ``node`` may have, or ``_OPEN``."""
        if node is None:
            return _OPEN
        if self.reader.is_records(node):
            return [self.reader.records]
        if isinstance(node, ast.Attribute) and node.attr in ("arguments", "result"):
            return self.reader.called_schemas(node.attr)
        if isinstance(node, ast.Name):
            if node.id in self.shapes:
                return self.shapes[node.id]
            return self.outer.shape(node) if self.outer is not None else _OPEN
        if isinstance(node, ast.Subscript) and a_text(node.slice) is not None:
            return _fields(self.shape(node.value), a_text(node.slice))
        if isinstance(node, (ast.ListComp, ast.GeneratorExp)):
            elt = self._inner(node).shape(node.elt)
            return _OPEN if elt is _OPEN else [{"type": "array", "items": one} for one in elt]
        return _OPEN

    def warnings(self) -> Iterator[tuple[int, str]]:
        for node in self._statements():
            if isinstance(node, ast.Subscript) and a_text(node.slice) is not None:
                yield from self._field(node)
            elif isinstance(node, ast.Compare):
                for text in self._compared_with_a_name(node):
                    yield from self._tool(text)
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                yield from self._passed_to_a_helper(node)
            if isinstance(node, _COMPREHENSIONS):
                yield from self._inner(node).warnings()

    def _field(self, node: ast.Subscript) -> Iterator[tuple[int, str]]:
        text = a_text(node.slice)
        held = self.shape(node.value)
        if held is _OPEN or _fields(held, text) is _OPEN or _fields(held, text):
            return
        if not any(_declares_fields(one) for one in held):
            return
        if isinstance(node.value, ast.Attribute) and node.value.attr in ("arguments", "result"):
            what = "an argument" if node.value.attr == "arguments" else "a field of a result"
            yield node.slice.lineno, (f"{text!r} is read as {what} of a call, but no tool in TOOLS "
                                      "declares one with that name")
        else:
            yield node.slice.lineno, (f"{text!r} is read as a field of the records, but RECORDS "
                                      "declares no field with that name there")

    def _compared_with_a_name(self, node: ast.Compare) -> Iterator[ast.Constant]:
        """The texts ``node`` compares with a call's name: an equality with a
        text, and a membership in a written or module-level list of texts."""
        sides = [node.left, *node.comparators]
        for at, operator in enumerate(node.ops):
            left, right = sides[at], sides[at + 1]
            for named, other in ((left, right), (right, left)):
                if not self._a_calls_name(named):
                    continue
                if isinstance(operator, (ast.Eq, ast.NotEq)) and a_text(other) is not None:
                    yield other
                elif isinstance(operator, (ast.In, ast.NotIn)) and named is left:
                    yield from self._texts_in(other)

    def _texts_in(self, node: ast.AST) -> Iterator[ast.Constant]:
        if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
            yield from (one for one in node.elts if a_text(one) is not None)
        elif isinstance(node, ast.Name) and not self._bound_here(node.id):
            yield from self.reader.constants.get(node.id, ())

    def _a_calls_name(self, node: ast.AST) -> bool:
        return (isinstance(node, ast.Attribute) and node.attr == "name"
                and isinstance(node.value, ast.Name) and self._holds_a_call(node.value.id))

    def _tool(self, text: ast.Constant) -> Iterator[tuple[int, str]]:
        if text.value not in self.reader.tools:
            yield text.lineno, (f"{text.value!r} is compared with a call's name, but TOOLS "
                                "declares no tool with that name")

    def _passed_to_a_helper(self, node: ast.Call) -> Iterator[tuple[int, str]]:
        compared = self.reader.helpers.get(node.func.id)
        if not compared or self._bound_here(node.func.id):
            return
        helper = next(one for one in self.reader.tree.body
                      if isinstance(one, (ast.FunctionDef, ast.AsyncFunctionDef))
                      and one.name == node.func.id)
        named = [argument.arg for argument in [*helper.args.posonlyargs, *helper.args.args]]
        given = {**dict(zip(named, node.args, strict=False)),
                 **{one.arg: one.value for one in node.keywords if one.arg}}
        for parameter in compared:
            text = given.get(parameter)
            if text is not None and a_text(text) is not None \
                    and text.value not in self.reader.tools:
                yield text.lineno, (f"{text.value!r} is passed to {node.func.id}, which compares "
                                    "it with a call's name, but TOOLS declares no tool with that "
                                    "name")

    def parameters_compared_with_a_name(self) -> tuple[str, ...]:
        """The parameters of this function it compares with a call's name."""
        arguments = getattr(self.scope, "args", None)
        if arguments is None:
            return ()
        parameters = {one.arg for one in [*arguments.posonlyargs, *arguments.args,
                                          *arguments.kwonlyargs]}
        return tuple(sorted({name for name in self._names_compared_with_a_name()
                             if name in parameters}))

    def _names_compared_with_a_name(self) -> Iterator[str]:
        for node in self._statements():
            if isinstance(node, _COMPREHENSIONS):
                yield from self._inner(node)._names_compared_with_a_name()
            if not isinstance(node, ast.Compare):
                continue
            sides = [node.left, *node.comparators]
            for at, operator in enumerate(node.ops):
                if not isinstance(operator, (ast.Eq, ast.NotEq)):
                    continue
                for named, other in ((sides[at], sides[at + 1]), (sides[at + 1], sides[at])):
                    if self._a_calls_name(named) and isinstance(other, ast.Name):
                        yield other.id


def _items(shape: Any) -> Any:
    """What iterating a value of ``shape`` gives: the items of each list."""
    if shape is _OPEN:
        return _OPEN
    items = []
    for schema in shape:
        if not isinstance(schema, Mapping):
            return _OPEN
        if "items" in schema or "array" in _kinds(schema):
            if not isinstance(schema.get("items"), Mapping):
                return _OPEN
            items.append(schema["items"])
    return items


def _fields(shape: Any, name: str) -> Any:
    """What the field ``name`` of a value of ``shape`` holds: an empty list
    where no schema declares it, ``_OPEN`` where one could hold anything."""
    if shape is _OPEN:
        return _OPEN
    held = []
    for schema in shape:
        if not isinstance(schema, Mapping):
            return _OPEN
        for branch in _branches(schema):
            if not _declares_fields(branch):
                if "object" in _kinds(branch) or not _kinds(branch):
                    return _OPEN
                continue
            if name in branch["properties"]:
                held.append(branch["properties"][name])
            elif branch.get("additionalProperties") not in (None, False):
                return _OPEN
    return held


def _branches(schema: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    held = [one for word in ("anyOf", "oneOf") for one in schema.get(word) or ()
            if isinstance(one, Mapping)]
    return held or [schema]


def _declares_fields(schema: Any) -> bool:
    return isinstance(schema, Mapping) and isinstance(schema.get("properties"), Mapping)


def _kinds(schema: Mapping[str, Any]) -> list[str]:
    declared = schema.get("type")
    return [declared] if isinstance(declared, str) else list(declared or ())


def a_text(node: ast.AST) -> str | None:
    """The text a node writes, where it is a string constant."""
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) \
        else None


def _an_attribute(node: ast.AST, name: str) -> bool:
    return isinstance(node, ast.Attribute) and node.attr == name


def _names(target: ast.AST) -> Iterator[str]:
    for node in ast.walk(target):
        if isinstance(node, ast.Name):
            yield node.id


def _imported(tree: ast.Module) -> tuple[set[str], set[str]]:
    """The names ``records`` is imported as, and the names its module is."""
    words: set[str] = set()
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module in _MODULES:
            words |= {alias.asname or alias.name for alias in node.names
                      if alias.name == "records"}
        elif isinstance(node, ast.ImportFrom) and node.module == "evenwhen":
            modules |= {alias.asname or alias.name for alias in node.names
                        if alias.name == "authoring"}
        elif isinstance(node, ast.Import):
            modules |= {alias.asname or alias.name for alias in node.names
                        if alias.name in _MODULES}
    return words, modules


def _constants(tree: ast.Module) -> dict[str, tuple[ast.Constant, ...]]:
    """Each module-level name bound once to a tuple, list or set of texts."""
    bound: dict[str, list[ast.AST]] = {}
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                for name in _names(target):
                    bound.setdefault(name, []).append(
                        node.value if isinstance(target, ast.Name) else target)
    return {name: tuple(values[0].elts) for name, values in bound.items()
            if len(values) == 1 and isinstance(values[0], (ast.Tuple, ast.List, ast.Set))
            and values[0].elts and all(a_text(one) is not None for one in values[0].elts)}


def _dotted(node: ast.AST) -> str:
    """A name, or a dotted chain of names, as it is spelled."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return f"{_dotted(node.value)}.{node.attr}"
    return ""
