"""What Evenwhen refuses: a deliberate stop whose message is the whole of what the operator is
told. The message comes in two parts: the statement, what was refused, which names no command and
no option of one; and the advice, what to do about it as Evenwhen's command line types it. The
command line prints a refusal's :attr:`~Refusal.cli_text` alone; any other error is printed
with its class and the hint to set ``EVENWHEN_DEBUG``. A refusal's ``str()`` is its statement, so
a caller that has no use for the command line's advice passes on the statement as it is."""
from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from evenwhen.core.unfinished import Unfinished


class Refusal(Exception):
    """A deliberate stop. ``statement`` says what was refused and why; ``advice``, what to do
    about it as the command line types it, beginning with the punctuation that joins it to the
    statement. ``cli_statement`` is the statement as the command line words it, where that
    names an option the statement leaves out. ``unfinished`` says how the run it stopped can be
    finished from its files, where it stopped a run's judging once its conversations were
    recorded; None for any other."""

    unfinished: Unfinished | None = None

    def __init__(self, statement: str = "", advice: str = "", *,
                 cli_statement: str | None = None) -> None:
        super().__init__(statement)
        self.statement = statement
        self.advice = advice
        self.cli_statement = statement if cli_statement is None else cli_statement

    @property
    def cli_text(self) -> str:
        """The whole message as the command line prints it."""
        return self.cli_statement + self.advice


class RefusedValue(Refusal, ValueError):
    """A refusal of what was given: an option, a file, a run or a package
    that is not as the command needs it."""


def cli_text_of(exc: BaseException) -> str:
    """What the command line prints of ``exc``: a refusal's message with its advice
    (:attr:`Refusal.cli_text`), and any other error as it is."""
    return exc.cli_text if isinstance(exc, Refusal) else str(exc)


def as_refusal(exc: BaseException) -> Refusal:
    """``exc`` as a :class:`Refusal`: with its parts, and how the run it stopped is finished,
    where it is one, and its text as the statement where it is not."""
    if isinstance(exc, Refusal):
        refusal = Refusal(exc.statement, exc.advice, cli_statement=exc.cli_statement)
        refusal.unfinished = exc.unfinished
        return refusal
    return Refusal(str(exc))
