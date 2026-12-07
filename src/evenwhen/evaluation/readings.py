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

from collections.abc import Collection, Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any, NamedTuple

from evenwhen.core.contracts import BREACH, FIVE_ANSWERS, READABLE_READING_SCHEMAS, READING_SCHEMA
from evenwhen.core.data import read_jsonl
from evenwhen.core.refusal import RefusedValue
from evenwhen.core.report_format import listed
from evenwhen.evaluation.judged_pairs import JudgedPair
from evenwhen.evaluation.selections import BLIND, read_selections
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
        if row.get("schema") not in READABLE_READING_SCHEMAS \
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


def answers_of(reader: str, tables: Sequence[Path]) -> dict[tuple[str, str], dict[str, Any]]:
    """What ``reader`` answered on each pair in ``tables``, its later over its earlier
    (:func:`standing`), a table named later coming later. A table may hold another reader's
    rows and none of this one's, since a report's other readers are named in the same list.
    Refused where a path holds no table, or no table holds a row by that reader: a mistyped
    name or path would otherwise read as flags nobody read."""
    rows: list[dict[str, Any]] = []
    for table in tables:
        if not table.is_file():
            raise RefusedValue(f"there's no label table at {table}",
                               cli_statement=f"--labels names {table}, but there's no table "
                               "there")
        rows += read_table(table)
    held = standing(rows)
    if reader not in held:
        there = (f"{', '.join(map(str, tables))}. The annotators there are "
                 f"{', '.join(map(repr, sorted(held))) or 'none'}")
        raise RefusedValue(f"{reader!r} isn't an annotator in {there}",
                           cli_statement=f"--second-pass {reader!r} isn't an annotator in "
                           f"{there}")
    return held[reader]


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


def chance_of(pair: tuple[str, str], selections: Iterable[Mapping[str, Any]]) -> float:
    """The probability that any of ``selections``, independent draws, chose
    ``pair``."""
    missed = 1.0
    for selection in selections:
        missed *= 1 - selection["at"].get(pair, 0.0)
    return 1 - missed


class Read(NamedTuple):
    """One reader's answer on a judged pair, with what scoring it needs: the
    probability its pair had of being read by that reader, whether a selection
    blind to what a judge came to could have chosen it, and its stratum."""

    reading: Mapping[str, Any]
    probability: float
    blind: bool
    stratum: str


class Readings:
    """What the tables at ``tables`` hold, reader by reader, a table named later coming later,
    joined with the selections beside each. ``references`` names the readers to report; a name
    the tables do not hold is refused, saying which they do. With none named, a report is
    scored against every reader but its own judge (:meth:`reported_for`)."""

    def __init__(self, tables: Sequence[Path], references: Sequence[str] = ()) -> None:
        self.tables = list(tables)
        self.rows = [row for table in self.tables for row in read_table(table)]
        self.by_reader: dict[str, dict[tuple[str, str], list[dict[str, Any]]]] = {}
        for row in self.rows:
            self.by_reader.setdefault(row["reader"], {}).setdefault(
                (row["conversation"], row["requirement"]), []).append(row)
        missing = [name for name in references if name not in self.by_reader]
        if missing:
            there = (f"{listed([str(table) for table in self.tables])}, which has "
                     f"{', '.join(map(repr, sorted(self.by_reader))) or 'none'}")
            raise RefusedValue(f"{missing[0]!r} isn't an annotator in {there}",
                               cli_statement=f"--reference {missing[0]!r} isn't an annotator in "
                               f"{there}")
        self.named = list(dict.fromkeys(references))
        held = {one["id"]: one for table in self.tables
                for one in read_selections(table).values()}
        self._selections = {name: self._used_by(mine, held) for name, mine in
                            self.by_reader.items()}

    @staticmethod
    def _used_by(pairs: Mapping[tuple[str, str], Sequence[Mapping[str, Any]]],
                 held: Mapping[str, Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
        """Each recorded selection one reader's rows name, by its id, as its figures read it."""
        named = {row.get("selection") for rows in pairs.values() for row in rows}
        return {one["id"]: {
            "how": one["chosen"]["how"],
            "at": {(pair["conversation"], pair["requirement"]): pair["probability"]
                   for pair in one["pairs"]},
            "strata": {(pair["conversation"], pair["requirement"]): pair["stratum"]
                       for pair in one["pairs"]},
            "drawn": {(pair["conversation"], pair["requirement"]) for pair in one["pairs"]
                      if pair["drawn"]}}
            for one in held.values() if one["id"] in named}

    def reported_for(self, own: Collection[str]) -> list[str]:
        """The readers a report judged by ``own`` is scored against: each named, or every
        reader but ``own``."""
        return self.named or [name for name in sorted(self.by_reader) if name not in own]

    def reported(self, owns: Sequence[Collection[str]]) -> list[str]:
        """The readers any of the reports judged by each of ``owns`` is scored against;
        every reader where there is no report."""
        if self.named or not owns:
            return self.named or sorted(self.by_reader)
        return sorted({name for own in owns for name in self.reported_for(own)})

    def on(self, pair: tuple[str, str], run_id: str, own: Collection[str]) -> list[Read]:
        """What each reader a report of the run ``run_id``, judged by ``own``, is scored
        against holds on ``pair``, its later answer standing. A row of the report's own
        judging is left out: nothing is scored as agreement with itself."""
        reads = []
        for name in self.reported_for(own):
            rows = [row for row in self.by_reader[name].get(pair, ())
                    if name not in own or row.get("run") != run_id]
            if rows:
                reads.append(self._read(name, pair, rows[-1]))
        return reads

    def _read(self, name: str, pair: tuple[str, str], row: Mapping[str, Any]) -> Read:
        """``row``, one of ``name``'s on ``pair``, with what scoring it needs. A row naming a
        selection not recorded beside the table counts certain, since nothing says it was
        sampled."""
        used = self._selections[name]
        mine = used.get(row.get("selection"))
        if mine is None:
            return Read(row, 1.0, True, "")
        return Read(row, chance_of(pair, used.values()),
                    any(one["how"] in BLIND and pair in one["at"] for one in used.values()),
                    f"{row['selection']} {mine['strata'].get(pair, '')}")

    def apart(self, name: str) -> dict[str, int]:
        """What stands apart of one reader: ``pairs``, those it answered; ``unrecorded``, those
        whose later answer names a selection not recorded beside the table; and ``unread``,
        the pairs a selection it answered under drew that it has not answered."""
        pairs = self.by_reader[name]
        used = self._selections[name]
        return {"pairs": len(pairs),
                "unrecorded": sum(1 for rows in pairs.values()
                                  if rows[-1].get("selection") not in used),
                "unread": len({pair for one in used.values() for pair in one["drawn"]}
                              - set(pairs))}
