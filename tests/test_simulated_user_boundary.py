"""Gate: the play loop reaches the simulated user of a chat conversation only through its
interface (`episodes/simulated_user.py`).

The modules that implement it, its prompts among them, are :data:`IMPLEMENTATION_SIDE`. No
other module imports one, apart from those in :data:`MAY_IMPORT_IT`, each with why. The scan
reads each module's syntax tree for ``import evenwhen...`` and ``from evenwhen... import ...``,
wherever in the module they are.
"""
from __future__ import annotations

import ast

from tree import PACKAGE, SRC

#: The modules that implement the simulated user, by their path under the source, each with
#: what it holds.
IMPLEMENTATION_SIDE: dict[str, str] = {
    "episodes/model_simulated_user.py": "the simulated user played by a model, and its call log",
    "episodes/model_prompt.py": "the simulated user's prompts, on chat and on a call",
}

#: The other modules that import one of :data:`IMPLEMENTATION_SIDE`, by their path under the
#: source, each with why.
MAY_IMPORT_IT: dict[str, str] = {
    "jobs/in_process.py": "builds the simulated user a run plays with in the engine's process",
    "episodes/call_in_process.py": "tells a call's simulated caller its instructions",
}


def _relative(name: str) -> str | None:
    """The path under the source of the module named ``name``, None where it is not one."""
    parts = name.split(".")
    if parts[0] != PACKAGE:
        return None
    path = "/".join(parts[1:])
    return f"{path}.py" if (SRC / f"{path}.py").is_file() else None


def imported(source: str) -> list[str]:
    """The modules of the engine that ``source`` imports, by their path under the source."""
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found += [one for alias in node.names if (one := _relative(alias.name))]
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            named = [_relative(f"{node.module}.{alias.name}") for alias in node.names]
            found += [one for one in named if one] or \
                [one for one in [_relative(node.module)] if one]
    return found


def reaching(relative: str, source: str) -> list[str]:
    """The modules of :data:`IMPLEMENTATION_SIDE` the module at ``relative`` imports where it may
    not."""
    if relative in IMPLEMENTATION_SIDE or relative in MAY_IMPORT_IT:
        return []
    return sorted(set(imported(source)) & set(IMPLEMENTATION_SIDE))


def _modules() -> list[tuple[str, str]]:
    return [(path.relative_to(SRC).as_posix(), path.read_text(encoding="utf-8"))
            for path in sorted(SRC.rglob("*.py"))]


def test_only_the_modules_listed_import_the_simulated_users_implementation():
    found = {relative: places for relative, source in _modules()
             if (places := reaching(relative, source))}
    assert not found, ("these modules import the simulated user's implementation, which the "
                       f"play loop reaches only through its interface: {found}")


def test_every_module_listed_is_there_and_every_one_allowed_imports_it():
    held = dict(_modules())
    assert set(IMPLEMENTATION_SIDE) <= set(held)
    unused = sorted(relative for relative in MAY_IMPORT_IT
                    if not set(imported(held[relative])) & set(IMPLEMENTATION_SIDE))
    assert not unused, f"listed as importing the implementation, but import none of it: {unused}"


def test_the_scan_finds_each_way_of_importing_the_implementation():
    offender = '''
import evenwhen.episodes.model_prompt
from evenwhen.episodes import model_simulated_user
from evenwhen.episodes.shown_brief import render_brief


def later():
    from evenwhen.episodes.model_prompt import system_message
'''
    assert reaching("episodes/one_episode.py", offender) == [
        "episodes/model_prompt.py", "episodes/model_simulated_user.py"]
    assert imported(offender).count("episodes/model_prompt.py") == 2
    clean = "from evenwhen.episodes.simulated_user import Asked\nimport evenwhen.episodes\n"
    assert reaching("episodes/one_episode.py", clean) == []
