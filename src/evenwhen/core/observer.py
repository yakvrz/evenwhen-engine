"""Where a job's messages go: the lines an operator reads as the job runs (its notes, warnings
and progress) and the output it hands back as text. The command line prints the first on
standard error and the second on standard output; another caller collects them or passes
them on.

Each line says whether it may quote what a conversation, a package or the operator's own systems
hold: what the agent or the simulated user said, the package's rules, scenarios, tools and what
its code raised, or what the agent's address and hooks answered. A line that may not holds only
what the engine itself states: counts, prices, times, paths, settings and the names of models,
so a caller that keeps that content out of its logs can log it.

A line that advises comes in the same two parts as a refusal's message
(:class:`~evenwhen.core.refusal.Refusal`): the statement, which names no command and no option of
one, and the advice, what to do as Evenwhen's command line types it. The command line prints the
two together; another caller may show the statement alone.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class Message:
    """A status line in its parts, for code that words a line its caller says: the statement,
    the advice and the statement as the command line words it, as :meth:`Observer.status`
    takes them."""

    statement: str
    advice: str = ""
    cli_statement: str | None = None

    @property
    def cli_text(self) -> str:
        """The whole line as the command line prints it."""
        return (self.statement if self.cli_statement is None else self.cli_statement) + self.advice


class Observer(Protocol):
    """What a job tells its caller as it runs."""

    def status(self, text: str, *, quotes: bool, advice: str = "",
               cli_statement: str | None = None) -> None:
        """A line for the operator: a note, a warning, progress, or what was written where;
        ``quotes`` true where it may quote a conversation, a package or the operator's
        systems, and false where it holds nothing of them. ``text`` is the statement;
        ``advice`` what to do as the command line types it, beginning with the punctuation that
        joins it to the statement; ``cli_statement`` the statement as the command line words
        it, where that names an option ``text`` leaves out."""

    def output(self, text: str) -> None:
        """The job's output, such as its summary as JSON."""
