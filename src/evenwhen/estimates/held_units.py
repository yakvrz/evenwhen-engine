"""What sizes the most Evenwhen's service holds for one unit of a run or of a judging pass while
it serves it: each kind of unit the work will issue, with the most input tokens its longest
prompt can report (:func:`~evenwhen.core.price_limit.most_tokens_of`), and for a call the
seconds it can be allowed. The service prices each at the unit's fee and the most its model
call can cost, and states the largest beside the likely price
(:func:`~evenwhen.estimates.ceiling.with_the_ceiling`)."""
from __future__ import annotations

from collections.abc import Mapping

from evenwhen.core.price_limit import most_tokens_of
from evenwhen.estimates.ceiling import CALL, HEARD
from evenwhen.estimates.pages import CHARACTERS_PER_TOKEN


def units(issued: Mapping[str, bool], *, prompt_tokens: float, call_seconds: int = 0,
          heard_seconds: float = 0.0) -> dict[str, dict[str, int]]:
    """Each unit ``issued`` says the work issues, by its name (`estimates/ceiling.py`), sized: a
    call by ``call_seconds``, the most it can be allowed; every other by its prompt at
    ``prompt_tokens``, the longest the work sends, in tokens at
    :data:`~evenwhen.estimates.pages.CHARACTERS_PER_TOKEN` characters each, a rule heard with
    ``heard_seconds`` of recording besides."""
    text = round(prompt_tokens * CHARACTERS_PER_TOKEN)
    held: dict[str, dict[str, int]] = {}
    for unit, issues in issued.items():
        if not issues:
            continue
        held[unit] = ({"seconds": call_seconds} if unit == CALL else
                      {"input_tokens": most_tokens_of(text,
                                                      heard_seconds if unit == HEARD else None)})
    return held
