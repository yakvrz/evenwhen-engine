"""Reading a run's ``lineage.json``."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from evenwhen.core.refusal import Refusal
from evenwhen.runs.artifacts import LINEAGE

#: A durable run identity and the package declarations that executed it,
#: its run summary saying where the run's deadline stopped it, where it
#: stopped because the connection check failed, or where its caller stopped it; of a run carried
#: from a recording (`evaluation/carried.py`), where it came from and what played it
#: (:func:`~evenwhen.runs.lineage.played_identity`); and each judging of it, ``judgings``, with the
#: engine commit that ran it, whether its tree was clean, Evenwhen's version and
#: the package's fingerprint.
LINEAGE_SCHEMA = "evenwhen.lineage.v1"
LINEAGE_FILENAME = LINEAGE


class LineageError(Refusal):
    """The lineage cannot be read as this run's own: a foreign or stale
    schema."""


def read_lineage(path: str | Path) -> dict[str, Any] | None:
    """Load a lineage from its own path, refusing one of another schema."""
    p = Path(path)
    if not p.is_file():
        return None
    try:
        value = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(value, dict):
        return None
    if value.get("schema") != LINEAGE_SCHEMA:
        raise LineageError(
            f"{p} has schema {value.get('schema')!r}, but this version of Evenwhen reads "
            f"{LINEAGE_SCHEMA!r}: run it again to write a new one"
        )
    return value


def load_lineage(run: str | Path) -> dict[str, Any] | None:
    """Load the lineage of a run directory (where ``verify`` points), as :func:`read_lineage`."""
    return read_lineage(Path(run) / LINEAGE_FILENAME)


def discovered_lineage(run_dir: Path) -> tuple[dict | None, str | None]:
    """A discovered run's lineage, None where it holds none; or, where it
    holds one that cannot be read, another schema's or a file that is no
    lineage, None and why. A reader of a root's runs passes over such a run
    and names it, and reads every other."""
    try:
        held = load_lineage(run_dir)
    except LineageError as exc:
        return None, str(exc)
    path = Path(run_dir) / LINEAGE_FILENAME
    if held is None and path.is_file():
        return None, f"{path} is not a lineage Evenwhen can read"
    return held, None


def package_of_run(run: str | Path, given: str | None = None) -> str:
    """The package a suggested command names for ``run``: ``given``, the one
    the command was given, else the directory the run's lineage records,
    where it is one, and ``<package>`` where it is not."""
    if given:
        return str(given)
    try:
        held = load_lineage(run) or {}
    except LineageError:
        held = {}
    where = (held.get("package") or {}).get("path")
    return str(where) if isinstance(where, str) and Path(where).is_dir() else "<package>"
