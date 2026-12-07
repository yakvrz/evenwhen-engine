"""A run's lineage — ``lineage.json``, one account of what a run was made of — and recording it.

A run is one directory. Its episodes are played and judged, everything they
produced is written beside them, and this file sits at the top
of that directory: the package it played, the scenarios and episode ids,
the models it called, the grant it spent under, the run summary, the measured cost,
and the path and sha256 of every artifact it read and wrote. A report or a
call log can be edited afterwards with nothing to say so; the lineage is what
they are checked against (`runs/verification.py`).

This module makes no model calls. ``new_run_id`` mints a run's durable ULID
identity, stamped once by ``record_run``.
"""

from __future__ import annotations

import hashlib
import os
import time
from collections.abc import Collection, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from evenwhen.core.contracts import CALL_LOGS_DIR, NO_REASONING
from evenwhen.core.data import locked, sha256_file, write_json_object
from evenwhen.core.refusal import RefusedValue
from evenwhen.runs import code_revision
from evenwhen.runs.artifacts import (
    ATTEMPT_DIRS,
    LINEAGE_LOCK,
    RUN_LOCK,
    STAGED_DIR,
    appended,
)
from evenwhen.runs.lineage_schema import (
    LINEAGE_FILENAME,
    LINEAGE_SCHEMA,
    load_lineage,
    read_lineage,
)
from evenwhen.runs.verification import refuse_changed

# Crockford base32 (no I, L, O, U) — the ULID alphabet ``new_run_id`` below encodes with.
_CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


def run_dir(out_dir: str | Path) -> Path:
    """The directory a run will actually write to, resolved absolutely once —
    what a command makes of the directory it is given before doing anything
    else.

    Why at the boundary. A relative flag value is a path relative to the
    process's cwd at the moment something resolves it, and a run resolves it in
    several places — the lineage's path, the call logs beside it, the cost
    report refresh, the recorded and printed directory. Resolving once, here,
    makes those one identical absolute path instead of several independent
    re-derivations.

    What it does not do, stated because the opposite is easy to assume: it
    cannot make a relative flag value cwd-independent — `baseline` means "under
    the cwd" and nothing can change that. A command run from another directory
    therefore points at another run, which is why every message here names the
    absolute path it read."""
    return Path(out_dir).resolve()


def record_run(
    *,
    out_dir: str | Path,
    config: Mapping[str, Any] | None = None,
    **fields: Any,
) -> Path:
    """Stamp what this run was made of into ``lineage.json``: the models and
    flags it ran under, the code revision, and whatever else the run can say
    about itself (its episodes, scenarios, run summary, and measured cost).
    The artifacts already recorded stand: :func:`record_artifacts` is their
    one writer."""
    root = run_dir(out_dir)
    path = root / LINEAGE_FILENAME
    root.mkdir(parents=True, exist_ok=True)
    with locked(root / LINEAGE_LOCK):
        lineage = read_lineage(path) or {"schema": LINEAGE_SCHEMA, "run_dir": str(root)}
        # Stamp the durable run identity once. A run is identified by this id,
        # not its directory path, so moving or renaming one breaks nothing;
        # setdefault so a re-read never re-mints it.
        lineage.setdefault("run_id", new_run_id())
        lineage.update({
            "run_dir": str(root),
            # Wall-clock provenance (UTC). Without it a run records no time at
            # all and every history view falls back to filesystem mtime.
            "recorded_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "code_revision": code_revision.capture_code_revision(),
            "environment": code_revision.capture_environment(),
            **({"config": {k: v for k, v in config.items()}} if config is not None else {}),
            **fields,
        })
        lineage.setdefault("artifacts", {})
        lineage.setdefault("config", {})
        write_json_object(path, lineage)
    return path


def record_artifacts(run: str | Path, artifacts: Mapping[str, str | Path | None], *,
                     rewritten: Collection[str] = ()) -> Path:
    """Record a run's artifacts by their path and sha256, holding what it
    already recorded.

    ``artifacts`` maps a logical name to a path; each existing file is
    content-hashed, and a missing one — an optional artifact the run did not
    produce — is skipped, not recorded as empty. Every artifact named is one
    the audit re-reads.

    A run records its evidence the moment its episodes are played, and a
    judging pass then records what it writes — its report, the judge's calls
    and the answers it stores, named in ``rewritten`` — afresh. Every other
    artifact already recorded is evidence of what the run played, which
    judging never changes: one whose bytes are gone or differ refuses, and
    nothing is written. An artifact not yet recorded is recorded as it stands,
    and so is a file only ever appended to whose recorded bytes stand. What
    executed the run, its code, models and package, is left as it was.
    """
    root = run_dir(run)
    path = root / LINEAGE_FILENAME
    with locked(root / LINEAGE_LOCK):
        lineage = read_lineage(path)
        if lineage is None:
            raise RefusedValue(f"{root} has no lineage to attach artifacts to")
        refuse_changed(lineage, run=root, apart_from=rewritten)
        recorded = dict(lineage.get("artifacts") or {})
        recorded.update(_artifacts(root, {
            name: raw for name, raw in artifacts.items()
            if name in rewritten or name not in recorded or "bytes" in recorded[name]}))
        lineage["artifacts"] = recorded
        write_json_object(path, lineage)
    return path


def forget_carried_out(run: str | Path) -> None:
    """Forget each call log the lineage of ``run`` names that ``run`` no
    longer holds, where ``run`` is the backup a forced run left and its call
    logs were carried out of it to ``<run>.replaced<n>``
    (``core.data.preserve_call_logs``): the backup records what it holds, so,
    moved back, it verifies, resumes and judges. What those calls billed is
    read from where they went."""
    root = run_dir(run)
    path = root / LINEAGE_FILENAME
    with locked(root / LINEAGE_LOCK):
        lineage = read_lineage(path)
        if lineage is None:
            return
        lineage["artifacts"] = {
            name: entry for name, entry in (lineage.get("artifacts") or {}).items()
            if not (isinstance(entry, Mapping) and isinstance(entry.get("path"), str)
                    and entry["path"].startswith(f"{CALL_LOGS_DIR}/")
                    and not (root / entry["path"]).is_file())}
        write_json_object(path, lineage)


def record_publishing(run: str | Path, files: Mapping[str, tuple[Path, Path]],
                      **fields: Any) -> Path:
    """Record a pass before it is published, in one write: each of its
    files by its name, at the path it goes to in the run and with the
    sha256 of the bytes at the path it stands at now, ``(goes_to,
    stands_at)``, and ``fields``, such as its receipt. A pass whose
    publishing stops part way is then finished from this record
    (:func:`finish_publishing`), never left between two passes. Every file
    the run recorded and the pass does not write must hold what it
    recorded, or the pass is refused: a file changed while it played is
    never taken in as the run's."""
    root = run_dir(run)
    path = root / LINEAGE_FILENAME
    with locked(root / LINEAGE_LOCK):
        lineage = read_lineage(path)
        if lineage is None:
            raise RefusedValue(f"{root} has no lineage to record a pass in")
        refuse_changed(lineage, run=root, apart_from={
            name for name, (goes_to, stands_at) in files.items()
            if Path(goes_to) != Path(stands_at)})
        recorded = dict(lineage.get("artifacts") or {})
        recorded.update({name: _entry(root, Path(goes_to), Path(stands_at))
                         for name, (goes_to, stands_at) in files.items()})
        lineage["artifacts"] = recorded
        lineage.update(fields)
        write_json_object(path, lineage)
    return path


def unfinished_publishing(run: str | Path) -> list[tuple[Path, Path]]:
    """The files of a pass the run recorded and whose publishing stopped part
    way, each ``(staged, goes_to)``: the bytes at ``goes_to`` are not those
    the run recorded, and the bytes staged for it, its ``.staged`` beside it
    or, for an attempt's snapshots or recording, its file under
    ``snapshots/.staged/`` or ``recordings/.staged/``, are. Reads the run
    and writes nothing."""
    root = run_dir(run)
    pending: list[tuple[Path, Path]] = []
    for entry in (load_lineage(root) or {}).get("artifacts", {}).values():
        relative, recorded = entry.get("path"), entry.get("sha256")
        if not isinstance(relative, str) or "bytes" in entry:
            continue
        target = root / relative
        if target.is_file() and sha256_file(target) == recorded:
            continue
        staged = [root / f"{relative}.staged"]
        staged += [root / held / STAGED_DIR / Path(relative).name for held in ATTEMPT_DIRS
                   if relative.startswith(f"{held}/")]
        for source in staged:
            if source.is_file() and sha256_file(source) == recorded:
                pending.append((source, target))
                break
    return pending


def finish_publishing(run: str | Path, *, held: bool = False) -> list[str]:
    """Finish publishing the pass the run recorded: move into place each
    file :func:`unfinished_publishing` finds, and return their paths in the
    run. Where there is none, nothing is opened or written. Otherwise the
    run's lock is taken, ``held`` saying the caller holds it already:
    :class:`BlockingIOError` where another holds it, a pass working on
    the run, and :class:`PermissionError` where the run cannot be written."""
    root = run_dir(run)
    pending = unfinished_publishing(root)
    if not pending:
        return []
    if not held:
        with locked(root / RUN_LOCK, wait=False):
            return finish_publishing(root, held=True)
    for source, target in pending:
        source.replace(target)
    return [_rel(root, target) for _, target in pending]


def pass_working_on(run: str | Path) -> bool:
    """Whether a pass is working on the run: another process holds its
    lock. Writes nothing."""
    lock = run_dir(run) / RUN_LOCK
    if not lock.is_file():
        return False
    try:
        with locked(lock, wait=False):
            return False
    except BlockingIOError:
        return True


def drop_artifacts(run: str | Path, names: Collection[str]) -> Path:
    """Drop the artifacts ``names`` from what the run recorded: files the run
    does not hold, since what they were written from has changed."""
    root = run_dir(run)
    path = root / LINEAGE_FILENAME
    with locked(root / LINEAGE_LOCK):
        lineage = read_lineage(path)
        if lineage is None:
            raise RefusedValue(f"{root} has no lineage to drop artifacts from")
        lineage["artifacts"] = {name: entry for name, entry in
                                (lineage.get("artifacts") or {}).items() if name not in names}
        write_json_object(path, lineage)
    return path


def record_receipt(run: str | Path, receipt: Mapping[str, Any]) -> Path:
    """Replace the run's execution run summary without re-stamping its provenance.

    The first run summary is written before any episode is played, so an
    interrupted run still records what it attempted. Once episode rows
    exist, their count is a fact about that same execution. Updating it through
    this narrow writer preserves the code revision, environment and wall-clock
    provenance that were stamped when the run began; a recovery pass must not
    masquerade as a new execution merely because it completed the lineage.
    """
    root = run_dir(run)
    path = root / LINEAGE_FILENAME
    with locked(root / LINEAGE_LOCK):
        lineage = read_lineage(path)
        if lineage is None:
            raise RefusedValue(f"{root} has no lineage to attach a run summary to")
        lineage["receipt"] = dict(receipt)
        write_json_object(path, lineage)
    return path


def record_judging(run: str | Path, judged_at: str, package_sha256: str) -> Path:
    """Add one judging to the run's lineage: when it began, which is what the
    report's judging names it by, the engine commit that ran it and whether its
    tree was clean, Evenwhen's version, which names the code where no commit
    is recorded, and the package's fingerprint. What the run records of the code
    that played it, ``code_revision``, stands: a carried run is often judged by
    other code than carried it, and a judged run by other code than played it."""
    root = run_dir(run)
    path = root / LINEAGE_FILENAME
    with locked(root / LINEAGE_LOCK):
        lineage = read_lineage(path)
        if lineage is None:
            raise RefusedValue(f"{root} has no lineage to attach a judging pass to")
        lineage["judgings"] = [*(lineage.get("judgings") or ()),
                               {"judged_at": judged_at,
                                "code_revision": code_revision.capture_code_revision(),
                                "evenwhen": code_revision.capture_environment()["evenwhen"],
                                "package_sha256": package_sha256}]
        write_json_object(path, lineage)
    return path


def judging_of(held: Mapping[str, Any],
               report: Mapping[str, Any]) -> Mapping[str, Any] | None:
    """What the lineage ``held`` records of the judging that wrote ``report``, the
    last the report names; None where it records none."""
    judged = (report.get("judgings") or [{}])[-1].get("judged_at")
    return next((one for one in held.get("judgings") or () if one.get("judged_at") == judged),
                None)


def record_cost(run: str | Path, cost: Mapping[str, Any]) -> Path:
    """Replace what the run's lineage says it cost, without re-stamping its
    provenance: a pass that resumes an earlier one is the same run."""
    root = run_dir(run)
    path = root / LINEAGE_FILENAME
    with locked(root / LINEAGE_LOCK):
        lineage = read_lineage(path)
        if lineage is None:
            raise RefusedValue(f"{root} has no lineage to attach a cost to")
        lineage["cost"] = dict(cost)
        write_json_object(path, lineage)
    return path


def record_grant(
    run: str | Path,
    *,
    cite: Mapping[str, Any],
    reconciliation: Mapping[str, Any] | None = None,
) -> Path:
    """Stamp the grant the run's spend is under into its lineage, keeping
    each earlier grant the run's spend was under.

    A run's lineage is where the rest of its configuration already lives, so
    the grant belongs beside it: a lineage that names every model, every artifact
    sha and the code revision, but not the grant the spend happened under, is
    missing the one field a payer would ask for first. Written through
    this function rather than by reaching into the JSON, for the same reason the
    rest of the lineage is: one writer, one atomic write, no hand-edited keys.

    An estimate may prove too low only after a provider returns usage. A later
    command on the run therefore cites a new grant; overwriting the earlier
    citation would erase the grant that paid for what came before.
    ``prior_approvals`` is an append-only history of those earlier grant
    blocks. A run launched without a grant never calls this and its lineage
    carries no ``grant`` key at all."""
    root = run_dir(run)
    root.mkdir(parents=True, exist_ok=True)
    path = root / LINEAGE_FILENAME
    # Under the same lock as `record_run`, for the same reason: a gate and a
    # settlement can write this block at the same time.
    with locked(root / LINEAGE_LOCK):
        lineage = read_lineage(path) or {"schema": LINEAGE_SCHEMA, "run_dir": str(root)}
        lineage.setdefault("run_id", new_run_id())
        existing = lineage.get("grant")
        entry: dict[str, Any] = {"cited": dict(cite)}
        if isinstance(existing, Mapping):
            history = list(existing.get("prior_approvals") or [])
            if existing.get("cited") != dict(cite):
                previous = {
                    key: value for key, value in existing.items() if key != "prior_approvals"
                }
                history.append(previous)
            elif reconciliation is None and isinstance(existing.get("reconciliation"), Mapping):
                entry["reconciliation"] = dict(existing["reconciliation"])
            if history:
                entry["prior_approvals"] = history
        if reconciliation is not None:
            entry["reconciliation"] = dict(reconciliation)
        lineage["grant"] = entry
        write_json_object(path, lineage)
    return path


def played_identity(held: Mapping[str, Any],
                    episode_schema: str | None) -> dict[str, Any] | None:
    """What played the conversations of the run whose lineage is ``held``: the
    commit and Evenwhen version that played them, the schema they were
    recorded under, ``episode_schema``, and the simulated user's and, on a
    spoken run, the transcriber's model and settings, as its configuration
    records them. Of a run carried from another, it is what the source records
    of what played them, and None where its copy records none."""
    carried = held.get("carried")
    if isinstance(carried, Mapping):
        played = carried.get("played")
        return dict(played) if isinstance(played, Mapping) else None
    config = held.get("config") or {}
    return {"code_revision": held.get("code_revision"),
            "evenwhen": (held.get("environment") or {}).get("evenwhen"),
            "episode_schema": episode_schema,
            "simulated_user": config.get("counterpart"),
            "transcriber": config.get("transcriber")}


def counterpart_reasoning_effort(played: Mapping[str, Any]) -> str:
    """The effort the counterpart's model reasoned at, as ``played``, a run's
    lineage, records its provider's run parameters: ``none`` where it records
    none, since such a run played it without reasoning."""
    config = played.get("config") or {}
    provider = (config.get("counterpart") or {}).get("provider") or {}
    return str(provider.get("reasoning_effort") or NO_REASONING)


def new_run_id() -> str:
    """A ULID: a 26-char Crockford-base32 id — 48-bit millisecond timestamp then 80
    bits of randomness — so ids are globally unique and lexicographically sortable by
    creation time. Stamped once into a run's lineage by ``record_run`` above: a
    run's identity is this id, independent of its directory path, so moving or
    renaming a run breaks nothing. Nothing derived, nothing to reproduce."""
    value = ((int(time.time() * 1000) & ((1 << 48) - 1)) << 80) | int.from_bytes(
        os.urandom(10), "big"
    )
    chars = []
    for _ in range(26):
        chars.append(_CROCKFORD[value & 0x1F])
        value >>= 5
    return "".join(reversed(chars))


def _artifacts(root: Path, mapping: Mapping[str, str | Path | None]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for name, raw in (mapping or {}).items():
        if raw is None:
            continue
        fp = Path(raw)
        if not fp.is_file():
            continue
        out[name] = _entry(root, fp, fp)
    return out


def _entry(root: Path, goes_to: Path, stands_at: Path) -> dict[str, Any]:
    """One artifact as the lineage records it: its path in the run, and the
    sha256 of the bytes at ``stands_at``, with their length for a file only
    ever appended to."""
    relative = _rel(root, goes_to)
    if appended(relative):
        # The length and the sha256 from one read: a row appended between
        # two reads would record a length its sha256 does not cover.
        data = stands_at.read_bytes()
        return {"path": relative, "sha256": hashlib.sha256(data).hexdigest(),
                "bytes": len(data)}
    return {"path": relative, "sha256": sha256_file(stands_at)}


def _rel(root: str | Path, path: str | Path) -> str:
    resolved = Path(path).resolve()
    try:
        return str(resolved.relative_to(Path(root).resolve()))
    except ValueError:
        return str(resolved)
