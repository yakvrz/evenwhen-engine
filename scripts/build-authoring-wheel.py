#!/usr/bin/env python3
"""Build the authoring wheel from this tree: the distribution ``evenwhen-authoring``, which holds
the modules :data:`MODULES` lists, the files they read, and the ``evenwhen`` command. With it a
package is written, loaded and checked, ``evenwhen validate`` with its dry run on synthetic
conversations, and ``evenwhen init`` and ``tools`` run; nothing in it plays a conversation,
judges, estimates or reports, and it holds none of the standards' code, which runs on Evenwhen's
side, so it loads no package that takes rules from a standard.

    scripts/build-authoring-wheel.py --out <directory>

The listed modules are copied with the files they read into a directory of their own, and the
wheel is built there with uv, by the setuptools of the Python that runs this script, so nothing
is downloaded. Its version is the full distribution's, from the latest release tag.
"""
from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

TREE = Path(__file__).resolve().parent.parent
#: The modules the wheel holds: what writing a package, loading and checking it (``validate``,
#: with its dry run) and ``init`` and ``tools`` load, and nothing that plays a conversation,
#: judges, estimates or reports. ``tests/test_authoring_modules.py`` holds the commands to it.
MODULES = (
    "evenwhen",
    "evenwhen.authoring",
    "evenwhen.authoring.conversation",
    "evenwhen.authoring.reading",
    "evenwhen.authoring.reply",
    "evenwhen.authoring.scenario",
    "evenwhen.authoring.values",
    "evenwhen.authoring.voice",
    "evenwhen.authoring.words",
    "evenwhen.cli",
    "evenwhen.cli.args",
    "evenwhen.cli.dotenv",
    "evenwhen.cli.init",
    "evenwhen.cli.loading",
    "evenwhen.cli.main",
    "evenwhen.cli.printed",
    "evenwhen.cli.tools",
    "evenwhen.cli.validate",
    "evenwhen.core",
    "evenwhen.core.command_line",
    "evenwhen.core.contracts",
    "evenwhen.core.data",
    "evenwhen.core.endings",
    "evenwhen.core.json_contracts",
    "evenwhen.core.observer",
    "evenwhen.core.refusal",
    "evenwhen.core.report_format",
    "evenwhen.core.schema_validation",
    "evenwhen.core.supplied",
    "evenwhen.core.transcript",
    "evenwhen.core.typed_json",
    "evenwhen.jobs",
    "evenwhen.jobs.validate",
    "evenwhen.package",
    "evenwhen.package.agent_checks",
    "evenwhen.package.call_readings",
    "evenwhen.package.call_record",
    "evenwhen.package.child",
    "evenwhen.package.child_process",
    "evenwhen.package.citations",
    "evenwhen.package.connections",
    "evenwhen.package.dry_run",
    "evenwhen.package.environment_checks",
    "evenwhen.package.fetched_readings",
    "evenwhen.package.host",
    "evenwhen.package.in_process",
    "evenwhen.package.kits",
    "evenwhen.package.library",
    "evenwhen.package.library_client",
    "evenwhen.package.library_json",
    "evenwhen.package.layout",
    "evenwhen.package.loaded",
    "evenwhen.package.loader",
    "evenwhen.package.metric_checks",
    "evenwhen.package.misspelled",
    "evenwhen.package.modules",
    "evenwhen.package.page_labels",
    "evenwhen.package.recorded",
    "evenwhen.package.reference_checks",
    "evenwhen.package.registration",
    "evenwhen.package.registration_checks",
    "evenwhen.package.requirements_checks",
    "evenwhen.package.running",
    "evenwhen.package.scenario_checks",
    "evenwhen.package.scenario_source",
    "evenwhen.package.schema_checks",
    "evenwhen.package.skeleton",
    "evenwhen.package.speech_figures",
    "evenwhen.package.spoken",
    "evenwhen.package.standard_checks",
    "evenwhen.package.statement_notes",
    "evenwhen.package.stub",
    "evenwhen.package.synthetic",
    "evenwhen.package.tools",
    "evenwhen.package.undeclared",
    "evenwhen.package.unmet",
    "evenwhen.package.wiring",
    "evenwhen.standards",
    "evenwhen.standards.kinds",
    "evenwhen.standards.listed",
    "evenwhen.standards.written",
)
DISTRIBUTION = "evenwhen-authoring"
#: The files the listed modules read beside them: the templates of the files ``init`` writes.
DATA = ("package/templates/**/*",)
#: What the servers ``init`` scaffolds beside a package run on, so a scaffolded package runs
#: from the install alone.
DEPENDENCIES = ("fastapi>=0.115", "uvicorn>=0.30", "websockets>=14")
DESCRIPTION = ("Write an Evenwhen package and check it: the words it is written in, its load with "
               "a dry run on synthetic conversations, and the commands that scaffold it and "
               "import its tools.")


def source_of(module: str) -> Path:
    """The file of ``module`` in this tree: its ``__init__.py`` for a package."""
    path = TREE / "src" / Path(*module.split("."))
    return path / "__init__.py" if path.is_dir() else path.with_suffix(".py")


def version() -> str:
    """The version the full distribution gets from setuptools-scm: the release tag's at a tag,
    and otherwise the next patch's development release, with the commits since the tag and the
    commit itself."""
    described = subprocess.run(
        ["git", "describe", "--dirty", "--tags", "--long", "--match", "v[0-9]*.[0-9]*.[0-9]*",
         "--exclude", "v*[!0-9.]*"], cwd=TREE, capture_output=True, text=True, check=True)
    found = re.fullmatch(r"v(\d+)\.(\d+)\.(\d+)-(\d+)-g([0-9a-f]+)(-dirty)?",
                         described.stdout.strip())
    if found is None:
        raise SystemExit(f"error: git describe gave {described.stdout.strip()!r}, not a release "
                         "tag with the commits since it")
    major, minor, patch, since, commit, dirty = found.groups()
    if since == "0" and not dirty:
        return f"{major}.{minor}.{patch}"
    return (f"{major}.{minor}.{int(patch) + 1}.dev{since}+g{commit}"
            + (".dirty" if dirty else ""))


def stage(into: Path) -> None:
    """The listed modules, the files they read and the project's description, written into
    ``into``."""
    for module in MODULES:
        source = source_of(module)
        if not source.is_file():
            raise SystemExit(f"error: {module} is listed, and {TREE / 'src'} doesn't hold it")
        target = into / source.relative_to(TREE)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
    for pattern in DATA:
        for source in (TREE / "src" / "evenwhen").glob(pattern):
            if source.is_file():
                target = into / source.relative_to(TREE)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, target)
    for name in ("LICENSE", "NOTICE"):
        shutil.copyfile(TREE / name, into / name)
    data = ", ".join(f'"{pattern}"' for pattern in DATA)
    dependencies = ", ".join(f'"{one}"' for one in DEPENDENCIES)
    (into / "pyproject.toml").write_text(f'''[build-system]
requires = ["setuptools>=77"]
build-backend = "setuptools.build_meta"

[project]
name = "{DISTRIBUTION}"
version = "{version()}"
description = "{DESCRIPTION}"
requires-python = ">=3.11"
license = "LicenseRef-Proprietary"
license-files = ["LICENSE", "NOTICE"]
dependencies = [{dependencies}]

[project.scripts]
evenwhen = "evenwhen.cli.main:entrypoint"

[tool.setuptools.packages.find]
where = ["src"]

[tool.setuptools.package-data]
evenwhen = [{data}]
''', encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", required=True, metavar="DIR",
                        help="The directory to write the wheel into. Created if missing")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as staged:
        stage(Path(staged))
        subprocess.run(["uv", "build", "--wheel", "--no-build-isolation", "--quiet",
                        "--python", sys.executable, "--out-dir", str(Path(args.out).resolve()),
                        staged], check=True)
    built = sorted(Path(args.out).glob(f"{DISTRIBUTION.replace('-', '_')}-*.whl"),
                   key=lambda path: path.stat().st_mtime)
    print(built[-1])
    return 0


if __name__ == "__main__":
    sys.exit(main())
