"""A grant: the amount the payer approved for Evenwhen's spend, which a
paid command cites, and the arithmetic that reconciles what it has billed
against it.

Why this exists. A paid command gates honestly on its own estimate, and
nothing in that checks the sum. A run judged again and again can buy pass
after pass, each one confirmed against a figure the operator agreed to, and
land far past the total the payer approved. A generic provider reports usage
only after a call, so no local code can make its estimate a hard billing cap.
This module records the amount the payer approved, refuses a later paid
command whose estimate does not fit what is left of it, and makes any
variance explicit after the call.

What a grant is, exactly: an approved amount in dollars, the scope it covers
in the payer's own words, and the date it was given. Nothing else. No
registry, no store, no identity, no expiry — a grant is a small JSON file the
run flags point at, and the run records the citation it was launched under.
Whoever wrote it decides what it covers, and the scope string is read by
people, never by code.

What the grant governs: the run's spend on Evenwhen's part — the calls billed
to the key this system runs on. The agent's turns are billed to whoever
operates it: they are counted beside the reconciliation, never inside it, and
the model calls its spans record, priced in the run's report, are never
reserved or settled here.

A grant is spent by every run and judging pass that cites it: its ledger holds
each one's reservations and settlements, and what the grant has billed is
their sum.

The grant's ledger is an append-only file beside the grant. A paid command
records its estimate before it spends, as a reservation under an id of its
own, and its close settles that reservation, by its id, to the measured
figure. This serializes concurrent launches: an unsettled estimate counts
until the measurement replaces it. A measured line says how much of it is
unitemized — charges whose call records do not say whether they count the
upstream's cost a second time, counted as recorded — so the ledger says how
much of what it has billed is an upper bound. A judging pass also stops asking
where what it has billed and its calls in flight would pass what the grant has
left (:class:`~evenwhen.evaluation.logged_provider.SpendStop`). None of this
prevents a provider from billing above its estimate; a provider hold protocol
would be required for that stronger contract.

This module parses the grant file and does arithmetic. The ledger is the one
thing it writes, and it writes it the only way that is safe without a
protocol: one line, one ``O_APPEND`` write. Measuring what a run has billed
belongs to the layer that can read a finished run's call logs, and it is
passed in.
"""
from __future__ import annotations

import json
import math
import os
import re
import uuid
from collections import Counter
from collections.abc import Mapping
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

from evenwhen.core.data import locked
from evenwhen.core.refusal import Refusal

GRANT_SCHEMA = "evenwhen.budget.v4"
#: The budget schema before it, which names the approval's date ``granted``; read as one of
#: :data:`GRANT_SCHEMA`.
_DATED_GRANT_SCHEMA = "evenwhen.grant.v3"

#: The grant's ledger sits beside the grant it bills against, under the grant's
#: own name — one grant, one ledger, whatever run roots draw on it. A budget whose ledger has the
#: earlier suffix goes on using it, so what it has billed still counts.
BILL_SUFFIX = ".ledger.jsonl"
_EARLIER_BILL_SUFFIX = ".bill.jsonl"

#: The one date spelling a grant records. A grant is a dated approval and the
#: date is read by people, so it is pinned to the unambiguous form rather than
#: accepting whatever a locale produces.
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_USD_QUANTUM = Decimal("0.0001")


def _usd(value: float) -> Decimal:
    """Read a dollar amount at the grant's displayed four-decimal precision.

    A grant, its citation, and its reconciliation all communicate USD to four decimal places.
    The gate therefore quantizes its raw measurement and estimate to that same contract before
    it adds or compares them: hidden provider-rate tails cannot make the visible, approved
    total a refusal, while an excess that reaches the stated precision still fails loudly.
    """
    return Decimal(str(value)).quantize(_USD_QUANTUM, rounding=ROUND_HALF_UP)


class GrantError(Refusal, RuntimeError):
    """A grant could not be read, or would not cover what is about to be spent.
    Carries an operator-facing message naming the file and the exact reason — a
    grant that fails vaguely is worse than none."""


@dataclass(frozen=True)
class Grant:
    """A loaded grant, with the path it came from so a run can record the citation
    rather than a copy that drifts from the file."""

    approved_usd: float
    scope: str
    granted: str
    path: str
    note: str | None = None

    def cite(self) -> dict[str, Any]:
        """The citation a run records: enough to re-read the grant and enough
        to state it without re-reading. The path is kept as given (the
        operator's own spelling is what they will recognize)."""
        cited = {
            "schema": GRANT_SCHEMA,
            "path": self.path,
            "approved_usd": round(self.approved_usd, 4),
            "scope": self.scope,
            "granted": self.granted,
        }
        if self.note:
            cited["note"] = self.note
        return cited


def mint_grant(
    *, approved_usd: float, scope: str, granted: str, note: str | None = None
) -> dict[str, Any]:
    """The file body for a new grant, validated by the same reader that will load
    it — so a minted grant that this system cannot read is impossible to write.

    Kept separate from writing it so the caller decides where the file goes: a
    grant lives wherever the payer keeps it, and the run points at it by path."""
    body: dict[str, Any] = {
        "schema": GRANT_SCHEMA,
        "approved_usd": approved_usd,
        "scope": scope,
        "approved_on": granted,
    }
    if note:
        body["note"] = note
    _read_grant(body, where="the new budget")
    return body


def load_grant(path: str | Path) -> Grant:
    """Load and validate a grant file. Raises ``GrantError`` naming the file and the
    reason for anything it will not accept: a missing file, unparseable JSON, a
    schema it does not know, an approved amount that is not a finite positive
    number, an empty scope, or a date that is not a day of the calendar in
    YYYY-MM-DD form."""
    grant_file = Path(path)
    if not grant_file.is_file():
        raise GrantError(
            f"no budget at {grant_file}: a paid command needs a written budget, so the file has to "
            "exist before the run starts", " (write one with `evenwhen budget`)")
    try:
        body = json.loads(grant_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise GrantError(f"{grant_file} isn't readable as JSON: {exc}") from exc
    if not isinstance(body, Mapping):
        raise GrantError(f"{grant_file} isn't a JSON object: a budget is one object, not a list")
    fields = _read_grant(body, where=str(grant_file))
    return Grant(path=str(grant_file), **fields)


#: The grant schema whose approved amount is ``forecast_usd``: a file of it is
#: refused, saying how to make it one this reads.
_FORECAST_GRANT_SCHEMA = "evenwhen.grant.v2"


def _read_grant(body: Mapping[str, Any], *, where: str) -> dict[str, Any]:
    """The field-by-field check both the loader and the minter go through, so the
    two can never disagree about what a valid grant is."""
    schema = body.get("schema")
    if schema == _FORECAST_GRANT_SCHEMA:
        raise GrantError(
            f"{where} is a {_FORECAST_GRANT_SCHEMA} budget, but this version of Evenwhen reads "
            f"{GRANT_SCHEMA}. In {where}, set \"schema\" to \"{GRANT_SCHEMA}\", rename "
            "\"forecast_usd\" to \"approved_usd\" keeping its value, and rename \"granted\" to "
            "\"approved_on\". Its ledger doesn't need "
            "changing. No provider call was made."
        )
    if schema not in (GRANT_SCHEMA, _DATED_GRANT_SCHEMA):
        raise GrantError(
            f"{where} has schema {schema!r}, expected {GRANT_SCHEMA!r}: this isn't a budget"
        )
    approved = body.get("approved_usd")
    if isinstance(approved, bool) or not isinstance(approved, (int, float)):
        raise GrantError(
            f"{where} has no numeric approved_usd (found {approved!r}): a budget needs an approved "
            "amount"
        )
    if not math.isfinite(approved) or not approved > 0:
        raise GrantError(
            f"{where} has approved_usd {approved}: the approved amount has to be a finite number "
            "above zero"
        )
    scope = body.get("scope")
    if not isinstance(scope, str) or not scope.strip():
        raise GrantError(
            f"{where} has no scope: a budget says what it covers, in the payer's own words, so "
            "anyone reading it later knows what was approved"
        )
    dated = "approved_on" if schema == GRANT_SCHEMA else "granted"
    granted = body.get(dated)
    if not isinstance(granted, str) or not _DATE.match(granted) or not _a_day(granted):
        raise GrantError(
            f"{where} has no \"{dated}\" date in YYYY-MM-DD form (found {granted!r})"
        )
    note = body.get("note")
    if note is not None and not isinstance(note, str):
        raise GrantError(f"{where} has a non-string note ({note!r})")
    return {
        "approved_usd": float(approved),
        "scope": scope.strip(),
        "granted": granted,
        "note": note or None,
    }


def _a_day(text: str) -> bool:
    """Whether ``text`` names a day the calendar has."""
    try:
        date.fromisoformat(text)
    except ValueError:
        return False
    return True


@dataclass(frozen=True)
class Reconciliation:
    """Where a run stands against its grant: what it has billed, what the
    command about to spend estimates, and whether the two together fit it.

    ``measured_usd`` is a measurement and ``estimate_usd`` a projection; they
    are kept apart because they are not the same sort of number, and a reader
    deciding what to do next needs to know which one moved.
    ``unitemized_usd`` is the part of the measurement counted at unitemized
    charges, at most twice what those calls billed."""

    approved_usd: float
    measured_usd: float
    estimate_usd: float
    scope: str
    granted: str
    unitemized_usd: float = 0.0

    @property
    def total_usd(self) -> float:
        """What the grant has billed with the estimate added."""
        return float(_usd(self.measured_usd) + _usd(self.estimate_usd))

    @property
    def budget_remaining_usd(self) -> float:
        """The running budget a paid command gates against: the approved amount less
        what the grant has billed, before this command's own estimate is counted. A
        command whose estimate is more than this does not run; ``remaining_usd`` is
        the different question of what would be left once this command has spent."""
        return float(_usd(self.approved_usd) - _usd(self.measured_usd))

    @property
    def remaining_usd(self) -> float:
        return float(_usd(self.approved_usd) - _usd(self.measured_usd) - _usd(self.estimate_usd))

    @property
    def needs_reapproval(self) -> bool:
        return _usd(self.measured_usd) + _usd(self.estimate_usd) > _usd(self.approved_usd)

    def to_dict(self) -> dict[str, Any]:
        """Where a run stands against its grant once it has spent: the grant's
        own citation stands beside it."""
        return {
            "approved_usd": round(self.approved_usd, 4),
            "measured_usd": round(self.measured_usd, 4),
            "unitemized_usd": round(self.unitemized_usd, 4),
            "remaining_usd": round(self.remaining_usd, 4),
            "needs_reapproval": self.needs_reapproval,
        }


def reconcile(
    grant: Grant, *, measured_usd: float, estimate_usd: float = 0.0, unitemized_usd: float = 0.0
) -> Reconciliation:
    """Measured so far plus the next command's estimate, against its grant."""
    return Reconciliation(
        approved_usd=grant.approved_usd,
        measured_usd=measured_usd,
        estimate_usd=estimate_usd,
        scope=grant.scope,
        granted=grant.granted,
        unitemized_usd=unitemized_usd,
    )


def render(reconciliation: Reconciliation, *, what: str) -> str:
    """One operator-facing line. ``what`` names the spend the estimate covers
    ("this judging", "the run") so the sentence says which number is
    reserved for what: the estimate's ``usd_reserved``. Exact dollars only —
    the payer judges the size."""
    r = reconciliation
    line = (
        f"Budget: ${r.measured_usd:.4f} billed of ${r.approved_usd:.4f} approved "
        f"— \"{r.scope}\", approved {r.granted}."
    )
    if r.unitemized_usd:
        line += f" {unitemized_clause(r.unitemized_usd)}"
    if r.estimate_usd:
        line += (
            f" {what[:1].upper()}{what[1:]} reserves ${r.estimate_usd:.4f} (the estimate's "
            f"usd_reserved), ${r.total_usd:.4f} in total"
        )
    if r.needs_reapproval:
        return line + (
            f"; ${r.budget_remaining_usd:.4f} remains, so this needs a budget with "
            f"${-r.remaining_usd:.4f} more. This command won't run."
        )
    return line + (
        f"; ${r.remaining_usd:.4f} would remain." if r.estimate_usd
        else f" ${r.remaining_usd:.4f} remains."
    )


def unitemized_clause(usd: float) -> str:
    """The sentence that names how much of a billed figure is unitemized, in
    every place a figure holding some is stated."""
    return (
        f"${usd:.4f} of it is unitemized: the call records don't say whether these charges count "
        "the upstream provider's cost twice. They're counted as recorded, so at most twice what "
        "was billed."
    )


# --- the grant's ledger --------------------------------------------------------


def bill_path(grant_path: str | Path) -> Path:
    """Where a grant's ledger lives: beside the grant file, under the grant's own
    name. Derived rather than configured — a ledger an operator can point
    somewhere else is a ledger two commands can disagree about."""
    earlier = Path(str(grant_path) + _EARLIER_BILL_SUFFIX)
    return earlier if earlier.is_file() else Path(str(grant_path) + BILL_SUFFIX)


def bill_lock(grant_path: str | Path) -> AbstractContextManager[None]:
    """Serialize a read-then-append against one grant's ledger, on a hidden lock
    file beside it, ``.<grant>.ledger.jsonl.lock``.

    Appending alone needs no lock (one line, one write). Reserving does: it reads
    the sum, decides whether the grant has room, and appends — and two of those
    interleaved is exactly the race the ledger exists to close."""
    bill = bill_path(grant_path)
    return locked(str(bill.parent / f".{bill.name}.lock"))


def append_billing(
    grant_path: str | Path,
    *,
    usd: float,
    run_dir: str | Path,
    run_id: str | None = None,
    reserves: bool = False,
    settles: str | None = None,
    unitemized_usd: float | None = None,
) -> dict[str, Any]:
    """Append one line to the grant's ledger and return it.

    With ``reserves``, the line is a reservation: what a command estimates it
    will bill, written before it spends anything, under an id of its own, the
    line's ``reserves``. ``settles`` names the id of the reservation a
    measured line closes out; a line that settles nothing simply records what
    was billed. ``run_dir`` and ``run_id`` name the run the line bills: a run
    forced into a directory is another run. ``unitemized_usd`` is the part of
    a measured line counted at unitemized charges.

    One JSON object, one ``O_APPEND`` write. At a line's size that is atomic on
    every filesystem this runs on, so a concurrent reader sees whole lines and
    never a torn one — which is why the ledger is a file of lines rather than a
    document that has to be rewritten to grow."""
    path = bill_path(grant_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    line: dict[str, Any] = {
        "run_dir": str(run_dir),
        "usd": round(float(usd), 6),
        "recorded_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    if reserves:
        line["reserves"] = uuid.uuid4().hex
    if run_id is not None:
        line["run_id"] = run_id
    if settles is not None:
        line["settles"] = settles
    if unitemized_usd is not None:
        line["unitemized_usd"] = round(float(unitemized_usd), 6)
    payload = (json.dumps(line, sort_keys=True) + "\n").encode("utf-8")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
    try:
        os.write(fd, payload)
    finally:
        os.close(fd)
    return line


def read_billing(grant_path: str | Path) -> list[dict[str, Any]] | None:
    """Every line of the grant's ledger, each as :func:`append_billing` writes
    it, or ``None`` when there is no ledger at all — which is not the same as an
    empty one. With no ledger to read, the caller falls back to measuring the
    run root rather than reporting zero.

    A ledger also holds lines of the ``evenwhen.grant.v2`` shape: a
    reservation marked ``"provisional": true``, its id in ``reservation``, and
    the run's directory in ``out_dir`` or ``stage``. Each is read as the line
    it is: ``reserves`` its id, and ``run_dir`` its directory. A reservation
    of that shape with no id keeps its ``stage``, by which it is settled
    (:func:`unsettled_reservations`)."""
    path = bill_path(grant_path)
    if not path.is_file():
        return None
    lines: list[dict[str, Any]] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        raw = raw.strip()
        if not raw:
            continue
        try:
            entry = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise GrantError(
                f"{path} has a line that isn't JSON ({exc}): the ledger has to be readable in full "
                "to enforce the budget"
            ) from exc
        if isinstance(entry, Mapping):
            lines.append(_as_written(entry))
    return lines


def _as_written(entry: Mapping[str, Any]) -> dict[str, Any]:
    """One line of a ledger as :func:`append_billing` writes it, read from a
    line of either shape :func:`read_billing` reads."""
    line = {key: value for key, value in entry.items()
            if key not in ("provisional", "reservation", "out_dir", "stage",
                           "backfilled_from")}
    directory = entry.get("run_dir") or entry.get("out_dir")
    if directory is not None:
        line["run_dir"] = directory
    if entry.get("provisional"):
        if entry.get("reservation"):
            line["reserves"] = entry["reservation"]
        else:
            line["reserves"] = None
            line["stage"] = entry.get("stage")
        line.setdefault("run_dir", entry.get("stage"))
    return line


def is_reservation(line: Mapping[str, Any]) -> bool:
    """Whether a line of the ledger reserves, rather than measures."""
    return "reserves" in line


def unsettled_reservations(lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The reservations no settling line has closed, in the ledger's order.

    A reservation is settled by a line that names its id, and by no other: a
    settle written for one reservation can never close another. A
    reservation with no id is settled by count per ``stage``, oldest first,
    by the settling lines that name its stage. This is the one pairing rule —
    every reader of an unsettled reservation goes through this."""
    ids = {line["reserves"] for line in lines if is_reservation(line) and line["reserves"]}
    settled = {line["settles"] for line in lines if line.get("settles") in ids}
    remaining = Counter(line["settles"] for line in lines
                        if line.get("settles") and line["settles"] not in ids)
    out: list[dict[str, Any]] = []
    for line in lines:
        if not is_reservation(line):
            continue
        if line["reserves"]:
            if line["reserves"] not in settled:
                out.append(line)
            continue
        stage = line.get("stage")
        if remaining.get(stage, 0) > 0:
            remaining[stage] -= 1
            continue
        out.append(line)
    return out


def billed_usd(grant_path: str | Path) -> float | None:
    """What this grant has billed, per its ledger — or ``None`` when it has none.

    The arithmetic, which is the whole point of the file:

      * every measured line counts at what it measured;
      * every reservation counts at its estimate unless a settling line has
        closed it (paired by its id, ``unsettled_reservations``) — a command
        in flight holds its estimate, so concurrent launches cannot
        collectively exceed the approved amount before either settles.

    A command that dies without settling leaves its reservation standing at
    its estimate until a later gate of the same run settles it at what the
    run measured. That is the conservative direction and it is deliberate:
    the ledger over-reserves for a crash rather than under-reporting spend that
    happened. A line whose dollars are not a number raises: a ledger that
    cannot be read whole cannot bound anything."""
    lines = read_billing(grant_path)
    if lines is None:
        return None
    total = sum(_dollars(line) for line in lines if not is_reservation(line))
    return total + sum(_dollars(line) for line in unsettled_reservations(lines))


def _dollars(line: Mapping[str, Any]) -> float:
    """A ledger line's dollars, its ``usd``, which is a number."""
    held = line.get("usd")
    if isinstance(held, bool) or not isinstance(held, (int, float, str)):
        raise ValueError(f"a ledger line's usd must be a number, not {held!r}")
    return float(held)


def unitemized_usd(grant_path: str | Path) -> float:
    """How much of what this grant's ledger has measured is unitemized: the
    sum its measured lines say they counted at unitemized charges."""
    return sum(
        float(line["unitemized_usd"]) for line in read_billing(grant_path) or []
        if not is_reservation(line)
        and isinstance(line.get("unitemized_usd"), (int, float))
        and not isinstance(line.get("unitemized_usd"), bool)
    )
