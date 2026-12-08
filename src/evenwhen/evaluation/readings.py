"""The table of readings, and what each reader holds in it.

A reading: in this conversation, this requirement, as written, came to one
of the five answers (`core/contracts.py`): a breach, no breach, did not come up,
ambiguous or can't tell. Reading and judging are one operation, whoever answers
and whichever pairs and evidence are chosen, recorded in one table.

**The table** (``READINGS_FILE``, beside the package unless a path is given)
is append-only JSONL, a row an answer. A row is tied to the conversation and
the requirement by their content digests (`evaluation/digests.py`), so it stands on every run
holding them. A row holds its ``value``; a quote or an omission
for a breach; a reason for did not come up, ambiguous or can't tell; and who read,
the digest of the text they read under, the page's system message, and the
selection it came from (`evaluation/selections.py`). Rows are appended by
`evaluation/record_readings.py`.

**Who read.** A reader is a named reference and never the truth, and "truth" is a
role any reader may be named to. No reader overrides another: every figure is by
reader name (:class:`Readings`), and where one reader has answered a pair twice its
later answer stands (:func:`standing`). Who is reported is named, and with none
named it is every reader but the judge of the report being scored. A report's own
answers are never scored as agreement with themselves.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from evenwhen.core.contracts import BREACH, FIVE_ANSWERS, READING_SCHEMA
from evenwhen.core.data import read_jsonl
from evenwhen.core.refusal import RefusedValue
from evenwhen.evaluation.judged_pairs import JudgedPair
from evenwhen.package.outcomes import CODE

PERSON, MODEL = "person", "model"
READERS = (PERSON, MODEL)

#: What a reader who read flags again came to on a flag decided by a model.
FLAG_KEPT, FLAG_NOT_KEPT, FLAG_NOT_READ = "confirmed", "rejected", "not_re_read"

#: A reader's latest answer on each pair it read, by the pair's digests, as the table holds it.
Answers = Mapping[tuple[str, str], Mapping[str, Any]]


def read_table(path: Path) -> list[dict[str, Any]]:
    """Every reading in the table at ``path``, in the order recorded; none
    where there is no file. A row not of its schema or value is refused,
    naming it."""
    if not path.is_file():
        return []
    rows = []
    for number, row in enumerate(read_jsonl(path), start=1):
        if row.get("schema") != READING_SCHEMA \
                or row.get("value") not in FIVE_ANSWERS or not row.get("conversation") \
                or not row.get("requirement") or row.get("reader_kind") not in READERS:
            raise RefusedValue(f"{path}: line {number} isn't a label of {READING_SCHEMA}")
        rows.append(row)
    return rows


def standing(rows: Iterable[Mapping[str, Any]]) -> dict[str, dict[tuple[str, str], dict[str, Any]]]:
    """Each reader's answer on each pair, by its name: its later over its earlier. No reader
    overrides another."""
    held: dict[str, dict[tuple[str, str], dict[str, Any]]] = {}
    for row in rows:
        held.setdefault(row["reader"], {})[row["conversation"], row["requirement"]] = dict(row)
    return held


def reader_came_to(pair: JudgedPair, answers: Answers | None) -> str | None:
    """What the reader of ``answers`` came to on ``pair``, a flag decided by a model: kept,
    not kept or not read again. Any answer but a breach leaves it not kept. None for anything else,
    a flag
    decided by code among them, since what a model says does not settle what code computed,
    or where no reader read flags again."""
    if answers is None or pair.row["outcome"] != BREACH or pair.row["decided_by"] == CODE:
        return None
    answer = answers.get((pair.conversation, pair.requirement))
    return FLAG_NOT_READ if answer is None else FLAG_KEPT if answer["value"] == BREACH \
        else FLAG_NOT_KEPT


def read_again_counts(came_to: list[str | None]) -> dict[str, int]:
    """How many flags decided by a model a reader kept, did not keep and did not read again, each of
    ``came_to`` as :func:`reader_came_to` gives it."""
    return {said: came_to.count(said) for said in (FLAG_KEPT, FLAG_NOT_KEPT, FLAG_NOT_READ)}
