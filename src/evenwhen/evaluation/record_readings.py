"""What a second pass's model answered on its pages, appended to the run's table of readings
(:func:`record_pass`), each row naming the ``run`` and the ``page`` it came from."""
from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, NamedTuple

from evenwhen.core.contracts import BREACH, READING_SCHEMA
from evenwhen.core.data import locked
from evenwhen.evaluation.readings import MODEL, read_table
from evenwhen.evaluation.selections import append, every_pair, record_selection
from evenwhen.package.outcomes import Outcome
from evenwhen.package.running import Fault


def _said_on_the_page(found: Outcome) -> dict[str, Any]:
    """What a model's outcome on a page says, as a row of the table holds it: its value,
    with the quote or omission of a breach, or the numbers of the moments it found broken,
    or the reason it left it on any other answer than no breach. What code would add beside
    the page is no part of what it said."""
    verdict = found.verdict
    broken = [one.stated["moment"] for one in found.moments if one.answer == BREACH]
    if found.outcome == BREACH and broken:
        return {"value": BREACH, "moments": broken}
    if found.outcome == BREACH and verdict is not None:
        return {"value": BREACH, **({"quote": verdict.quote.words} if verdict.quote is not None
                                    else {"omission": verdict.omitted})}
    return {"value": found.outcome, **({"reason": found.reason} if found.reason else {})}


class Answered(NamedTuple):
    """One pair a judging pass put to a model: its digests, who it was put to, as
    the table names them, and what the model came to on its page; None where it has not
    answered yet."""

    conversation: str
    requirement: str
    reader: str
    found: Outcome | Fault | None


def record_pass(table: Path, run_id: str, selection: Mapping[str, Any] | None,
                answered: Sequence[Answered], version: str) -> dict[str, int]:
    """Append what a judging pass of the run ``run_id`` answered to the table, one row a
    pair, under ``selection``, or, with none, a selection of its own of every pair it put
    to a model, each naming the judge's ``version`` it answered under. A page that got no real
    answer, or that faulted, is no answer and has no row. A row the table holds already, the
    same reader's same answer to the same page of the same run, is not appended again. How many
    rows each reader was recorded with."""
    if not answered:
        return {}
    chosen = selection if selection is not None else every_pair(
        (one.conversation, one.requirement) for one in answered)
    rows = [{"schema": READING_SCHEMA, "conversation": one.conversation,
             "requirement": one.requirement, **_said_on_the_page(one.found),
             "reader_kind": MODEL, "reader": one.reader, "instructions": version,
             "selection": chosen["id"], "run": run_id, "page": one.found.asked[-1]}
            for one in answered if isinstance(one.found, Outcome) and not one.found.no_answer]
    record_selection(table, chosen)
    with locked(table):
        held = {_same_answer(row) for row in read_table(table)}
        fresh = [row for row in rows if _same_answer(row) not in held]
        if fresh:
            append(table, fresh)
    return dict(Counter(row["reader"] for row in fresh))


def _same_answer(row: Mapping[str, Any]) -> tuple[Any, ...]:
    return tuple(row.get(field) for field in ("reader", "run", "conversation", "requirement",
                                              "page", "value"))
