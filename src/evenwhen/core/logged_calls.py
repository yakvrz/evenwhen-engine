"""Reading a call log's rows back as they were written."""
from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any


def count_of(value: Any) -> bool:
    """A token count as a call record holds it: a nonnegative integer."""
    return type(value) is int and value >= 0


def logged_rows(path: Path) -> Iterable[Mapping[str, Any]]:
    """The rows of a call log that can be read: a line that is not a JSON
    object, a torn last line among them, is passed over and the rest kept.
    A row is one line ended by a newline; a line or paragraph separator
    inside a value is part of its row."""
    try:
        lines = path.read_text(encoding="utf-8").split("\n")
    except (OSError, UnicodeDecodeError):
        return
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            yield row
