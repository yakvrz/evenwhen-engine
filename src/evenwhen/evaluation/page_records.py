"""The records at the end as a page shows them: only the fields the episode
changed, a record in a list it left as at the start as a line saying so, or a
line saying they are the same as at the start.
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from evenwhen.authoring.values import NOTHING, plain, written
from evenwhen.core.report_format import listed
from evenwhen.evaluation.page_text import lines_of

#: What the records at the end give, in its place, for a record in a list
#: the episode left as at the start, where the list holds as many as it did.
AS_AT_THE_START = "(As at the start.)"

#: What the records at the end are given as where they are the same as at
#: the start.
SAME_RECORDS = "(The same as the records at the start.)"

#: What closes the records at the end where they give only what the episode
#: changed.
OTHERWISE_SAME = "(Everything else is as at the start.)"

#: What the records at the end say of the fields the episode left holding
#: nothing.
EMPTIED = "(Holding nothing at the end: {names}.)"


def held(records: str) -> tuple[str, ...]:
    """What a model may quote of records as the page shows them: their
    lines, and none where they hold nothing."""
    return () if records == NOTHING else lines_of(records)


def end_shown(start: Any, end: Any) -> tuple[str, tuple[str, ...]]:
    """The records at the end as the page shows them, and the texts a quote
    may be taken from: a line where they are written as the records at the
    start; else, where both are records, only the fields the episode changed,
    a changed list of records that holds as many as at the start giving each
    record left as at the start as a line saying so, in its place
    (:func:`_list_shown`), a line naming the fields it left holding nothing,
    and a line saying the rest is as at the start; else the records whole.
    Every line of the records at the end may be quoted, those the page leaves
    as at the start among them."""
    at_the_start, at_the_end = written(start), written(end)
    if at_the_end == at_the_start:
        return SAME_RECORDS, ()
    before, after = plain(start), plain(end)
    if not isinstance(before, Mapping) or not isinstance(after, Mapping):
        return at_the_end, held(at_the_end)
    changed = {name: one for name, one in after.items() if before.get(name) != one}
    emptied = [name for name in [*changed, *(name for name in before if name not in after)]
               if written({name: before.get(name)}) != NOTHING
               and written({name: after.get(name)}) == NOTHING]
    shown = [written({name: _list_shown(before.get(name), one) for name, one in changed.items()
                      if name not in emptied})]
    shown = [one for one in shown if one != NOTHING]
    if emptied:
        shown.append(EMPTIED.format(names=listed([str(name) for name in emptied])))
    shown.append(OTHERWISE_SAME)
    return "\n".join(shown), held(at_the_end)


def _list_shown(before: Any, after: Any) -> Any:
    """A changed value as the records at the end give it: a list of records
    holding as many as at the start with each record left as at the start
    as :data:`AS_AT_THE_START`, in its place; anything else as it is."""
    if (isinstance(before, list) and isinstance(after, list) and len(before) == len(after)
            and after and all(isinstance(one, Mapping) for one in after)):
        return [AS_AT_THE_START if one == was else one
                for was, one in zip(before, after, strict=True)]
    return after
