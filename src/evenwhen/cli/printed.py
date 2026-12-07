"""What a job tells the command line, printed: its status lines on standard error, whatever they
may quote, and its output on standard output."""
from __future__ import annotations

import sys


class Printed:
    """The observer of a job the command line runs."""

    def status(self, text: str, *, quotes: bool, advice: str = "",
               cli_statement: str | None = None) -> None:
        print((text if cli_statement is None else cli_statement) + advice, file=sys.stderr,
              flush=True)

    def output(self, text: str) -> None:
        print(text)


PRINTED = Printed()

