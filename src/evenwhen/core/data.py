"""Filesystem I/O primitives for the on-disk artifacts a run reads and
writes: JSONL and JSON files, atomic writes, output-directory setup, and
small per-file metadata helpers.

Two write paths exist on purpose, not by accident. `write_json_object` writes
via temp-file + `os.replace`, so a crash or a concurrent reader never
observes a torn file — required for the documents another command reads back
while a run is still writing, such as the `lineage.json` a run appends to and
`verify` re-reads. `write_json` is the plain, non-atomic sibling for the many
artifacts written once and read afterwards. Reach for the atomic one only when
a torn write would actually be seen by something else.

Reads have the matching split. `read_jsonl` decodes each line through
`json_contracts.strict_json_loads`, because a stage's own written output
must be trustworthy and a malformed line should fail loudly. `read_json_object_or_none`
is the opposite: the tolerant reader for checking whether an *optional*
artifact happens to exist — missing, unreadable, not JSON, or not an object
all collapse to `None` rather than raising. Never use the tolerant reader for
an artifact a stage requires; that belongs on `json_contracts.load_json_object`,
which refuses loudly instead of guessing.

`prepare_out_dir` is the one function here with a real decision in it: when
a forced pass targets a directory that already exists, it always moves what is
there aside to a backup beside it instead of deleting it — no exceptions, no
content sniffing — and refuses while an earlier backup is still there.
Deleting instead leaves the prior deliverable unrecoverable after a crash or
Ctrl-C mid-rerun, and a narrower rule that backs up only directories holding a
report file deletes one whose paid artifacts are already there and whose
report is not written yet; replacing an earlier backup deletes the run it
holds. Paid artifacts are protected by construction: no code path here
deletes what stands at an output path.

What does not belong here: JSON text-level parsing rules and the small
"pull one field out of a dict" accessors shared across payload shapes — those
live in `json_contracts.py`, which this module calls into but never
duplicates. This module deals only in files and directories.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import shutil
import tempfile
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from evenwhen.core.contracts import BILLED_FILE, CALL_LOGS_DIR, LINEAGE_FILE, PASS_ESTIMATES_FILE
from evenwhen.core.json_contracts import strict_json_loads
from evenwhen.core.observer import Observer
from evenwhen.core.refusal import Refusal


@contextmanager
def locked(lock_path: str | Path, *, wait: bool = True) -> Iterator[None]:
    """Hold an exclusive ``flock`` on ``lock_path`` for the block: a read-then-write
    against one file is atomic across threads and processes, which is what two
    shells writing one run root need. The lock file is created if absent, and
    opened to read where it is there: a lock is held on a file that cannot be
    written. Where ``wait`` is false and another holds the lock,
    :class:`BlockingIOError` is raised at once."""
    lock = Path(lock_path)
    if lock.is_file():
        fd = os.open(lock, os.O_RDONLY)
    else:
        lock.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(lock, os.O_WRONLY | os.O_CREAT, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX if wait else fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(fd)
        raise
    try:
        yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def read_jsonl(path: str | Path) -> Iterator[dict[str, Any]]:
    with Path(path).open("r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            stripped = line.strip()
            if not stripped:
                continue
            try:
                value = strict_json_loads(stripped)
            except ValueError as exc:
                raise ValueError(f"{path}:{line_number}: invalid JSONL: {exc}") from exc
            if not isinstance(value, dict):
                raise ValueError(f"{path}:{line_number}: JSONL rows must be objects")
            yield value


def write_jsonl(path: str | Path, rows: Iterable[dict[str, Any]]) -> None:
    output_path = Path(path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")


def write_json_object(path: str | Path, value: dict[str, Any]) -> None:
    # Atomic write: serialize to a unique temp file in the same directory, then
    # os.replace into place. A crash (or a concurrent reader) mid-write sees the
    # prior intact file rather than a truncated/corrupt artifact — a stage's
    # spend gate, `verify` and the rate survey all read these and must never
    # see a torn write. Same-dir temp keeps os.replace atomic (no
    # cross-filesystem rename).
    output_path = Path(path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps(value, indent=2, sort_keys=True) + "\n"
    fd, tmp = tempfile.mkstemp(
        dir=output_path.parent, prefix=f".{output_path.name}.", suffix=".tmp"
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(data)
        os.replace(tmp, output_path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def read_json_object_or_none(path: str | Path) -> dict[str, Any] | None:
    """A JSON object from disk, or None when the file is missing, unreadable, not
    JSON, or not an object. The tolerant reader — for checking whether an optional
    artifact is there, never for one a stage requires (those go through
    ``json_contracts.load_json_object``, which refuses loudly)."""
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_json(path: str | Path, value: Mapping[str, Any]) -> None:
    """Pretty-print a JSON object to ``path`` (indent 2, keys sorted, UTF-8
    preserved). A plain non-atomic write for the many stage artifacts that do
    not need the atomic guarantee of ``write_json_object``."""
    Path(path).write_text(
        json.dumps(value, indent=2, ensure_ascii=False, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def preserve_call_logs(run_dir: str | Path) -> None:
    """Move a run's paid-call logs out of a directory about to be moved aside,
    into one beside it.

    The backup ``prepare_out_dir`` makes is a recovery point, which the
    operator is told to remove once the new pass is what they want; the call
    logs are the record of what was paid, and outlive it. They move whole —
    the ``call_logs`` directory, under a name that says which run and which
    pass it came from — so a reader of the spend finds them where it finds
    every other call log, one directory deep under a ``call_logs`` name.
    Moving rather than copying keeps the preserved logs and the next live
    pass a partition: every paid call is logged in one place a reader can
    find. The run's lineage is copied beside them, so what the pass spent
    stays named by its run id, and what grants billed of it and what its
    passes were estimated at move with them, so each is read beside the
    spend it accounts for."""
    logs = Path(run_dir) / CALL_LOGS_DIR
    root = Path(run_dir).parent
    if not logs.is_dir() or not any(p.is_file() and p.stat().st_size for p in logs.glob("*.jsonl")):
        return
    n = 1
    dest = root / f"{Path(run_dir).name}.replaced{n}"
    while dest.exists():
        n += 1
        dest = root / f"{Path(run_dir).name}.replaced{n}"
    dest.mkdir(parents=True, exist_ok=True)
    logs.rename(dest / CALL_LOGS_DIR)
    for kept in (BILLED_FILE, PASS_ESTIMATES_FILE):
        if (Path(run_dir) / kept).is_file():
            (Path(run_dir) / kept).rename(dest / kept)
    if (Path(run_dir) / LINEAGE_FILE).is_file():
        shutil.copy2(Path(run_dir) / LINEAGE_FILE, dest / LINEAGE_FILE)


def backup_path(stage_dir: str | Path) -> Path:
    """Where ``prepare_out_dir`` rolls ``stage_dir`` aside when a forced re-run
    replaces it. Hidden name (leading dot) so run discovery — which prunes
    dot-dirs — never surfaces the backup as a phantom run.

    A function rather than a literal at the writer because a reader needs the
    same answer: a run's replaced pass keeps its artifacts here and nowhere
    else, so an instrument reading the run's whole spend has to be able to name
    it. One spelling, two callers."""
    out = Path(stage_dir)
    return out.parent / f".{out.name}{_BACKUP_SUFFIX}"


_BACKUP_SUFFIX = ".backup"


def is_backup(name: str) -> bool:
    """Whether a directory of this name is the backup :func:`backup_path`
    names."""
    return name.startswith(".") and name.endswith(_BACKUP_SUFFIX)


def occupied(path: str | Path) -> bool:
    """Whether something other than an empty directory stands at ``path``."""
    out_path = Path(path)
    return out_path.exists() and not (out_path.is_dir() and not any(out_path.iterdir()))


class OutDirTaken(Refusal, FileExistsError):
    """A refusal to write a run into a directory something already stands in."""


def out_dir_refusal(path: str | Path, *, force: bool) -> OutDirTaken | None:
    """Why ``prepare_out_dir`` would refuse ``path``, or None where it would
    not: something other than an empty directory is there, and ``force`` is
    not given, or it is, and an earlier backup still stands where this one
    would go. Reads the disk and changes nothing, so a command can refuse
    before it commits to anything."""
    out_path = Path(path)
    if not occupied(out_path):
        return None
    if not force:
        return OutDirTaken(f"output directory already exists: {out_path}",
                           ". Name a new --out-dir, or pass --force to move what's there aside to "
                           "a backup next to it")
    backup = backup_path(out_path)
    if backup.exists():
        return OutDirTaken(
            f"{out_path} already exists, and a backup of what was there before is at {backup}, "
            "which is never replaced or deleted",
            f". Move {backup} away or remove it once you're done with it, then run again",
            cli_statement=f"{out_path} already exists, and a backup from an earlier --force run "
            f"is at {backup}. --force only moves existing files aside if no backup exists, and "
            "never deletes one")
    return None


def prepare_out_dir(path: str | Path, *, force: bool, observer: Observer) -> Path:
    """Create ``path`` as a fresh output directory. An empty directory already there
    is taken as it is, as a command refused before writing anything leaves it.
    Anything else there is refused, unless ``force``: then it is moved aside to
    its backup (:func:`backup_path`), its call logs first carried out
    beside it (:func:`preserve_call_logs`), and refused where an earlier backup
    still stands there (:func:`out_dir_refusal`).

    Safety: forcing must never destroy anything under a run root. An ``rmtree``
    of the target keyed on which report it holds would delete a directory holding
    real spend — the played episodes — whose report is not
    written yet; and a wipe before a long run leaves the deliverable gone for the
    whole runtime, where a Ctrl-C or crash loses it. There is no delete branch: the
    backup is the only path, for anything there, regardless of what it holds,
    and a backup is never replaced — a run directory is always rolled aside,
    never erased. That also protects a ``.staged`` file (an aborted pass's
    episodes) from the next forced pass."""
    out_path = Path(path)
    refusal = out_dir_refusal(out_path, force=force)
    if refusal is not None:
        raise refusal
    if occupied(out_path):
        backup = backup_path(out_path)
        if out_path.is_dir():
            # A paid call's log outlives the backup, which the operator is
            # told to remove, so it is carried out before the directory is
            # rolled aside.
            preserve_call_logs(out_path)
        shutil.move(str(out_path), str(backup))
        # The note names what happened, not the flag, so it stays true
        # for a caller that replaces the directory without being forced.
        observer.status(
            f"note: {out_path} is being rewritten. Its earlier contents are kept at {backup}, not "
            "deleted, in case this run is interrupted", quotes=False,
            advice=". Remove the backup once you're happy with the new output: another --force "
            f"run into {out_path} is refused while it exists.")
        # Made afresh where it was moved from: a directory another command
        # made there since is that command's, never taken as this one's.
        try:
            out_path.mkdir()
        except FileExistsError:
            raise FileExistsError(
                f"{out_path} was created by another command while this one moved the old contents "
                f"aside to {backup}") from None
        return out_path
    out_path.mkdir(parents=True, exist_ok=True)
    return out_path
