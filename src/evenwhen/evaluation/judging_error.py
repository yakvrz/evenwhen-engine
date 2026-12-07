"""What a package version's judging was measured at, and the file that keeps it.

What the judging was measured at is two figures, each judge configuration's, which
``calibrate`` makes over the runs it is given (:func:`judging_error`) and keeps
beside the package's files as ``JUDGING_ERROR_FILE``, stamped with their
fingerprints, where a report judged after under the same package and judging
setup reads them (`evaluation/package_files.py`): a report carries the figures made
before it was judged, never later ones.

- **What was built**: the score (`evaluation/fault_score.py`), planted faults and
  the clean desk. It is stated as catching planted faults, never as recall: a
  breach unlike any planted one goes uncounted.
- **Agreement** with each reader named
  (:func:`~evenwhen.evaluation.agreement.agreements`): a reader is a reference
  and never the truth, so it is stated as agreement with that reader, the judge's
  flags and non-flags apart, beside how many flags were not read, so a figure that
  rests on few readings shows it.

A figure with nothing to measure reads unmeasured: no fault known to have fired, no
flag read.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from evenwhen.core.contracts import JUDGING_ERROR_SCHEMA
from evenwhen.core.data import write_json
from evenwhen.core.endings import TOOLS_ADDED
from evenwhen.core.json_contracts import load_json_object
from evenwhen.core.refusal import RefusedValue
from evenwhen.core.stats import DEFAULT_RESAMPLES
from evenwhen.evaluation.agreement import JudgedSetup, agreements
from evenwhen.evaluation.fault_score import empty_score
from evenwhen.evaluation.judge_setup import SETUP, setup_key, setup_of
from evenwhen.evaluation.readings import Readings


def judging_error(judged: Sequence[tuple[str, Path, Mapping[str, Any]]],
                  scores: Sequence[Mapping[str, Any]], requirements: Sequence[str],
                  reads: Readings, resamples: int = DEFAULT_RESAMPLES,
                  seed: str = "0") -> list[dict[str, Any]]:
    """What the judging was measured at, one entry for each judge configuration that
    ``judged``, each ``(run_id, its directory, a whole report judged under the
    package version)``, was judged under, ``requirements`` in the package's
    order: its ``mutation_score``, the entry of ``scores``
    (:func:`~evenwhen.evaluation.fault_score.mutation_score`), every figure
    unmeasured where it holds none; and its ``agreement`` with each reader ``reads``
    reports (:func:`~evenwhen.evaluation.agreement.agreements`), each by its name, its
    intervals from ``resamples`` of the bootstrap seeded by ``seed``."""
    setups: dict[tuple[Any, ...], JudgedSetup] = {}
    for run_id, run, report in judged:
        held = setup_of(report)
        setups.setdefault(setup_key(held), JudgedSetup(held)).add(run_id, run, report, reads)
    held_scores = {setup_key(score): score for score in scores}
    return [{**entry.setup,
             "mutation_score": {field: value for field, value in held_scores.get(
                 key, empty_score(requirements)).items()
                 if field not in (*SETUP, TOOLS_ADDED)},
             "agreement": agreements(entry, resamples, seed)}
            for key, entry in setups.items()]


def judging_error_document(path: Path, package: Mapping[str, Any],
                           entries: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """What the figures in the file at ``path`` hold once ``entries`` are
    written: stamped with the package's file fingerprints, each entry made
    now, and each one earlier figures under the same stamp hold for a
    judge configuration not measured now. Under another stamp, nothing earlier is
    kept. An earlier file that cannot be read as one JSON object, or that is
    of another schema, is refused, naming it, so it is never overwritten
    unseen."""
    stamp = {"sha256": package["sha256"], "files": dict(package["files"])}
    path = path.resolve()
    earlier: Mapping[str, Any] = {}
    if path.exists():
        try:
            earlier = load_json_object(path, str(path))
        except (OSError, ValueError) as error:
            raise RefusedValue(f"{path} can't be read, so it wasn't overwritten: {error}. Fix it "
                               "or move it aside, then run calibrate again") from None
        if earlier.get("schema") != JUDGING_ERROR_SCHEMA:
            raise RefusedValue(f"{path} is of schema {earlier.get('schema')!r}, and this version "
                               f"of Evenwhen writes {JUDGING_ERROR_SCHEMA}, so it wasn't "
                               "overwritten. Move it aside or remove it, then run calibrate again")
    measured = {setup_key(entry) for entry in entries}
    kept = ([entry for entry in earlier.get("entries") or ()
             if setup_key(entry) not in measured]
            if earlier.get("package") == stamp else [])
    return {"schema": JUDGING_ERROR_SCHEMA, "package": stamp,
            "entries": sorted([*kept, *entries],
                              key=lambda entry: tuple(str(one or "")
                                                      for one in setup_key(entry)))}


def write_judging_error(path: Path, document: Mapping[str, Any]) -> None:
    """Write ``document``, the figures, to the file at ``path``."""
    write_json(path, document)
