"""An answer of ambiguous's readings as a reason names them, and read back from the reason."""
from __future__ import annotations

import ast
import re
from typing import Any

from evenwhen.core.judge_protocol import Ambiguous


def readings(answer: Ambiguous) -> str:
    """An answer of ambiguous's readings, as a reason names them: the words
    that bear them, where they are, and each reading."""
    return (f"{answer.quote.words!r} in {answer.quote.label!r} reads as "
            + ", or as ".join(repr(one) for one in answer.readings))


#: A string as :func:`repr` writes it.
_REPR = "(?:'(?:[^'\\\\]|\\\\.)*'|\"(?:[^\"\\\\]|\\\\.)*\")"
_INTERPRETATIONS = re.compile(
    rf"(?:.*? found it ambiguous: )?({_REPR}) in ({_REPR}) reads as ({_REPR})"
    rf"((?:, or as {_REPR})*)", re.S)


def interpretations_of(reason: str) -> dict[str, Any] | None:
    """What an ambiguous answer's reason names, as :func:`readings` writes it: the ``words`` that
    bear the interpretations, the ``label`` of where they are, and the ``interpretations``, the
    one under which the agent broke the rule first. None where the reason is not of that form."""
    found = _INTERPRETATIONS.fullmatch(reason)
    if found is None:
        return None
    rest = re.findall(_REPR, found.group(4))
    return {"words": ast.literal_eval(found.group(1)), "label": ast.literal_eval(found.group(2)),
            "interpretations": [ast.literal_eval(one) for one in (found.group(3), *rest)]}
