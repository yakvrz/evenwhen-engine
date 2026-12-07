"""The ``evenwhen`` command, called in the test's process: the command line's dispatch
(:func:`evenwhen.cli.main.main`)."""
from __future__ import annotations

from typing import Any

from evenwhen.cli.main import main as dispatch
from evenwhen.jobs.in_process import services


def main(argv: list[str] | None = None, **kwargs: Any) -> int:
    """Dispatch the command ``argv`` names, as ``evenwhen`` does."""
    return dispatch(argv, services=services(), **kwargs)
