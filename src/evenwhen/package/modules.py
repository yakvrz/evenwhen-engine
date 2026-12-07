"""A package's own Python modules, imported from its directory.

A package's own modules are its ``.py`` files and the modules of each
subdirectory holding one, with or without an ``__init__.py``; a subdirectory
without one whose name is a module's outside the package, such as
``logging``, is not the package's, since an import of that name reaches the
other module (:func:`own_roots`). The import
path is the package's, for the import only. An import a package's own module
writes resolves to the file beside it, whatever directory the command was
typed in; the entry is removed afterwards, and so is every module of the
package's own, so a second package loaded in the same process never sees the
first's. What a module defines stays usable after: a function keeps the
globals it was defined with.

So a package's own module is imported as the package loads, and never after:
an import of one inside a function would run when the function is called,
with the package's directory off the import path, and fail there or find
another module of that name. :func:`imported_when_called` names each such
import, and the load refuses it.

Every module is compiled from its source. Timestamp and size bytecode
validation can miss a same-size edit within a second, and a package is
loaded as it stands on disk.
"""
from __future__ import annotations

import ast
import importlib
import importlib.abc
import importlib.machinery
import inspect
import os
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any


def import_modules(directory: Path, names: Sequence[str]) -> tuple[list[Any], tuple[Path, ...]]:
    """Import ``names`` from ``directory``, in that order and in one import,
    so a later module that imports an earlier one finds it rather than
    executing it a second time. Returns the modules and the file of every
    module of the package's own the import read."""

    class SourceLoader(importlib.machinery.SourceFileLoader):
        def get_code(self, fullname):
            return self.source_to_code(self.get_data(self.path), self.path)

    class PackageFinder(importlib.abc.MetaPathFinder):
        def find_spec(self, fullname, path=None, target=None):
            spec = importlib.machinery.PathFinder.find_spec(fullname, path or [str(directory)])
            if (spec and spec.origin and Path(spec.origin).is_relative_to(directory)
                    and isinstance(spec.loader, importlib.machinery.SourceFileLoader)):
                spec.loader = SourceLoader(fullname, spec.origin)
                return spec
            return None

    entry = str(directory)
    roots = own_roots(directory)

    def local_name(name: str) -> bool:
        return name.split(".", 1)[0] in roots

    sys.path.insert(0, entry)
    saved = {name: sys.modules.pop(name) for name in list(sys.modules) if local_name(name)}
    finder = PackageFinder()
    sys.meta_path.insert(0, finder)
    try:
        modules = [importlib.import_module(name) for name in names]
        imported = tuple(sorted({Path(module.__file__) for name, module in sys.modules.items()
                                 if local_name(name) and getattr(module, "__file__", None)
                                 and Path(module.__file__).is_relative_to(directory)}))
        return modules, imported
    finally:
        sys.meta_path.remove(finder)
        for name in list(sys.modules):
            if local_name(name):
                sys.modules.pop(name, None)
        sys.modules.update(saved)
        try:
            sys.path.remove(entry)
        except ValueError:  # pragma: no cover - another loader already removed it
            pass


def own_roots(directory: Path) -> set[str]:
    """The top-level names a package's own modules are imported under: each
    ``.py`` file's stem, each subdirectory with an ``__init__.py``, and each
    other subdirectory that holds a ``.py`` file at any depth, unless its name
    is a module's outside the package — the standard library's, or one
    another entry of the import path finds — which an import of that name
    reaches instead."""
    roots = {path.stem for path in directory.glob("*.py")}
    elsewhere = [entry for entry in sys.path if Path(entry or ".").resolve() != directory]
    for path in directory.iterdir():
        if not path.is_dir() or not path.name.isidentifier():
            continue
        if (path / "__init__.py").is_file():
            roots.add(path.name)
        elif (path.name not in sys.stdlib_module_names
              and not _found_outside(path.name, elsewhere) and _holds_a_module(path)):
            roots.add(path.name)
    return roots


def _found_outside(name: str, entries: Sequence[str]) -> bool:
    """Whether ``entries`` of the import path hold a module ``name`` that is
    not a namespace package, which a directory of that name joins."""
    spec = importlib.machinery.PathFinder.find_spec(name, list(entries))
    return spec is not None and spec.origin is not None


def _holds_a_module(directory: Path) -> bool:
    """Whether ``directory`` holds a ``.py`` file an import can name, at any
    depth, through directories whose names an import can spell."""
    for _root, inner, files in os.walk(directory):
        if any(file.endswith(".py") and file[:-3].isidentifier() for file in files):
            return True
        inner[:] = [one for one in inner if one.isidentifier()]
    return False


def imported_when_called(directory: Path, files: Sequence[Path]) -> list[str]:
    """Each import of a package's own module that a function of ``files``
    makes, by its file and line: an absolute import whose top-level name is
    one of :func:`own_roots`, or any relative import. An import under ``if
    TYPE_CHECKING:`` never runs, and is not among them."""
    roots = own_roots(directory)
    found: dict[tuple[str, int], str] = {}
    for file in files:
        tree = ast.parse(file.read_text(encoding="utf-8"), str(file))
        for function in ast.walk(tree):
            if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for node in _run_when_called(function):
                if isinstance(node, ast.Import):
                    named = [one.name for one in node.names]
                elif isinstance(node, ast.ImportFrom):
                    named = ["." * node.level + (node.module or "")]
                else:
                    continue
                for name in named:
                    if name.startswith(".") or name.split(".", 1)[0] in roots:
                        found.setdefault((file.relative_to(directory).as_posix(), node.lineno),
                                         name)
    return [f"{where}:{line}: imports {name}, the package's own module, inside a function. The "
            "package's own modules are imported as it loads and never after, so import it at the "
            "top of the file" for (where, line), name in sorted(found.items())]


def _run_when_called(function: ast.AST) -> list[ast.AST]:
    """The nodes within ``function``, but the body of each ``if
    TYPE_CHECKING:`` or ``if typing.TYPE_CHECKING:``."""
    found: list[ast.AST] = []
    held = list(ast.iter_child_nodes(function))
    while held:
        node = held.pop()
        if isinstance(node, ast.If) and _type_checking(node.test):
            held += node.orelse
            continue
        found.append(node)
        held += ast.iter_child_nodes(node)
    return found


def _type_checking(test: ast.expr) -> bool:
    return ((isinstance(test, ast.Name) and test.id == "TYPE_CHECKING")
            or (isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING"
                and isinstance(test.value, ast.Name) and test.value.id == "typing"))


def takes(function: Callable[..., Any], count: int) -> bool:
    """Whether ``function`` can be called with ``count`` arguments."""
    try:
        inspect.signature(function).bind(*[None] * count)
    except (TypeError, ValueError):
        return False
    return True
