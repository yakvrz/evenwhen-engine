"""An observer that keeps what a job tells it."""
from __future__ import annotations


class Collected:
    """An observer that keeps what it is told, in order, each as ``(kind, text)`` with kind
    ``status`` or ``output``, a status line as the command line prints it, statement and advice
    together; each status line with whether it may quote what a conversation, a package or the
    operator's systems hold; and each status line's statement alone."""

    def __init__(self) -> None:
        self.told: list[tuple[str, str]] = []
        self.marked: list[tuple[str, bool]] = []
        self.stated: list[str] = []

    def status(self, text: str, *, quotes: bool, advice: str = "",
               cli_statement: str | None = None) -> None:
        assert isinstance(quotes, bool)
        printed = (text if cli_statement is None else cli_statement) + advice
        self.told.append(("status", printed))
        self.marked.append((printed, quotes))
        self.stated.append(text)

    def output(self, text: str) -> None:
        self.told.append(("output", text))

    def statuses(self) -> str:
        """Every status line, joined by newlines."""
        return "\n".join(text for kind, text in self.told if kind == "status")

    def outputs(self) -> str:
        """Every output, joined by newlines."""
        return "\n".join(text for kind, text in self.told if kind == "output")
