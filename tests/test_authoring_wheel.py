"""The authoring wheel, built from this tree by ``scripts/build-authoring-wheel.py`` and
installed alone into a clean virtual environment, runs ``init`` and then ``validate`` on the
package ``init`` wrote and on the order desk of ``tests/fixtures/packages``, a package's own ``from evenwhen... import``
lines work there, and the commands that play and judge are refused as not part of it.

It builds a wheel and makes a virtual environment, with uv and nothing downloaded, so it is
marked ``wheel`` and runs with ``pytest -m wheel``."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tree import REPO

pytestmark = pytest.mark.wheel

#: The packages the suite stands on.
FIXTURES = REPO / "tests" / "fixtures" / "packages"


def _ran(command: list[str], where: Path) -> subprocess.CompletedProcess:
    environment = {key: value for key, value in os.environ.items()
                   if key not in ("PYTHONPATH", "VIRTUAL_ENV")}
    return subprocess.run(command, cwd=where, capture_output=True, text=True, timeout=300,
                          env=environment)


@pytest.fixture(scope="module")
def installed(tmp_path_factory) -> Path:
    """A clean virtual environment holding the authoring wheel alone; its bin directory."""
    uv = shutil.which("uv")
    assert uv, "building and installing the authoring wheel takes uv on PATH"
    where = tmp_path_factory.mktemp("wheel")
    built = _ran([sys.executable, str(REPO / "scripts" / "build-authoring-wheel.py"),
                  "--out", str(where / "dist")], where)
    assert built.returncode == 0, built.stderr
    wheel = Path(built.stdout.strip().splitlines()[-1])
    assert wheel.name.startswith("evenwhen_authoring-")
    for command in ([uv, "venv", "--quiet", "--python", sys.executable, str(where / "venv")],
                    [uv, "pip", "install", "--quiet", "--offline", "--no-deps", "--python",
                     str(where / "venv" / "bin" / "python"), str(wheel)]):
        done = _ran(command, where)
        assert done.returncode == 0, done.stderr
    return where / "venv" / "bin"


def test_init_and_validate_run_from_the_wheel_alone(installed, tmp_path):
    evenwhen = str(installed / "evenwhen")
    scaffolded = _ran([evenwhen, "init", "desk"], tmp_path)
    assert scaffolded.returncode == 0, scaffolded.stderr
    checked = _ran([evenwhen, "validate", "--package", "desk"], tmp_path)
    assert checked.returncode == 0, checked.stdout + checked.stderr
    assert checked.stdout.startswith("validate: passed")
    shutil.copytree(FIXTURES / "order_desk", tmp_path / "order_desk")
    fixture = _ran([evenwhen, "validate", "--package", "order_desk"], tmp_path)
    assert fixture.returncode == 0, fixture.stdout + fixture.stderr
    assert fixture.stdout.startswith("validate: passed")


def test_a_packages_own_imports_work_and_nothing_that_plays_is_there(installed, tmp_path):
    imported = _ran([str(installed / "python"), "-c",
                     "import evenwhen, evenwhen.authoring, importlib.util\n"
                     "from evenwhen.authoring import brief, check, judge, requirement, scenario\n"
                     "print(evenwhen.__file__)\n"
                     "print([name for name in ('evenwhen.episodes', 'evenwhen.evaluation', "
                     "'evenwhen.estimates') if importlib.util.find_spec(name)])"], tmp_path)
    assert imported.returncode == 0, imported.stderr
    where, playing = imported.stdout.splitlines()
    assert str(installed.parent) in where and playing == "[]"


def test_the_commands_that_play_and_judge_are_not_part_of_it(installed, tmp_path):
    refused = _ran([str(installed / "evenwhen"), "run", "--package", "desk"], tmp_path)
    assert refused.returncode == 1
    assert "doesn't include `evenwhen run`" in refused.stderr
    listed = _ran([str(installed / "evenwhen"), "--help"], tmp_path)
    assert listed.returncode == 0 and "Not part of this install" in listed.stdout
