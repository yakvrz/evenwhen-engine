"""A rule of a standard written out as one of a package's own rules: what the copy holds, and
how its import lines are written into a requirements file."""
from __future__ import annotations

import sys
from dataclasses import dataclass, field

#: How long a line of a copy is, at most, where its text can be split.
WIDTH = 99


class NotCopied(Exception):
    """Why a rule can't be written out as a package's own: a name its code
    reaches that a package can't import."""


@dataclass
class Copied:
    """A rule written out: its ``name``; what its code imports, ``imports``,
    each ``(module, name)``, the name None for ``import module``; the helpers
    it calls, ``helpers``, each ``(name, source)``, in the order they are
    written; and ``rule``, the decorated ``def``, with the line above it that
    says where it was copied from."""

    name: str
    imports: set[tuple[str, str | None]] = field(default_factory=set)
    helpers: list[tuple[str, str]] = field(default_factory=list)
    rule: str = ""


def imports_written(imports: set[tuple[str, str | None]]) -> list[str]:
    """``imports`` as a module's import lines: Python's own first, then the
    words', each module's names on one line, sorted as ruff sorts them."""
    by_module: dict[str, set[str]] = {}
    plain = sorted(module for module, name in imports if name is None)
    for module, name in imports:
        if name is not None:
            by_module.setdefault(module, set()).add(name)
    own = [module for module in by_module if module.split(".")[0] in sys.stdlib_module_names]
    stdlib = [*(f"import {module}" for module in plain),
              *(from_import(module, by_module[module]) for module in sorted(own))]
    ours = [from_import(module, by_module[module]) for module in sorted(by_module)
            if module not in own]
    return [*stdlib, *([""] if stdlib and ours else []), *ours]


def from_import(module: str, names: set[str]) -> str:
    """``from module import ...``, its names sorted constants first, then
    classes, then the rest, as ruff sorts them, on lines of at most
    :data:`WIDTH` characters."""
    ordered = sorted(names, key=lambda one: (0 if one.isupper() else 1 if one[:1].isupper()
                                             else 2, one))
    line = f"from {module} import {', '.join(ordered)}"
    if len(line) <= WIDTH:
        return line
    return f"from {module} import (\n" + "".join(f"    {one},\n" for one in ordered) + ")"
