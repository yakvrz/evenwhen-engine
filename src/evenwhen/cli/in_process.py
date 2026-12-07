"""The ``evenwhen`` command as the lab runs it: every command, with Evenwhen's side built in the
engine's process (:func:`~evenwhen.jobs.in_process.services`)."""
from __future__ import annotations

from evenwhen.cli import main as command
from evenwhen.jobs.in_process import services


def entrypoint() -> None:
    """The executable's entry point, as :func:`evenwhen.cli.main.entrypoint` owns it."""
    command.entrypoint(services())
