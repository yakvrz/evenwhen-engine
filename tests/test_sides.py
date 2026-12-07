"""Gate: every file the engine ships, each module and each data file pyproject.toml ships beside
them, is on exactly one side, the developer's install or Evenwhen's side, as
`src/evenwhen/sides.json` lists them, and the developer's side imports nothing from Evenwhen's.

The list is the one a build of the developer's install reads. Evenwhen's side holds every module
the other boundary gates put there: the judge in the engine's process and Evenwhen's tools
(`tests/test_judge_boundary.py`), the simulated user's implementation
(`tests/test_simulated_user_boundary.py`), and the service that answers the three interfaces'
calls. It also holds the lab's own skills for a coding agent, `skills/`, which name the lab's
commands and settings: the developer's install writes skills of its own. It holds the standards'
code: every module a published standard's code fingerprint covers but the one its values are
checked and its statements said with (:data:`SAYS_THE_STATEMENTS`), the catalog of them, their
patterns and how a rule is written out, since a package takes rules by name and their code runs
on Evenwhen's side. The developer's side holds every module that runs a package's code
(`tests/test_package_code_boundary.py`), since Evenwhen never runs it.
"""
from __future__ import annotations

import json
import tomllib

from test_judge_boundary import EVENWHENS_TOOLS, JUDGE_SIDE, imported
from test_package_code_boundary import PACKAGE_SIDE
from test_simulated_user_boundary import IMPLEMENTATION_SIDE
from tree import REPO, SRC

SIDES = SRC / "sides.json"

#: The service that answers each call of the simulated user, the judge and the estimate.
SERVICE = "evaluation/service.py"

#: The module of the standards the developer's side holds though their code fingerprint covers
#: it: what a rule's values are and how its statement is said with them, which a package's load
#: checks the values it sets against and says its statements with.
SAYS_THE_STATEMENTS = "standards/kinds.py"


def sides() -> tuple[list[str], list[str]]:
    """The developer's side and Evenwhen's, each file by its path under the source."""
    held = json.loads(SIDES.read_text(encoding="utf-8"))
    return held["developers_side"], held["evenwhens_side"]


def _modules() -> dict[str, str]:
    return {path.relative_to(SRC).as_posix(): path.read_text(encoding="utf-8")
            for path in sorted(SRC.rglob("*.py"))}


def _shipped() -> set[str]:
    """Each file the engine ships, by its path under the source: every module, and every data
    file pyproject.toml's package data names."""
    project = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))
    patterns = project["tool"]["setuptools"]["package-data"][SRC.name]
    data = {path.relative_to(SRC).as_posix() for pattern in patterns
            for path in SRC.glob(pattern) if path.is_file()}
    return set(_modules()) | data


def placed(files: set[str], developers: list[str], evenwhens: list[str]) -> list[str]:
    """What is wrong with where the files are placed: each file on neither side or on both,
    each listed twice on one side, and each listed that is not there."""
    wrong = [f"{one} is on neither side" for one in sorted(files - {*developers, *evenwhens})]
    wrong += [f"{one} is on both sides" for one in sorted(set(developers) & set(evenwhens))]
    for listed in (developers, evenwhens):
        wrong += [f"{one} is listed twice" for one in sorted({one for one in listed
                                                              if listed.count(one) > 1})]
    wrong += [f"{one} is listed but not there"
              for one in sorted({*developers, *evenwhens} - files)]
    return wrong


def crossings(modules: dict[str, str], developers: list[str],
              evenwhens: list[str]) -> set[tuple[str, str]]:
    """Each import of a module of Evenwhen's side by one of the developer's, by the two."""
    theirs = set(evenwhens)
    return {(one, path) for one in developers if one in modules
            for path in imported(modules[one]) if path in theirs}


def test_every_file_shipped_is_on_exactly_one_side():
    developers, evenwhens = sides()
    wrong = placed(_shipped(), developers, evenwhens)
    assert not wrong, "\n".join(wrong)


def test_each_side_holds_what_the_boundary_gates_place_there():
    developers, evenwhens = sides()
    evenwhens_by_the_gates = {*JUDGE_SIDE, *EVENWHENS_TOOLS, *IMPLEMENTATION_SIDE, SERVICE}
    assert sorted(evenwhens_by_the_gates - set(evenwhens)) == []
    runs_a_packages_code = {one for one in _modules() for entry in PACKAGE_SIDE
                            if one == entry or (entry.endswith("/") and one.startswith(entry))}
    assert sorted(runs_a_packages_code - set(developers)) == []


def test_the_standards_code_is_on_evenwhens_side():
    from evenwhen.standards.catalog import STANDARDS

    _developers, evenwhens = sides()
    covered = {name for one in STANDARDS for name in one.code}
    code = {f"{name.removeprefix(f'{SRC.name}.').replace('.', '/')}.py" for name in covered}
    code |= {"standards/catalog.py", "standards/patterns.py", "standards/copying.py"}
    assert sorted(code - {SAYS_THE_STATEMENTS} - set(evenwhens)) == []


def test_the_developers_side_imports_nothing_from_evenwhens():
    developers, evenwhens = sides()
    found = sorted(crossings(_modules(), developers, evenwhens))
    assert not found, f"the developer's side imports Evenwhen's: {found}"


def test_the_checks_find_a_module_placed_wrong_and_an_import_across():
    modules = {"jobs/play.py": "from evenwhen.evaluation.page import SYSTEM\n",
               "evaluation/page.py": "", "core/data.py": ""}
    assert placed(set(modules), ["jobs/play.py", "evaluation/page.py", "gone.py"],
                  ["evaluation/page.py"]) == [
        "core/data.py is on neither side", "evaluation/page.py is on both sides",
        "gone.py is listed but not there"]
    assert crossings(modules, ["jobs/play.py", "core/data.py"], ["evaluation/page.py"]) == {
        ("jobs/play.py", "evaluation/page.py")}
