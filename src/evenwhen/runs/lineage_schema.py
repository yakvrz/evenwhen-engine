"""Reading a run's ``lineage.json``: the schemas it is read under, and a lineage of an earlier
schema read as the current one."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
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
LINEAGE_SCHEMA = "evenwhen.lineage.v23"
#: The lineage schemas every command reads: this one; the two before it, which also record the card
#: a run was charged at, ``config.rates``, and its estimate's price and the units it held, ``price``
#: and ``units`` under ``config.estimate``, read without them; the one before that, which records no
#: cancelling; and the one before that, which names the agent's version ``release``
#: (:func:`lineage_as_current`).
CURRENT_LINEAGE_SCHEMAS = (LINEAGE_SCHEMA, "evenwhen.lineage.v22", "evenwhen.lineage.v21",
                           "evenwhen.lineage.v20", "evenwhen.lineage.v19")
#: The lineages a results page and `scripts/survey-rows.py` read, neither writing into them:
#: those, and the one before them, whose package fingerprint doesn't cover the tools it declares,
#: which nothing writes.
READABLE_LINEAGE_SCHEMAS = (*CURRENT_LINEAGE_SCHEMAS, "evenwhen.lineage.v18")
LINEAGE_FILENAME = LINEAGE


class LineageError(Refusal):
    """The lineage cannot be read as this run's own: a foreign or stale
    schema."""


def read_lineage(path: str | Path, *, schemas: Sequence[str] = CURRENT_LINEAGE_SCHEMAS
                 ) -> dict[str, Any] | None:
    """Load a lineage from its own path, asserting its schema is one of ``schemas``. Without the
    gate any JSON object passes, so a stale or foreign lineage reads as current
    and ``record_run`` backfills current-version fields into it without
    re-stamping. A mismatch fails loud, same as every other artifact loader:
    run again to regenerate."""
    p = Path(path)
    if not p.is_file():
        return None
    try:
        value = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(value, dict):
        return None
    if value.get("schema") not in schemas:
        raise LineageError(
            f"{p} has schema {value.get('schema')!r}, but this version of Evenwhen reads "
            f"{LINEAGE_SCHEMA!r}: run it again to write a new one"
        )
    return lineage_as_current(value)


def lineage_as_current(value: Mapping[str, Any]) -> dict[str, Any]:
    """A lineage read from a file, of whatever schema, with the agent's version under the name
    :data:`LINEAGE_SCHEMA` gives it, and without the card a run was charged at or its estimate's
    price and units. The file itself is not rewritten."""
    config = value.get("config")
    if not isinstance(config, Mapping):
        return dict(value)
    config = {key: one for key, one in config.items() if key != "rates"}
    estimate = config.get("estimate")
    if isinstance(estimate, Mapping):
        config["estimate"] = {key: one for key, one in estimate.items()
                              if key not in ("price", "units")}
    agent = config.get("agent")
    if isinstance(agent, Mapping) and "release" in agent:
        config["agent"] = {"agent_version" if key == "release" else key: one
                           for key, one in agent.items()}
    return {**value, "config": config}


def load_lineage(run: str | Path, *, schemas: Sequence[str] = CURRENT_LINEAGE_SCHEMAS
                 ) -> dict[str, Any] | None:
    """Load the lineage of a run directory (where ``verify`` points), as :func:`read_lineage`."""
    return read_lineage(Path(run) / LINEAGE_FILENAME, schemas=schemas)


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
