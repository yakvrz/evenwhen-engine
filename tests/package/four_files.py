"""The packages of four files the load is tested on, and variants of them.

``order_desk`` is the reference's order desk, its backend held in memory;
``retail_desk`` is a larger desk, its requirements written by an author from
the reference alone. :func:`variant` copies one into a test's directory,
with files written whole and spans of files written anew. A variant whose
requirements are others than the order desk's own has its scenario press
them, :func:`pressing`, since the load refuses a scenario that covers a
name the package does not declare.
"""
from __future__ import annotations

import ast
import shutil
import textwrap
from collections.abc import Mapping
from pathlib import Path

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "packages"
ORDER_DESK = FIXTURES / "order_desk"
RETAIL_DESK = FIXTURES / "retail_desk"


def declared(requirements: str) -> tuple[str, ...]:
    """The names of the requirements ``requirements``, the text of a
    ``requirements.py``, declares, in its order."""
    return tuple(node.name for node in ast.parse(textwrap.dedent(requirements)).body
                 if isinstance(node, ast.FunctionDef)
                 and any(isinstance(one, ast.Call) and getattr(one.func, "id", "") == "requirement"
                         for one in node.decorator_list))


def covered(scenarios: str, *names: str) -> str:
    """``scenarios``, the text of a ``scenarios.py`` of one scenario, its
    scenario covering ``names``."""
    start = scenarios.index("@scenario(")
    return (scenarios[:start] + f"@scenario(covers={names!r})"
            + scenarios[scenarios.index("\ndef ", start):])


def covering(*names: str) -> str:
    """``order_desk``'s ``scenarios.py``, its one scenario covering
    ``names``: for a variant whose requirements are others than its own."""
    return covered((ORDER_DESK / "scenarios.py").read_text(encoding="utf-8"), *names)


def with_requirements(package: Path, requirements: str) -> Path:
    """``package``, a variant of ``order_desk``, its ``requirements.py``
    written anew as ``requirements``, dedented, and its one scenario covering
    each requirement that declares."""
    text = textwrap.dedent(requirements)
    (package / "requirements.py").write_text(text, encoding="utf-8")
    scenarios = package / "scenarios.py"
    scenarios.write_text(covered(scenarios.read_text(encoding="utf-8"), *declared(text)),
                         encoding="utf-8")
    return package


def variant(tmp_path: Path, package: Path = ORDER_DESK, *,
            files: Mapping[str, str] | None = None,
            edits: Mapping[str, tuple[str, str]] | None = None) -> Path:
    """A copy of ``package`` in ``tmp_path``: each of ``files`` written whole,
    dedented, and each of ``edits`` a file whose one span ``old`` is replaced
    by ``new``."""
    copied = tmp_path / package.name
    shutil.copytree(package, copied, ignore=shutil.ignore_patterns("__pycache__"))
    for name, text in (files or {}).items():
        (copied / name).write_text(textwrap.dedent(text), encoding="utf-8")
    for name, (old, new) in (edits or {}).items():
        written = (copied / name).read_text(encoding="utf-8")
        assert written.count(old) == 1, f"{name} holds {old!r} {written.count(old)} times"
        (copied / name).write_text(written.replace(old, new), encoding="utf-8")
    return copied
