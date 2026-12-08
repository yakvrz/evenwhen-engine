"""Which pairs a reader is given: a selection, and choosing or sampling one.

**A selection** (``SELECTIONS_FILE``, beside the table of readings) says which pairs were
chosen, how, and each pair's inclusion probability, every pair that had a
chance of being chosen among them, drawn or not. The operator chooses: every
pair, or the flags a model decided. The second pass records the flags it re-reads as a
selection, and a judging pass with none records every pair it put to a model as its own.
"""
from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from evenwhen.core.contracts import SELECTION_SCHEMA, SELECTIONS_FILE
from evenwhen.core.data import locked, read_jsonl
from evenwhen.core.json_contracts import canonical_json, sha256_text
from evenwhen.core.refusal import RefusedValue
from evenwhen.evaluation.digests import conversation_digest, package_requirements
from evenwhen.evaluation.run_conversations import conversations_of

#: How a selection chooses its pairs: every pair, or the flags a model decided.
ALL, FLAGS = "all", "flags"

#: What a selection's ``chosen`` names of a run's second pass: who it was asked of.
ANNOTATOR = "annotator"


def _record(chosen: Mapping[str, Any], pairs: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    ordered = sorted(pairs, key=lambda one: (one["conversation"], one["requirement"]))
    identity = sha256_text(canonical_json({"chosen": chosen, "pairs": ordered}))[:12]
    return {"schema": SELECTION_SCHEMA, "id": identity, "chosen": dict(chosen), "pairs": ordered}


def _pair(conversation: str, requirement: str, probability: float, *,
          drawn: bool = True, stratum: str = "") -> dict[str, Any]:
    return {"conversation": conversation, "requirement": requirement,
            "probability": probability, "drawn": drawn, "stratum": stratum}


def every_pair(frame: Iterable[tuple[str, str]]) -> dict[str, Any]:
    """Every pair of ``frame``, each certain."""
    return _record({"how": ALL}, [_pair(*one, 1.0) for one in sorted(set(frame))])


def chosen_pairs(how: str, frame: Iterable[tuple[str, str]],
                 chosen: Iterable[tuple[str, str]], **said: Any) -> dict[str, Any]:
    """The pairs of ``frame`` among ``chosen``, each certain; the rest had no
    chance, and are not listed."""
    frame = set(frame)
    return _record({"how": how, **said},
                   [_pair(*one, 1.0) for one in sorted(frame & set(chosen))])


def drawn_pairs(selection: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """The pairs a selection gives a reader."""
    return [one for one in selection["pairs"] if one["drawn"]]


def drawn_in_run(selection: Mapping[str, Any], package: Any, run: Path) -> set[tuple[str, str]]:
    """The pairs ``selection`` draws that the run ``run`` holds, each by its episode's id
    and its requirement's name, for ``judge`` to ask: a conversation the run holds twice,
    on its first episode. A selection may reach over several runs, so a pair on a
    conversation this run does not hold is passed over. A drawn pair on a conversation it
    holds whose requirement the package no longer holds in those words cannot be asked,
    and is refused, and so is a selection that draws nothing of this run. A second pass's
    selection asks no pair of a rule given the recording on a spoken conversation: the audio
    judge decided it, and the second pass's model reads the page as text and can't hear the
    recording, so the flag stays not re-read. Such a selection may leave nothing to ask."""
    held = conversations_of(run)
    episodes: dict[str, str] = {}
    for episode, one in held.items():
        episodes.setdefault(conversation_digest(one.row, one.snapshots), episode)
    requirements = package_requirements(package)
    drawn: set[tuple[str, str]] = set()
    for one in drawn_pairs(selection):
        episode = episodes.get(one["conversation"])
        if episode is None:
            continue
        if one["requirement"] not in requirements:
            raise RefusedValue(f"sample {selection['id']} includes rule {one['requirement'][:12]} "
                               f"on conversation {episode} of {run}, but this package has no rule "
                               "with those words. Draw the sample again with the current package")
        requirement = requirements[one["requirement"]]
        drawn.add((episode, requirement.name))
    if not drawn:
        raise RefusedValue(f"sample {selection['id']} has no pair from {run}")
    return drawn


def read_selections(table: Path) -> dict[str, dict[str, Any]]:
    """Each selection recorded beside the table, by its id."""
    path = table.parent / SELECTIONS_FILE
    return {one["id"]: one for one in read_jsonl(path)} if path.is_file() else {}


def record_selection(table: Path, selection: Mapping[str, Any]) -> Path:
    """The selection beside the table, unless it is there already."""
    path = table.parent / SELECTIONS_FILE
    with locked(path):
        if selection["id"] not in read_selections(table):
            append(path, [selection])
    return path


def append(path: Path, rows: Sequence[Mapping[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as out:
        for row in rows:
            out.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
