"""The commands a refusal, a note or an advice tells the operator to run, in the options of the
command line they run: the engine's own, or those of a caller whose command line spells some of the
engine's options its own way and leaves others out
(:attr:`~evenwhen.jobs.services.Services.command_line`), while one of its commands runs
(:func:`spelled_by`)."""
from __future__ import annotations

import contextlib
import re
import shlex
from collections.abc import Callable, Iterator, Sequence

#: How a caller's command line spells a command line, or some options of one, that the engine
#: words in its own options: empty where it offers none of them.
Spelling = Callable[[Sequence[str]], list[str]]

#: A word that stands for a value the operator gives.
_PLACEHOLDER = re.compile(r"<[^<>]+>")

_spellings: list[Spelling] = []


@contextlib.contextmanager
def spelled_by(spelling: Spelling | None) -> Iterator[None]:
    """Spell each command named while the block runs by ``spelling``, by the engine's own
    options where it is None."""
    if spelling is None:
        yield
        return
    _spellings.append(spelling)
    try:
        yield
    finally:
        _spellings.pop()


def spelled(argv: Sequence[str]) -> list[str]:
    """``argv``, a command line or some options of one in the engine's spelling, as the
    operator's command line spells it."""
    return _spellings[-1](argv) if _spellings else list(argv)


def command(argv: Sequence[str]) -> str:
    """The command line ``argv`` as the operator types it (:func:`typed`)."""
    return " ".join(typed(one) for one in spelled(argv))


def typed(word: str) -> str:
    """A word of a command line as the operator types it: quoted for a shell, but for a
    placeholder such as ``<package>``, which stands for what they type in its place."""
    return word if _PLACEHOLDER.fullmatch(word) else shlex.quote(word)
