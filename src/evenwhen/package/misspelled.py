"""The upper-case names a package's files bind that are close to a
declaration of another file, which the load warns of, since a misspelled
declaration is otherwise never read."""
from __future__ import annotations

import ast
import difflib
from collections.abc import Mapping, Sequence
from pathlib import Path

from evenwhen.package.layout import MODULES, REQUIREMENTS

#: The upper-case names each module declares, read by the load.
_DECLARATIONS = {"environment": ("RECORDS",),
                 "agent": ("TOOLS", "AGENT_NAME", "SIMULATED_USER_NAME", "AGENT_OPENS"),
                 "requirements": (), "scenarios": ("MANNERS",)}

#: How close a name must come to a declaration to be warned of as its
#: misspelling: the ratio :class:`difflib.SequenceMatcher` gives. At it, a
#: letter dropped or added is caught (``MANNER``, ``AGENT_OPEN``, ``TOOL``),
#: and an ordinary constant (``TOTALS``, ``LAST_NAMES``, ``OPENING``) is not.
_CLOSE = 0.8


def misspelled(directory: Path, sources: Mapping[str, Path]) -> list[str]:
    """Each upper-case name one of the package's files binds at module level
    that is no declaration of that file but is close to one of any file's,
    and which. ``sources`` are the requirements files, by their paths in the
    package. A name the file imports is not its own binding, and is never
    warned of."""
    declared = {name: module for module, names in _DECLARATIONS.items() for name in names}
    read = [(f"{module}.py", directory / f"{module}.py", _DECLARATIONS[module])
            for module in MODULES if module != REQUIREMENTS]
    read[2:2] = [(file, path, _DECLARATIONS[REQUIREMENTS]) for file, path in sources.items()]
    found = []
    for file, path, own in read:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for name in dict.fromkeys(_bound(tree.body)):
            if not name.isupper() or name in own:
                continue
            for close in difflib.get_close_matches(name, list(declared), n=1, cutoff=_CLOSE):
                found.append(f"`{name}` in {file} isn't declared in {file}. Did you mean "
                             f"`{close}`, which {declared[close]}.py declares?")
    return found


def _bound(body: Sequence[ast.stmt]) -> list[str]:
    """The names ``body`` assigns at its own level, in the order it assigns
    them, through the blocks of an ``if``, a ``try`` or a ``with``, never into
    a ``def`` or a ``class``."""
    names: list[str] = []
    for statement in body:
        if isinstance(statement, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            targets = (statement.targets if isinstance(statement, ast.Assign)
                       else [statement.target])
            names += [node.id for target in targets for node in ast.walk(target)
                      if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store)]
        elif isinstance(statement, (ast.If, ast.Try, ast.With)):
            for block in ("body", "orelse", "finalbody"):
                names += _bound(getattr(statement, block, ()))
            for handler in getattr(statement, "handlers", ()):
                names += _bound(handler.body)
    return names
