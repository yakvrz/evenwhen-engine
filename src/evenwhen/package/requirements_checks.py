"""The checks of a package's requirements, as ``requirements.py`` or the
modules of ``requirements/`` declare them, and of the code of their
functions."""
from __future__ import annotations

import ast
from collections.abc import Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

from evenwhen.authoring.voice import VoiceEndpoint
from evenwhen.authoring.words import Requirement
from evenwhen.package.layout import REQUIREMENTS, declared, held, in_the_package
from evenwhen.package.loaded import Refused


def unread(sources: Mapping[str, Path]) -> list[str]:
    """Each name a function of the requirements files binds by ``=``, an
    annotated ``=`` or ``:=`` and nothing in that function reads, the
    functions inside it among what reads, and where it is bound. ``sources``
    are the requirements files, by their paths in the package. A value
    computed and never read is what is left of code that read it, as a
    condition dropped from a check; a name that starts with ``_`` says it
    is not read, and is never warned of, nor is a name a ``for`` binds,
    since a loop that only counts its occasions reads no item."""
    found = []
    for file, path in sources.items():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for function in ast.walk(tree):
            if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            shared = {name for node in ast.walk(function)
                      if isinstance(node, (ast.Global, ast.Nonlocal)) for name in node.names}
            read = {node.id for node in ast.walk(function)
                    if isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Store)}
            read |= {node.target.id for node in ast.walk(function)
                     if isinstance(node, ast.AugAssign) and isinstance(node.target, ast.Name)}
            bound: dict[str, int] = {}
            for node in _own(function):
                targets = (node.targets if isinstance(node, ast.Assign)
                           else [node.target] if isinstance(node, ast.NamedExpr)
                           or (isinstance(node, ast.AnnAssign) and node.value is not None)
                           else [])
                for target in targets:
                    if isinstance(target, ast.Name):
                        bound.setdefault(target.id, target.lineno)
            found += [f"{file}:{line}: {function.name} assigns `{name}` and never reads it. Code "
                      "that read it, such as a condition, may have been dropped"
                      for name, line in sorted(bound.items(), key=lambda one: one[1])
                      if name not in read and name not in shared and not name.startswith("_")]
    return found


def _own(function: ast.FunctionDef | ast.AsyncFunctionDef) -> list[ast.AST]:
    """The nodes of ``function``'s own code, not of a function or a class
    defined inside it."""
    held: list[ast.AST] = [*function.body]
    nodes: list[ast.AST] = []
    while held:
        node = held.pop()
        nodes.append(node)
        held += [one for one in ast.iter_child_nodes(node)
                 if not isinstance(one, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef,
                                         ast.Lambda))]
    return nodes


def requirements(modules: Sequence[Any], sectioned: bool,
                 directory: Path) -> tuple[Requirement, ...]:
    """Every requirement the package holds, in order: those
    ``requirements.py`` holds, in the order it holds them; or, where
    ``sectioned``, those each module of ``requirements/`` declares, in the
    order of the modules and then of their declarations, each with its
    module's name as its section. A requirement declared in
    ``requirements/__init__.py``, and two requirements of one name, are
    refused."""
    if not sectioned:
        return declared(modules[0], Requirement, "requirement")
    package, *sections = modules
    reasons = [f"{REQUIREMENTS}/__init__.py declares the rule {one.name}. Each rule is declared in "
               f"a module of {REQUIREMENTS}/, and the module's name is its section"
               for one in held(package, Requirement)
               if one.function.__module__ == package.__name__]
    if reasons:
        raise Refused(reasons)
    found = [replace(one, section=module.__name__.rpartition(".")[2])
             for module in sections for one in held(module, Requirement)
             if one.function.__module__ == module.__name__]
    where: dict[str, list[str]] = {}
    for one in found:
        where.setdefault(one.name, []).append(
            in_the_package(Path(one.function.__code__.co_filename), directory))
    twice = [f"{' and '.join(files)} each declare a rule named {name}. A rule's name "
             "identifies it in reports"
             for name, files in where.items() if len(files) > 1]
    if twice:
        raise Refused(twice)
    return tuple(found)


def unheard(requirements: Sequence[Requirement], speaks: VoiceEndpoint | None,
            directory: Path) -> list[str]:
    """Each requirement given ``RECORDING`` in a package with no voice
    endpoint, naming where it is declared: no episode of it has a
    recording."""
    if speaks is not None:
        return []
    return [f"{in_the_package(Path(one.function.__code__.co_filename), directory)}:"
            f"{one.function.__code__.co_firstlineno}: "
            f"the rule {one.name} is given RECORDING, but agent.py doesn't declare speaks = "
            "voice_endpoint(...), so no conversation in the package has a recording"
            for one in requirements if one.recording]
