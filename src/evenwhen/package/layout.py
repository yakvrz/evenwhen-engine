"""A package's files: which it has, a file by its path in the package, and
the values of a kind each of its modules holds."""
from __future__ import annotations

import os
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from evenwhen.authoring.words import Adoption, Reference
from evenwhen.package.loaded import Refused

#: The package's four modules, in the order they are imported.
MODULES = ("environment", "agent", "requirements", "scenarios")

#: The module, or the directory, that holds the requirements.
REQUIREMENTS = "requirements"
#: The optional file of a package's quality metrics.
METRICS_FILE = "metrics.py"


def sections(directory: Path) -> tuple[str, ...] | Refused | None:
    """The modules of ``requirements/``, by name, in the order of their file
    names: None where the package holds ``requirements.py``; refused where it
    holds both, neither, or a ``requirements/`` without an ``__init__.py``."""
    one = directory / f"{REQUIREMENTS}.py"
    many = directory / REQUIREMENTS
    if one.is_file() and many.is_dir():
        return Refused([f"{directory.name} has both {REQUIREMENTS}.py and {REQUIREMENTS}/. Keep "
                        "the rules in one or the other"])
    if one.is_file():
        return None
    if not many.is_dir():
        return Refused([f"{directory.name} has no {REQUIREMENTS}.py, and no {REQUIREMENTS}/"])
    if not (many / "__init__.py").is_file():
        return Refused([f"{REQUIREMENTS}/ has no __init__.py. It marks the directory as the "
                        f"package's own, so a {REQUIREMENTS} module installed elsewhere can't "
                        "replace it"])
    return tuple(path.stem for path in sorted(many.glob("*.py"), key=lambda path: path.name)
                 if path.name != "__init__.py")


def requirements_files(directory: Path,
                       sections: tuple[str, ...] | None) -> dict[str, Path]:
    """The requirements files, by their paths in the package:
    ``requirements.py``, or every Python file under ``requirements/``."""
    if sections is None:
        return {f"{REQUIREMENTS}.py": directory / f"{REQUIREMENTS}.py"}
    return {path.relative_to(directory).as_posix(): path
            for path in sorted((directory / REQUIREMENTS).rglob("*.py"))}


def version_files(directory: Path, imported: Iterable[Path],
                  references: Iterable[Reference]) -> dict[str, Path]:
    """The files that make the package in ``directory`` a version, those its fingerprint covers,
    by their paths in the package: each of its own modules its load ``imported``, ``metrics.py``
    aside, and the file of each of its ``references``. Nothing else in its directory is: not its
    ``registration.json``, ``citations.json`` or ``metrics.py``, which change no fingerprint, and
    none of the records kept beside it, such as its approvals, its table of labels, the causes
    recorded, its judging error figures, the stub for the author's editor or Python's caches."""
    metrics = directory / METRICS_FILE
    return {in_the_package(one, directory): one
            for one in sorted({*imported, *((directory / one.path).resolve()
                                            for one in references)})
            if one != metrics}


def held(module: Any, kind: type) -> list[Any]:
    """Every value of ``kind`` a module holds, once each, in the order it
    holds them."""
    return list({id(value): value for value in vars(module).values()
                 if isinstance(value, kind)}.values())


def in_the_package(path: Path, directory: Path) -> str:
    """A file by its path in the package: from its directory, ``..`` where
    the file is beside it."""
    return Path(os.path.relpath(path, directory)).as_posix()


def declared_at(one: Reference | Adoption, directory: Path) -> str:
    """Where a reference, or a standard's adoption, is declared: its file, by
    its path in the package, and its line."""
    return f"{in_the_package(Path(one.where.file), directory)}:{one.where.line}"


def declared(module: Any, kind: type, word: str) -> tuple[Any, ...]:
    """Every scenario ``scenarios.py`` holds, or every requirement
    ``requirements.py`` holds, in the order it holds them."""
    found = held(module, kind)
    named: dict[str, int] = {}
    for one in found:
        named[one.name] = named.get(one.name, 0) + 1
    twice = sorted(name for name, count in named.items() if count > 1)
    if twice:
        raise Refused([f"{word}s.py has two definitions named {name}. The name identifies it in "
                       "reports" for name in twice])
    return tuple(found)
