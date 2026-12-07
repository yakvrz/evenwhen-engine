"""Every name imported from a module of the tree's package is imported from the module that
defines it.

``from evenwhen.x import name``, where ``x`` only imports ``name`` itself, works until ``x`` stops
needing it, and hides where ``name`` lives from whoever reads the import. A package's
``__init__`` is the exception: what it imports is what the package offers. The check covers
``src/`` and ``tests/``, function-local imports included.
"""
from __future__ import annotations

import ast
from collections.abc import Iterator
from pathlib import Path

from tree import PACKAGE, SRC

_TESTS = Path(__file__).resolve().parent

#: Fewer imports from the package than this, and the scan broke: a tripwire well under the real
#: count.
FEWEST_IMPORTS = 1000


def _bound(targets: ast.AST) -> Iterator[str]:
    """The names an assignment target, a ``for`` target or a ``with ... as`` binds."""
    for node in ast.walk(targets):
        if isinstance(node, ast.Name):
            yield node.id


def defined(tree: ast.Module) -> set[str]:
    """The names a module defines at its top level: its functions, classes and assignments,
    those inside a top-level ``if``, ``try``, ``with`` or ``for`` among them, and each name a
    function declares ``global``. What it imports is not among them."""
    names: set[str] = set()
    body: list[ast.stmt] = list(tree.body)
    while body:
        node = body.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                names.update(_bound(target))
        elif isinstance(node, (ast.AnnAssign, ast.AugAssign)):
            names.update(_bound(node.target))
        elif isinstance(node, (ast.For, ast.AsyncFor)):
            names.update(_bound(node.target))
            body += [*node.body, *node.orelse]
        elif isinstance(node, (ast.With, ast.AsyncWith)):
            names.update(name for item in node.items if item.optional_vars is not None
                         for name in _bound(item.optional_vars))
            body += node.body
        elif isinstance(node, ast.If):
            body += [*node.body, *node.orelse]
        elif isinstance(node, ast.Try):
            body += [*node.body, *node.orelse, *node.finalbody,
                     *(stmt for handler in node.handlers for stmt in handler.body)]
    names.update(name for node in ast.walk(tree) if isinstance(node, ast.Global)
                 for name in node.names)
    return names


def _modules() -> tuple[dict[str, set[str]], set[str]]:
    """Each module of the package by its dotted name, with the names it defines; and the
    packages, whose ``__init__`` may hand on what it imports."""
    modules: dict[str, set[str]] = {}
    packages: set[str] = set()
    for path in SRC.rglob("*.py"):
        parts = path.relative_to(SRC.parent).with_suffix("").parts
        name = ".".join(parts[:-1] if parts[-1] == "__init__" else parts)
        if parts[-1] == "__init__":
            packages.add(name)
        modules[name] = defined(ast.parse(path.read_text(encoding="utf-8")))
    return modules, packages


def indirect(source: str, modules: dict[str, set[str]], packages: set[str]) -> Iterator[tuple]:
    """Each ``(line, module, name)`` of ``source`` that imports ``name`` from a module of the
    package that doesn't define it, a package's ``__init__`` and a submodule aside; and, first,
    the number of imports from the package it read."""
    imports = [node for node in ast.walk(ast.parse(source))
               if isinstance(node, ast.ImportFrom) and node.level == 0
               and node.module in modules]
    yield len(imports)
    for node in imports:
        if node.module in packages:
            continue
        for alias in node.names:
            if (alias.name != "*" and alias.name not in modules[node.module]
                    and f"{node.module}.{alias.name}" not in modules):
                yield node.lineno, node.module, alias.name


def test_no_name_is_imported_through_a_module_that_does_not_define_it():
    modules, packages = _modules()
    assert PACKAGE in packages, "the package itself wasn't found: the scan broke"
    found: list[str] = []
    read = 0
    for path in sorted([*SRC.rglob("*.py"), *_TESTS.rglob("*.py")]):
        counted, *hits = indirect(path.read_text(encoding="utf-8"), modules, packages)
        read += counted
        found += [f"{path}:{line}: {module} doesn't define {name}" for line, module, name in hits]
    assert read > FEWEST_IMPORTS, f"only {read} imports from {PACKAGE} were read: the scan broke"
    assert not found, ("names imported from a module that only imports them; import each from "
                       "the module that defines it:\n  " + "\n  ".join(found))


def test_the_scan_sees_a_name_imported_through_another_module():
    """The check above passes on a tree with none, so it is shown to find one."""
    modules = {f"{PACKAGE}.a": {"made"}, f"{PACKAGE}.b": set(), PACKAGE: set()}
    source = (f"from {PACKAGE}.a import made\nfrom {PACKAGE}.b import made\n"
              f"def f():\n    from {PACKAGE}.b import made\n")
    counted, *hits = indirect(source, modules, {PACKAGE})
    assert counted == 3
    assert hits == [(2, f"{PACKAGE}.b", "made"), (4, f"{PACKAGE}.b", "made")]


def test_what_a_module_defines_leaves_out_what_it_imports():
    tree = ast.parse("import os\nfrom x import y\nA = 1\nif A:\n    B: int = 2\n"
                     "try:\n    C = 3\nexcept ImportError:\n    D = 4\n"
                     "def f():\n    global E\n    local = 5\nclass G:\n    inner = 6\n")
    assert defined(tree) == {"A", "B", "C", "D", "E", "f", "G"}
