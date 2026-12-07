"""Verifying a run's files against its ``lineage.json``.

``verify_run`` is the audit over the shas the lineage records (the ``verify`` command),
checkable long after the run: every artifact the lineage names is re-read from
disk and compared. Bytes that are gone read ``unverifiable``, bytes that differ
read ``mismatch``, and a lineage naming no artifact at all is ``unverifiable``
rather than clean — a verdict over zero comparisons is an unchecked ledger, not
a clean one. A file the run only ever appends to, a call log, the connection
pool's log, or the label table and samples of a second pass, is recorded by its
length too, and verifies where the bytes recorded are unchanged and every byte
after them is a whole row of its own kind: those rows are what a later pass or
an annotator added, and its edge counts them as ``appended``. Anything else
after them is a ``mismatch``.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Collection, Mapping
from pathlib import Path
from typing import Any

from evenwhen.core.contracts import (
    EARLIER_LABEL_FILES,
    READABLE_READING_SCHEMAS,
    READINGS_FILE,
    SELECTION_SCHEMA,
    SELECTIONS_FILE,
)
from evenwhen.core.data import sha256_file
from evenwhen.core.refusal import RefusedValue
from evenwhen.runs.artifacts import READINGS, SELECTIONS, evenwhens_own, evidence_files
from evenwhen.runs.lineage_schema import load_lineage

# The three verdicts. They are the per-artifact statuses `verify` records and
# the verdict on the whole lineage, because that one is nothing but the
# worst of them — a lineage is verified only if every artifact is, and
# "could not check" is its own answer, never a clean one.
VERIFIED = "verified"
UNVERIFIABLE = "unverifiable"
MISMATCH = "mismatch"


def refuse_changed(lineage: Mapping[str, Any], *, run: str | Path,
                   apart_from: Collection[str] = ()) -> None:
    """Refuse a run whose recorded artifacts, apart from those named, are gone
    from disk or differ from the bytes recorded — naming each."""
    changed = [edge for edge in _disk_edges(lineage, Path(run))
               if edge["status"] != VERIFIED and edge["artifact"] not in apart_from]
    if changed:
        raise RefusedValue(
            f"{Path(run)} doesn't match what it recorded: "
            + "; ".join(f"{edge['path']} "
                        + ("is a file the run never recorded" if edge.get("unrecorded")
                           else "differs from its recorded sha256" if edge["status"] == MISMATCH
                           else "is gone")
                        for edge in changed)
            + ". Judging it again would record whatever is there now as the run's")


def verify(lineage: Mapping[str, Any], *, run: str | Path | None = None) -> dict[str, Any]:
    """Audit the recorded artifacts against their bytes on disk: one row per
    artifact the run recorded, in ``artifacts``. What the ``verify`` command
    reads.

    ``run`` is what the recorded relative paths resolve against. Without it
    nothing can be read, so the audit has no artifact at all and says so.

    The verdict is three-valued. ``lineage`` is ``verified`` only when every
    artifact was sha-compared and matched, ``unverifiable`` when nothing
    contradicts the lineage but some artifact could not be read, and
    ``mismatch`` when a recorded sha disagrees with the bytes now on disk. It is
    never merely "no mismatch": under that weaker meaning a run whose artifacts
    were all deleted audits clean on the one command an auditor reaches for. A
    lineage with no artifact at all is ``unverifiable`` for the same reason — a
    verdict over zero comparisons is not a clean ledger, it is an unchecked one.
    Callers that care specifically about a contradiction read ``mismatches``."""
    edges = _disk_edges(lineage, Path(run) if run is not None else None)
    mismatches = [e for e in edges if e["status"] == MISMATCH]
    unverifiable = [e for e in edges if e["status"] == UNVERIFIABLE]
    verified = [e for e in edges if e["status"] == VERIFIED]
    if mismatches:
        verdict = MISMATCH
    elif unverifiable or not edges:
        verdict = UNVERIFIABLE
    else:
        verdict = VERIFIED
    return {
        "lineage": verdict,
        "counts": {
            "artifacts": len(edges),
            "verified": len(verified),
            "unverifiable": len(unverifiable),
            "mismatch": len(mismatches),
            "appended": sum(int(e.get("appended") or 0) for e in edges),
        },
        "artifacts": edges,
        "mismatches": mismatches,
        "unverifiable": unverifiable,
    }


def verify_run(run: str | Path) -> dict[str, Any] | None:
    """Audit one run against the artifacts it recorded."""
    lineage = load_lineage(run)
    if lineage is None:
        return None
    return verify(lineage, run=run)


def _appended_rows(relative: str, data: bytes) -> int | None:
    """How many rows ``data``, the bytes after a log's recorded ones, holds:
    each a whole line holding one row of the log's own kind, a label or a sample of pairs in
    the file of its name, and a reading of the transport in the connection pool's log; None
    where any byte is not part of one."""
    if not data:
        return 0
    if not data.endswith(b"\n"):
        return None
    rows = 0
    # Rows end at a newline byte and nowhere else: text in a row keeps the
    # other line separators Unicode names as they are.
    for line in data.split(b"\n")[:-1]:
        try:
            row = json.loads(line.decode("utf-8"))
        except ValueError:
            return None
        schema = row.get("schema") if isinstance(row, dict) else None
        whole = (schema in READABLE_READING_SCHEMAS
                 if relative in (READINGS, EARLIER_LABEL_FILES[READINGS_FILE])
                 else schema == SELECTION_SCHEMA if relative in (SELECTIONS,
                                                                 EARLIER_LABEL_FILES[SELECTIONS_FILE])
                 else isinstance(row, dict) and {"logged_at", "completed"} <= row.keys())
        if not whole:
            return None
        rows += 1
    return rows


def _disk_edges(lineage: Mapping[str, Any], root: Path | None) -> list[dict[str, Any]]:
    """Recheck every recorded artifact against its bytes on disk, but the files the judge and
    the simulated user keep for themselves (:func:`~evenwhen.runs.artifacts.evenwhens_own`).

    Labels and external evidence need not have a producer here. Hash-to-hash
    lineage alone cannot detect their alteration. Missing bytes are
    unverifiable; different bytes contradict the recorded run. Once the run
    has recorded its evidence, an evidence file on disk it did not record
    contradicts it too: the set of evidence files is part of what it
    recorded."""
    if root is None:
        return []
    edges: list[dict[str, Any]] = []
    recorded_paths = {entry.get("path") for entry in (lineage.get("artifacts") or {}).values()
                      if isinstance(entry, Mapping)}
    held = [path.relative_to(root).as_posix() for path in evidence_files(root)]
    if recorded_paths & set(held):
        edges += [{"artifact": path, "path": path, "status": MISMATCH, "unrecorded": True}
                  for path in held if path not in recorded_paths]
    for name, entry in (lineage.get("artifacts") or {}).items():
        if not isinstance(entry, Mapping):
            continue
        path, recorded = entry.get("path"), entry.get("sha256")
        if not isinstance(path, str) or not isinstance(recorded, str) or evenwhens_own(path):
            continue
        target = root / path
        size = entry.get("bytes")
        rows: int | None = 0
        if not target.is_file():
            status = UNVERIFIABLE
        elif isinstance(size, int):
            data = target.read_bytes()
            rows = _appended_rows(path, data[size:])
            status = (VERIFIED if len(data) >= size and rows is not None
                      and hashlib.sha256(data[:size]).hexdigest() == recorded else MISMATCH)
        else:
            status = VERIFIED if sha256_file(target) == recorded else MISMATCH
        edges.append({"artifact": name, "path": path, "status": status,
                      **({"appended": rows} if status == VERIFIED and rows else {})})
    return edges
