"""Env files: the ``KEY=value`` lines a command loads into its environment, never over a value
already set."""
from __future__ import annotations

import os
from collections.abc import Sequence
from pathlib import Path


def load_dotenvs(paths: Sequence[str | Path]) -> None:
    """Load several dotenv files: a later file's value wins over an earlier
    one's, and a value already set over every file's."""
    for path in reversed(list(paths)):
        if Path(path).is_file():
            load_dotenv(path)


def defined_in_dotenv(path: str | Path) -> set[str]:
    """The names a dotenv file defines, read as :func:`load_dotenv` reads
    them; none where there is no such file."""
    dotenv = Path(path)
    if not dotenv.is_file():
        return set()
    return {stripped.split("=", 1)[0].strip()
            for stripped in (line.strip() for line in dotenv.read_text().splitlines())
            if stripped and not stripped.startswith("#") and "=" in stripped}


def load_dotenv(path: str | Path) -> None:
    """Load ``KEY=value`` lines from a dotenv file into ``os.environ`` without
    overwriting values already set. Blank lines, comments, and lines without ``=``
    are skipped; surrounding quotes are stripped."""
    dotenv = Path(path)
    if not dotenv.exists():
        return
    for line in dotenv.read_text().splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))
