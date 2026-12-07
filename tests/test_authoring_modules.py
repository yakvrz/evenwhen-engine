"""The commands that write and check a package load only the modules of the authoring wheel
(``MODULES`` in ``scripts/build-authoring-wheel.py``): each of ``init``, ``validate`` and
``tools``, run in a fresh interpreter through the command line's entry point, loads no module
off the list, and none that plays a conversation, judges, estimates or holds the judge's or the
simulated user's prompt text; and the list holds none of those, nor any of the standards' code,
which runs on Evenwhen's side."""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tree import REPO, SRC

_BUILD = importlib.util.spec_from_file_location(
    "build_authoring_wheel", REPO / "scripts" / "build-authoring-wheel.py")
_BUILT = importlib.util.module_from_spec(_BUILD)
_BUILD.loader.exec_module(_BUILT)
LISTED = frozenset(_BUILT.MODULES)
#: What the authoring wheel never holds: playing, judging, estimating, the prompt texts and the
#: standards' code.
NEVER = ("evenwhen.episodes", "evenwhen.evaluation", "evenwhen.estimates",
         "evenwhen.core.judge_protocol", "evenwhen.episodes.model_prompt",
         "evenwhen.standards.standard", "evenwhen.standards.catalog")
#: The jobs the commands that write and check a package call.
JOBS = frozenset({"evenwhen.jobs", "evenwhen.jobs.validate"})
#: Runs a command through the entry point's ``main`` and prints the Evenwhen modules loaded.
_LOADED = ("import json, sys\n"
           "from evenwhen.cli.main import main\n"
           "code = main(sys.argv[1:])\n"
           "print(json.dumps({'code': code, 'modules': sorted(m for m in sys.modules "
           "if m.split('.')[0] == 'evenwhen')}))\n")
#: A tool declared as a function-calling schema, for ``tools --import``.
TOOL = [{"name": "look_up_order", "description": "Look an order up by its number.",
         "parameters": {"type": "object", "properties": {"order": {"type": "string"}}},
         "result": {"type": "object"}}]


def _never(module: str) -> bool:
    return any(module == one or module.startswith(f"{one}.") for one in NEVER)


def _loaded(where: Path, *argv: str, **environment: str) -> list[str]:
    ran = subprocess.run([sys.executable, "-c", _LOADED, *argv], cwd=where, capture_output=True,
                         text=True, timeout=120,
                         env={**os.environ, "PYTHONPATH": str(SRC.parent), **environment})
    found = json.loads(ran.stdout.splitlines()[-1])
    assert found["code"] in (0, None), ran.stdout + ran.stderr
    return found["modules"]


@pytest.fixture(scope="module")
def loaded(tmp_path_factory) -> dict[str, list[str]]:
    """The modules each command loads, by the command as run."""
    where = tmp_path_factory.mktemp("authoring")
    (where / "tools.json").write_text(json.dumps(TOOL), encoding="utf-8")
    commands = [("init", "desk"), ("init", "voice_desk", "--voice"),
                ("init", "shop", "--kit", "retail"),
                ("validate", "--package", "desk"),
                ("validate", "--package", "voice_desk", "--json"),
                ("tools", "--package", "desk", "--import", "tools.json")]
    found = {" ".join(argv): _loaded(where, *argv) for argv in commands}
    found["validate, its code in a child process"] = _loaded(
        where, "validate", "--package", "desk", EVENWHEN_PACKAGE_PROCESS="child_process")
    return found


def test_the_list_holds_no_module_that_plays_judges_estimates_or_prompts():
    assert not sorted(one for one in LISTED if _never(one))
    assert {one for one in LISTED if one.startswith("evenwhen.jobs")} <= JOBS
    missing = [one for one in LISTED
               if not (SRC / Path(*one.split(".")[1:])).with_suffix(".py").is_file()
               and not (SRC / Path(*one.split(".")[1:]) / "__init__.py").is_file()]
    assert not missing, missing


def test_each_command_that_writes_or_checks_a_package_loads_only_listed_modules(loaded):
    for command, modules in loaded.items():
        assert "evenwhen.cli.main" in modules, command
        off = sorted(set(modules) - LISTED)
        assert not off, f"{command} loads modules off the list: {off}"
        assert not [one for one in modules if _never(one)], command


def test_the_child_process_a_package_runs_in_loads_only_listed_modules():
    ran = subprocess.run(
        [sys.executable, "-c", "import json, sys, evenwhen.package.child\n"
                               "print(json.dumps(sorted(m for m in sys.modules "
                               "if m.split('.')[0] == 'evenwhen')))"],
        capture_output=True, text=True, timeout=120,
        env={**os.environ, "PYTHONPATH": str(SRC.parent)})
    assert not sorted(set(json.loads(ran.stdout)) - LISTED), ran.stderr


def test_validating_a_package_that_takes_rules_by_name_is_refused_for_want_of_the_library(
        tmp_path):
    _loaded(tmp_path, "init", "shop", "--kit", "retail")
    ran = subprocess.run([sys.executable, "-c", _LOADED, "validate", "--package", "shop"],
                         cwd=tmp_path, capture_output=True, text=True, timeout=120,
                         env={**os.environ, "PYTHONPATH": str(SRC.parent)})
    assert json.loads(ran.stdout.splitlines()[-1])["code"] == 1
    assert "reaches no library of standards" in ran.stderr
