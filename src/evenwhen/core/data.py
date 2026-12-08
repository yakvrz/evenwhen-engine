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

`prepare_out_dir` makes a command's output directory: new, or an empty one already there.
Nothing here deletes or moves what stands at an output path.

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
import tempfile
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from evenwhen.core.json_contracts import strict_json_loads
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


def occupied(path: str | Path) -> bool:
    """Whether something other than an empty directory stands at ``path``."""
    out_path = Path(path)
    return out_path.exists() and not (out_path.is_dir() and not any(out_path.iterdir()))


class OutDirTaken(Refusal, FileExistsError):
    """A refusal to write a run into a directory something already stands in."""


def out_dir_refusal(path: str | Path) -> OutDirTaken | None:
    """Why ``prepare_out_dir`` would refuse ``path``, or None where it would not: something other
    than an empty directory is there. Reads the disk and changes nothing, so a command can refuse
    before it commits to anything."""
    out_path = Path(path)
    if not occupied(out_path):
        return None
    return OutDirTaken(f"output directory already exists: {out_path}",
                       ". Name a new or empty --out-dir")


def prepare_out_dir(path: str | Path) -> Path:
    """Create ``path`` as a fresh output directory. An empty directory already there is taken as
    it is, as a command refused before writing anything leaves it; anything else there is
    refused (:func:`out_dir_refusal`)."""
    refusal = out_dir_refusal(path)
    if refusal is not None:
        raise refusal
    out_path = Path(path)
    out_path.mkdir(parents=True, exist_ok=True)
    return out_path
