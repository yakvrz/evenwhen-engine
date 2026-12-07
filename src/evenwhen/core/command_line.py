"""The commands a refusal, a note or an advice tells the operator to run, as the operator types
them."""
from __future__ import annotations

import re
import shlex
from collections.abc import Sequence

#: A word that stands for a value the operator gives.
_PLACEHOLDER = re.compile(r"<[^<>]+>")


def command(argv: Sequence[str]) -> str:
    """The command line ``argv`` as the operator types it (:func:`typed`)."""
    return " ".join(typed(one) for one in argv)


def typed(word: str) -> str:
    """A word of a command line as the operator types it: quoted for a shell, but for a
    placeholder such as ``<package>``, which stands for what they type in its place."""
    return word if _PLACEHOLDER.fullmatch(word) else shlex.quote(word)
