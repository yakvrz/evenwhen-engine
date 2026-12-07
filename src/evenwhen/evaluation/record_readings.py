"""Appending readings to the table: what a reader handed back, a person's mark on one flag,
and what a judging pass's models answered on their pages.

A judging pass appends what its models answered on their pages (:func:`record_pass`), each row
naming too the ``run`` and the ``page`` it came from; a person's page or a coding agent's reply
is appended by ``label --record`` (:func:`record`); and a person's mark on one flag by ``label
--mark`` (:func:`record_mark`).
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, NamedTuple

from evenwhen.core.contracts import (
    AMBIGUOUS,
    BREACH,
    CANT_TELL,
    DID_NOT_COME_UP,
    FIVE_ANSWERS,
    NO_BREACH,
    READING_SCHEMA,
)
from evenwhen.core.data import locked
from evenwhen.core.json_contracts import load_json_object
from evenwhen.core.refusal import RefusedValue
from evenwhen.evaluation.judged_pairs import JudgedPair
from evenwhen.evaluation.readings import MODEL, PERSON, READERS, read_table
from evenwhen.evaluation.selections import (
    KEPT,
    append,
    chosen_pairs,
    drawn_pairs,
    every_pair,
    read_selections,
    record_selection,
)
from evenwhen.package.outcomes import Outcome
from evenwhen.package.running import Fault

#: What a reader hands back, a person's page saving it and a coding agent replying it.
GIVEN_SCHEMA = "evenwhen.readings_given.v4"
GIVEN_FILE = "labels_given.json"

#: What a person marks a flag as (``label --mark``), and the answer each is recorded as.
MARKS = {"confirmed": BREACH, "false": NO_BREACH}


def _refuse_misshapen(one: Any, at: str) -> None:
    """Refuse a reading not of its shape: a breach holds a quote or an omission,
    did not come up, ambiguous and can't tell a reason, and no breach nothing
    more."""
    if not isinstance(one, Mapping) or one.get("value") not in FIVE_ANSWERS:
        raise RefusedValue(f"{at}: a label's value must be {' or '.join(FIVE_ANSWERS)}, not "
                           f"{one.get('value') if isinstance(one, Mapping) else one!r}")
    said = {key for key in one if key not in ("conversation", "requirement", "value")}
    filled = {key for key in said if isinstance(one[key], str) and one[key].strip()}
    if one["value"] == BREACH and (filled != said or said not in ({"quote"}, {"omission"})):
        raise RefusedValue(f"{at}: a label of breach needs the quote that shows it, or an omission "
                           "saying what was left out and where it was due")
    if one["value"] == NO_BREACH and said:
        raise RefusedValue(f"{at}: a label of no breach has no other fields")
    if (one["value"] in (DID_NOT_COME_UP, AMBIGUOUS, CANT_TELL)
            and (filled != {"reason"} or said != filled)):
        raise RefusedValue(f"{at}: a label of {one['value']} needs a reason and no other fields")


def read_given(path: Path, selections: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    """What a reader handed back at ``path``. Refused, naming what: another
    schema, a selection not recorded beside the table, a reading of a pair it
    did not draw, two of one pair, and a reading not of its shape."""
    held = load_json_object(path, str(path))
    if held.get("schema") != GIVEN_SCHEMA:
        raise RefusedValue(f"{path} has a different schema, {held.get('schema')!r}. This version "
                           f"of Evenwhen reads {GIVEN_SCHEMA}")
    if not isinstance(held.get("instructions"), str) or len(held["instructions"]) != 64:
        raise RefusedValue(f"{path} has no digest of the instructions it was labelled under")
    selection = selections.get(str(held.get("selection")))
    if selection is None:
        raise RefusedValue(f"{path} answers sample {held.get('selection')!r}, and no sample with "
                           "that id is recorded with this table")
    drawn = {(one["conversation"], one["requirement"]) for one in drawn_pairs(selection)}
    rows = held.get("readings")
    if not isinstance(rows, list) or not rows:
        raise RefusedValue(f"{path} has no labels")
    seen: set[tuple[str, str]] = set()
    for number, one in enumerate(rows, start=1):
        at = f"{path}: label {number}"
        _refuse_misshapen(one, at)
        pair = (str(one.get("conversation")), str(one.get("requirement")))
        if pair not in drawn:
            raise RefusedValue(f"{at} is for a pair that isn't in the sample")
        if pair in seen:
            raise RefusedValue(f"{at} is a second label on the same pair: keep one")
        seen.add(pair)
    return held


def record(paths: Sequence[Path], table: Path, by: str, reader: str) -> dict[str, Any]:
    """Append each reading handed back at ``paths`` to the table. Nothing is
    written until every file is read. What was recorded, in counts."""
    if not by.strip():
        raise RefusedValue("who labelled can't be left empty",
                           cli_statement="--by can't be empty: give the name of whoever labelled")
    if reader not in READERS:
        raise RefusedValue(f"an annotator must be {' or '.join(READERS)}, not {reader!r}")
    selections = read_selections(table)
    held = [read_given(Path(path), selections) for path in paths]
    readings = [{"schema": READING_SCHEMA, **row, "reader_kind": reader, "reader": by.strip(),
                 "instructions": one["instructions"], "selection": one["selection"]}
                for one in held for row in one["readings"]]
    with locked(table):
        append(table, readings)
    counted = {value: sum(1 for one in readings if one["value"] == value)
               for value in FIVE_ANSWERS}
    return {"readings": len(readings), **counted}


def record_mark(table: Path, pair: JudgedPair, mark: str, by: str) -> None:
    """Append a person's mark on the flag ``pair`` holds to the table, as that person's label on
    its pair: confirmed is a breach, resting on what the flag rests on, and false is no breach. It
    holds no digest of a text, since the person read no prompt. Its sample is that one pair, chosen
    because it was flagged, so a figure over the judge's flags may rest on it and one over every
    pair may not. Nothing else is written, and no result reads this label unless a command names
    this person, as ``calibrate`` does by default, as one more annotator."""
    if not by.strip():
        raise RefusedValue("who marked the flag can't be left empty",
                           cli_statement="--by can't be empty: give the name of whoever marked "
                           "the flag")
    at = (pair.conversation, pair.requirement)
    selection = chosen_pairs(KEPT, [at], [at])
    record_selection(table, selection)
    flag = next(iter(pair.row["flags"]), {})
    rests_on = ({"quote": flag["quote"]["words"]} if "quote" in flag
                else {"omission": flag["omitted"]} if "omitted" in flag
                else {"moments": [one["moment"]["moment"] for one in pair.row["flags"]
                                  if "moment" in one]} if "moment" in flag else {})
    with locked(table):
        append(table, [{"schema": READING_SCHEMA, "conversation": pair.conversation,
                        "requirement": pair.requirement, "value": MARKS[mark],
                        **(rests_on if MARKS[mark] == BREACH else {}), "reader_kind": PERSON,
                        "reader": by.strip(), "selection": selection["id"]}])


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
    same reader's same answer to the same page of the same run, is not appended again, so
    judging a run again from the answers kept beside it gives no second pass. How many rows
    each reader was recorded with."""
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
