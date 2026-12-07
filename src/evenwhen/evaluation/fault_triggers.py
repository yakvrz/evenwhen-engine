"""Where an injected fault triggered, and the requirements a mutant declares it breaks.

A mutant is a version of the agent changed on purpose to break named
requirements of the package: the operator makes it and deploys it to its
staging systems, and Evenwhen never makes, changes or reaches into one. A
run declares its agent a mutant with ``run --mutant-of <version> --breaks
<requirement> ...``: the agent version it was made from and the requirements it
breaks, each one of the package's. The run is played and judged like any
other, and its report says on which conversations a requirement it breaks was
flagged (:func:`~evenwhen.evaluation.undecided.mutant_flagged`).

**Whether a fault triggered** is held per rule and conversation, since a fault that
ran need not touch every rule it lists, and is read in this order:

- a row of the file ``calibrate --triggered`` names (:func:`firing_rows`), which wins:
  true or false, or null, which says the trigger is unknown, since the row's reader
  could not tell and the mark only says the changed code ran;
- the mutant's marks (:func:`fault_marks`). Where its changed code runs, the mutant
  sets the span attribute :data:`~evenwhen.episodes.traces.FAULT_RAN` names, ``true``
  for every rule its run's ``--breaks`` declares or a list of the rules the change
  touches, and the run keeps each value on the turn whose trace the span carries
  (`episodes/traces.py`). A conversation whose
  marks name a rule triggered on it. The mark is coverage of the changed code, which
  is how mutation testing tells a mutant that never ran from one that ran and
  survived: where a conversation of a run names a rule, a conversation of the same run
  that a span reached and whose marks don't name it did not trigger on it. A
  conversation no span reached says nothing, and where no conversation of a run names
  a rule, that rule's pairs there stay unknown, since either the fault never ran or
  the mutant doesn't mark it;
- otherwise, unknown. A flag doesn't show the fault ran, so nothing here infers
  triggering from the answers.

``calibrate --write-triggered`` writes every pair of the fault runs as a row of the
``--triggered`` file, filled in where the rows and the marks settle it and null
elsewhere, keeping the rows a file already there has filled in
(:func:`~evenwhen.evaluation.fault_pairs.triggered_rows`, :func:`write_triggered`). A fault
that only changes a prompt has no code to mark, and its rows are filled in by reading the
conversations.
"""
from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from evenwhen.core.refusal import RefusedValue
from evenwhen.episodes.traces import FAULT_RAN

#: Whether a fault triggered on a rule and conversation.
FIRED, NOT_FIRED, UNKNOWN = "yes", "no", "unknown"
FIRINGS = (FIRED, NOT_FIRED, UNKNOWN)
#: What a ``--triggered`` row says, as JSON holds it, and back.
_FIRING = {True: FIRED, False: NOT_FIRED, None: UNKNOWN}
AS_JSON = {state: value for value, state in _FIRING.items()}
FIRING_FIELDS = {"conversation", "requirement", "triggered", "read_from"}
#: What a row may add to find its conversation by, as ``--write-triggered`` writes it.
FINDING_FIELDS = {"run", "conversation_id", "scenario"}
#: The key a recorded file may use for ``triggered``.
RECORDED_TRIGGERED = "fired"
#: What a pair's triggering was read from where the mutant's spans settle it.
MARKED = f"the mutant's span set {FAULT_RAN}"
NOT_MARKED = f"the mutant's spans didn't set {FAULT_RAN}"


def undeclared(breaks: Sequence[str], package: Any) -> list[str]:
    """Each requirement a mutant is declared to break that the package does
    not declare, in order."""
    declared = {one.name for one in package.requirements}
    return [name for name in breaks if name not in declared]


def refuse_unknown(breaks: Sequence[str], package: Any) -> None:
    """Refuse a requirement a mutant is declared to break that the package
    does not declare, naming each and the package's requirements: a run
    refuses one before it plays, as a typo."""
    declared = [one.name for one in package.requirements]
    unknown = undeclared(breaks, package)
    if unknown:
        raise RefusedValue(f"the mutant is declared to break {', '.join(unknown)}, which "
                           f"{package.name} doesn't declare. Its rules are {', '.join(declared)}")


def read_firing(path: str | Path) -> dict[tuple[str, str], dict[str, Any]]:
    """What the file at ``path`` says of each rule and conversation:
    ``{"triggered", "read_from"}`` by ``(conversation digest, requirement name)``, as
    :func:`firing_rows` reads it."""
    return {(row["conversation"], row["requirement"]): {"triggered": _FIRING[row["triggered"]],
                                                        "read_from": row["read_from"]}
            for row in firing_rows(path)}


def firing_rows(path: str | Path, flag: str = "--triggered") -> list[dict[str, Any]]:
    """Each row of the file at ``path``, a JSON line ``{"conversation", "requirement",
    "triggered", "read_from"}``, ``triggered`` true, false or null, and ``read_from``
    saying what showed it, which may be null where ``triggered`` is; and it may add
    ``run``, ``conversation_id`` and ``scenario``, each a string, to find its conversation
    by. A recorded file may call ``triggered`` ``fired``. A file that cannot be read, a
    line not of that shape and two lines of one pair are refused, naming it and
    ``flag``, the option that named the file."""
    source = Path(path)
    if not source.is_file():
        raise RefusedValue(f"{source} isn't a file", cli_statement=f"{flag}: {source} isn't a "
                           "file")
    rows: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for number, line in enumerate(source.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        at = f"{source}: line {number}"
        try:
            row = json.loads(line)
        except ValueError as error:
            raise RefusedValue(f"{at} isn't JSON: {error}") from None
        if isinstance(row, dict) and RECORDED_TRIGGERED in row and "triggered" not in row:
            row["triggered"] = row.pop(RECORDED_TRIGGERED)
        if (not isinstance(row, dict) or not FIRING_FIELDS <= set(row)
                or not set(row) <= FIRING_FIELDS | FINDING_FIELDS
                or not all(isinstance(row[field], str) and row[field]
                           for field in ("conversation", "requirement"))
                or not all(isinstance(row[field], str) for field in FINDING_FIELDS & set(row))
                or not (row["triggered"] is None or isinstance(row["triggered"], bool))
                or not (isinstance(row["read_from"], str) and row["read_from"]
                        or row["read_from"] is None and row["triggered"] is None)):
            raise RefusedValue(f"{at} must have conversation and requirement, each a non-empty "
                               "string, triggered, true, false or null, and read_from, saying "
                               "what showed it, null only where triggered is; it may add run, "
                               "conversation_id and scenario, each a string")
        pair = (row["conversation"], row["requirement"])
        if pair in seen:
            raise RefusedValue(f"{at} repeats conversation {pair[0]} on rule {pair[1]}: keep one "
                               "row")
        seen.add(pair)
        rows.append(row)
    return rows


def fault_marks(run: str | Path, row: Mapping[str, Any],
                breaks: Sequence[str]) -> set[str] | None:
    """The rules the marks on one conversation's spans name, ``row`` its episode row in the run
    ``run``: every rule ``breaks`` lists for a mark ``true``, and the rules a list names; None
    where no span carried one. Any other value, and a list naming a rule ``breaks`` does not
    list, are refused, naming the conversation, as ``--breaks`` refuses a rule the package does
    not declare."""
    named: set[str] = set()
    found = False
    for turn in row.get("turns") or ():
        for value in turn.get("fault_ran") or ():
            found = True
            if value is True:
                named.update(breaks)
                continue
            if not (isinstance(value, list) and value
                    and all(isinstance(one, str) and one for one in value)):
                set_to = (f"{run}: conversation {row['episode']} has {FAULT_RAN} set to "
                          f"{json.dumps(value, default=str)}. Set it to true, meaning every rule")
                raise RefusedValue(
                    f"{set_to} the fault breaks, or to a list of the rule names the change "
                    "touches",
                    cli_statement=f"{set_to} in --breaks, or to a list of the rule names the "
                    "change touches")
            unknown = [one for one in dict.fromkeys(value) if one not in breaks]
            if unknown:
                naming = f"{run}: conversation {row['episode']} has {FAULT_RAN} naming"
                declares = f"It declares {', '.join(breaks)}"
                raise RefusedValue(
                    f"{naming} {', '.join(unknown)}, which the run doesn't declare its fault "
                    f"breaks. {declares}",
                    cli_statement=f"{naming} {', '.join(unknown)}, which the run's --breaks "
                    f"doesn't declare. {declares}")
            named.update(value)
    return named if found else None


def write_triggered(path: str | Path, rows: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    """Write ``rows`` (:func:`~evenwhen.evaluation.fault_pairs.triggered_rows`) to ``path`` as
    JSON lines, keeping each row the file there already holds whose ``triggered`` is filled in: in
    place of the same pair's row, or after the rest where it is on no pair here. A row left null
    there is written anew. Returns how many ``rows`` it wrote, how many of them are ``filled`` in
    and how many it ``kept``."""
    target = Path(path)
    kept: dict[tuple[str, str], dict[str, Any]] = {}
    if target.exists():
        kept = {(row["conversation"], row["requirement"]): row
                for row in firing_rows(target, "--write-triggered")
                if row["triggered"] is not None}
    written, kept_here = [], 0
    for row in rows:
        mine = kept.pop((row["conversation"], row["requirement"]), None)
        kept_here += mine is not None
        written.append(dict(mine if mine is not None else row))
    written += kept.values()
    target.parent.mkdir(parents=True, exist_ok=True)
    staged = target.with_name(f"{target.name}.staged")
    staged.write_text("".join(json.dumps(row) + "\n" for row in written), encoding="utf-8")
    staged.replace(target)
    return {"rows": len(written), "filled": sum(row["triggered"] is not None for row in written),
            "kept": kept_here + len(kept)}
