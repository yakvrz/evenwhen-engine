"""A run's call-log rows, read from every ``call_logs/<stage>.jsonl`` under a directory and
grouped by stage, and the name a table shows a stage under."""
from __future__ import annotations

import os
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from evenwhen.core.contracts import (
    BRIEF_CHECK_STAGE,
    CALL_LOGS_DIR,
    CALL_RECORD_SCHEMA,
    COUNTERPART_STAGE,
)
from evenwhen.core.data import read_jsonl


def _call_logs(root_path: Path) -> list[Path]:
    """Every call log under ``root_path``, once each by resolved path. A run keeps each stage's
    log in its own ``call_logs/`` directory, so every call log under a root is found by that
    name."""
    logs: list[Path] = []
    seen: set[Path] = set()
    for path in sorted(root_path.rglob(f"{CALL_LOGS_DIR}/*.jsonl")):
        if path.is_file() and path.resolve() not in seen:
            seen.add(path.resolve())
            logs.append(path)
    return logs


def _grouped_rows(root_path: Path, logs: Iterable[Path]) -> dict[str, list[dict[str, Any]]]:
    """The logs' rows grouped by their own ``stage`` field rather than the filename, so the
    grouping holds when one stage's logs are split across more than one run subdirectory.
    ``unit_id`` values are scoped to their call-log path because they are local to a run:
    repeated runs reuse the same logical ids and must not be counted as retries of one another.
    An empty log contributes no rows."""
    grouped: dict[str, list[dict[str, Any]]] = {}
    for path in logs:
        log_name = os.path.relpath(path, root_path)
        for row in read_jsonl(path):
            if row.get("schema") != CALL_RECORD_SCHEMA:
                raise ValueError(
                    f"{path}: call log row has schema {row.get('schema')!r}, but this version "
                    f"reads {CALL_RECORD_SCHEMA!r}")
            stage, unit_id = row.get("stage"), row.get("unit_id")
            if not isinstance(stage, str) or not stage or not isinstance(unit_id, str) \
                    or not unit_id:
                raise ValueError(f"{path}: call log row is missing a string 'stage' or 'unit_id'")
            grouped.setdefault(stage, []).append({**row, "unit_id": f"{log_name}:{unit_id}"})
    return grouped


def discover_call_records(root: str | Path) -> dict[str, list[dict[str, Any]]]:
    """Every call-log row under ``root``, grouped by stage."""
    root_path = Path(root)
    return _grouped_rows(root_path, _call_logs(root_path))


#: What a table calls a stage whose stored name a reader wouldn't recognize. Call logs and JSON
#: keep the stored name.
_STAGE_LABELS = {COUNTERPART_STAGE: "simulated user", BRIEF_CHECK_STAGE: "brief check"}


def stage_label(stage: str) -> str:
    """A stage as a table shows it, ``simulated user`` or ``judge``."""
    return _STAGE_LABELS.get(stage, stage)
