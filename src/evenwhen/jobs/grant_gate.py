"""Grant gating for a paid command: refuse it before its first provider call
unless its own estimate fits what the grant has left, and settle the
reservation against what it actually billed when it finishes.

Where the billed figure comes from. The gate reads the grant's append-only ledger
(``core.grants``), which counts an in-flight reservation at its estimate.
Folding the run's call logs instead measures only what has finished, so two
commands launched at the same moment would each read the same sum and each find
room.

What the grants hold of a run is never less than what the run's call logs
record. Each gate first brings onto its grant's ledger what the run's logs
measure beyond what its ledger has accounted for the run and what every other
grant has billed of it, as the run's ``billed.jsonl`` records: spend recorded
before any ledger existed, spend under no grant, and the spend of a pass that
died without settling — one a forced run then replaced measured from its
logs, kept beside the run. Each line a gate brings onto a ledger it also writes
to the run's ``billed.jsonl``, after the ledger, so a line lost between the two
is billed again and never left unbilled; each line says what the call logs
held then, and counts only where they still begin with it, so it credits
only calls that are there. A forced run moves it aside with the call logs it
accounts for. A run is accounted by
its run id and its directory together: a run copied from another keeps that
run's id and holds its call logs, and their calls are the copy's recorded
spend, accounted against the copy's own logs, and against what the copy's
``billed.jsonl`` says grants have billed of them; a run forced into a directory
another run settled in is another run, billed its own spend. A charge a
record states unitemized is counted as recorded, and every figure holding
one says how much of it is.

A command settles only the reservation its own gate opened (``settling``).
A fresh `run`, `run --resume` and `judge` each hold the run's lock for the
whole pass, a fresh `run` from before it reserves anything, and a forced
`run` the lock of the run it replaces too, so none gates beside another,
and a reservation a gate finds open is one a pass not running left only
where its run's lock can be taken: it is then settled at what that pass's
logs record, and left unsettled otherwise.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import math
import re
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from evenwhen.core import grants
from evenwhen.core.contracts import CALL_LOGS_DIR
from evenwhen.core.data import locked, read_jsonl
from evenwhen.core.observer import Observer
from evenwhen.core.refusal import cli_text_of
from evenwhen.core.report_format import listed
from evenwhen.runs import call_health, cost_report, lineage, lineage_schema
from evenwhen.runs.artifacts import BILLED, RUN_LOCK


@dataclass(frozen=True)
class Reservation:
    """What a gate reserved: the grant, the run's directory and run id, the
    reservation's id in the grant's ledger, and what the grant had left for the
    command when it reserved."""

    grant: grants.Grant
    run: Path
    run_id: str
    id: str
    left_usd: float


#: The reservations the gates within a ``settling`` block opened.
_opened: ContextVar[list[Reservation] | None] = ContextVar("_opened", default=None)


def reserved_usd(report: Mapping[str, Any]) -> float:
    """Read the USD figure the estimate says the gate reserves,
    ``cost_usd.usd_reserved``: the projection raised by the spread of
    billed over projected."""
    estimate = report.get("estimate")
    if not isinstance(estimate, Mapping):
        raise grants.GrantError(
            "the command returned no estimate, so it can't run under a budget"
        )
    priced = estimate.get("cost_usd")
    if not isinstance(priced, Mapping):
        raise grants.GrantError(
            "the estimate has no cost_usd block, so it can't be checked against the budget"
        )
    value = priced.get("usd_reserved")
    if (isinstance(value, bool) or not isinstance(value, (int, float))
            or not math.isfinite(value) or value < 0):
        raise grants.GrantError(
            f"the estimate's usd_reserved is {value!r}, not a finite number of zero or more, so it "
            "can't be checked against the budget"
        )
    return float(value)


def _measured(run: Path, *, replaced: bool = False) -> tuple[float, float]:
    """What the run's call logs record it billed on Evenwhen's part, and
    the part of that counted at unitemized charges. The passes a forced run
    replaced, whose logs are kept beside the run, are other runs, and are
    neither counted nor read. With ``replaced``, ``run`` is the directory
    such a pass was carried out to, and what its logs record is measured. A
    call no rate prices refuses, and so does a stage whose calls reported
    neither their usage nor a charge (``unmetered``): an unknown spend is
    never taken for nothing."""
    if not run.is_dir():
        return 0.0, 0.0
    try:
        report = cost_report.analyze_cost(run, replaced=replaced)
        if report.unmetered_stages:
            raise ValueError(
                f"the calls of "
                f"{listed([call_health.stage_name(one) for one in report.unmetered_stages])} "
                "reported neither usage nor a charge, so their cost isn't known")
    except Exception as exc:  # noqa: BLE001 - unknown spend must stop the paid work
        measured = (f"the run's billed spend can't be measured from {run}, so its budget can't be "
                    "checked before spending")
        raise grants.GrantError(
            f"{measured} ({exc}). No provider call was made.",
            cli_statement=f"{measured} ({cli_text_of(exc)}). No provider call was made.") from exc
    ours = [stage for stage in report.stages if stage.evenwhen_side]
    return sum(stage.usd for stage in ours), sum(stage.unitemized_usd for stage in ours)


def _bring_up_to_date(grant_path: str | Path, run: Path, run_id: str,
                      settles: Sequence[str], measured: tuple[float, float], *,
                      kept: Path | None = None) -> None:
    """Write what ``measured`` — what the logs of the run of ``run_id`` in
    the directory ``run`` record — holds beyond what the grants have billed
    of it, and settle each reservation ``settles`` names: the first settling
    line carries that difference, any other nothing. With nothing to settle,
    a line is written only where the logs measure more than the grants hold.
    What it writes onto the ledger it then writes to ``billed.jsonl`` in
    ``kept``, the directory the logs were measured in, ``run`` unless a
    forced run carried them out. The caller holds the ledger's lock.

    What the grants hold of the run is what ``billed.jsonl`` says each has
    billed of the calls its logs still hold (:func:`_billed_of`), and nothing
    else: a line on a ledger whose calls are gone from the logs, as in a backup
    restored, credits nothing. A run's logs measure cumulatively, so the line
    carries only the difference: settling the whole measure each time would
    ledger an earlier pass twice."""
    kept = run if kept is None else kept
    held = [0.0, 0.0]
    for usd_held, unitemized_held in _billed_of(kept, run_id).values():
        held[0] += usd_held
        held[1] += unitemized_held
    # At the ledger's own precision: a float's tail is no spend.
    usd = round(max(0.0, measured[0] - held[0]), 6)
    unitemized = round(max(0.0, measured[1] - held[1]), 6)
    if not settles:
        if usd > 0:
            grants.append_billing(grant_path, run_dir=run, run_id=run_id, usd=usd,
                                  unitemized_usd=unitemized)
            _note_billed(kept, run_id, grant_path, usd, unitemized)
        return
    for n, reservation in enumerate(settles):
        grants.append_billing(grant_path, run_dir=run, run_id=run_id,
                              usd=0.0 if n else usd, unitemized_usd=0.0 if n else unitemized,
                              settles=reservation)
    if usd > 0:
        _note_billed(kept, run_id, grant_path, usd, unitemized)


def _grant_named(grant_path: str | Path) -> str:
    """A grant as ``billed.jsonl`` names it: its file, wherever it was cited
    from."""
    return str(Path(grant_path).resolve())


def _billed_of(run: Path, run_id: str) -> dict[str, tuple[float, float]]:
    """What each grant has billed of the run of ``run_id``, as
    ``billed.jsonl`` in ``run`` records it, by the grant: the dollars, and
    the part of them counted at unitemized charges. A line counts only where
    the run's call logs still begin with what they held when it was written
    (:func:`_logs_held`): the logs are only appended to, so those are the
    calls it billed. One whose calls are not there, as in a copy of a run made
    without its call logs, counts for nothing, and their spend is billed
    again rather than left unbilled."""
    path = run / BILLED
    if not path.is_file():
        return {}
    by_grant: dict[str, tuple[float, float]] = {}
    with locked(str(run / f".{BILLED}.lock")):
        lines = [line for line in read_jsonl(path) if line.get("run_id") == run_id]
    for line in lines:
        if not _still_held(run, line.get("logs")):
            continue
        usd, unitemized = by_grant.get(str(line.get("grant")), (0.0, 0.0))
        by_grant[str(line.get("grant"))] = (
            usd + float(line.get("usd") or 0.0),
            unitemized + float(line.get("unitemized_usd") or 0.0))
    return by_grant


def _logs_held(run: Path) -> dict[str, list[Any]]:
    """Each call log in ``run``, by its name: its length in bytes and its
    sha256, taken after the spend a line of ``billed.jsonl`` bills was
    measured, so they hold at least the calls it billed."""
    held: dict[str, list[Any]] = {}
    for log in sorted((run / CALL_LOGS_DIR).glob("*.jsonl")):
        data = log.read_bytes()
        held[log.name] = [len(data), hashlib.sha256(data).hexdigest()]
    return held


def _still_held(run: Path, held: Any) -> bool:
    """Whether the call logs in ``run`` still begin with what ``held``, as
    :func:`_logs_held` took it, says they held."""
    if not isinstance(held, Mapping) or not held:
        return False
    for name, taken in held.items():
        try:
            size, digest = int(taken[0]), str(taken[1])
            with (run / CALL_LOGS_DIR / str(name)).open("rb") as log:
                data = log.read(size)
        except (OSError, TypeError, ValueError, IndexError):
            return False
        if len(data) != size or hashlib.sha256(data).hexdigest() != digest:
            return False
    return True


def _note_billed(run: Path, run_id: str, grant_path: str | Path, usd: float,
                 unitemized: float) -> None:
    """Write to ``billed.jsonl`` in ``run`` what ``grant_path``'s grant has
    just billed of the run of ``run_id``, and what the run's call logs held
    then (:func:`_logs_held`)."""
    line = {"grant": _grant_named(grant_path), "run_id": run_id, "usd": usd,
            "unitemized_usd": unitemized, "logs": _logs_held(run)}
    with locked(str(run / f".{BILLED}.lock")):
        with (run / BILLED).open("a", encoding="utf-8") as held:
            held.write(json.dumps(line, sort_keys=True) + "\n")


def _open(grant_path: str | Path) -> set[str]:
    """The ids of the reservations the grant's ledger holds open."""
    return {line["reserves"]
            for line in grants.unsettled_reservations(grants.read_billing(grant_path) or [])
            if line["reserves"]}


def _replaced(run: Path, run_id: str) -> Path | None:
    """The directory beside the run that a forced run carried the pass of
    ``run_id`` out to, ``<run>.replaced<n>``, holding that pass's call logs
    and a copy of its lineage; None where none does."""
    if not run.parent.is_dir():
        return None
    named = re.compile(rf"{re.escape(run.name)}\.replaced\d+")
    for kept in sorted(run.parent.iterdir()):
        if named.fullmatch(kept.name) and kept.is_dir():
            held = lineage_schema.load_lineage(kept)
            if held is not None and str(held.get("run_id")) == run_id:
                return kept
    return None


@contextlib.contextmanager
def _not_running(run: Path) -> Iterator[bool]:
    """Whether no pass is working on the run, holding the run's lock for
    the block where none is: every pass holds it from before it reserves
    anything to its end, so a run whose lock can be taken has no pass that
    can still spend, and none can start, nor a forced run replace the run,
    while the block reads its logs. Waits for nothing, and writes nothing
    where the run holds no lock file, which no pass has worked on; a lock
    that cannot be opened is taken for a pass working on the run."""
    lock = run / RUN_LOCK
    if not lock.is_file():
        yield True
        return
    taking = locked(lock, wait=False)
    try:
        taking.__enter__()
    except (BlockingIOError, OSError):
        yield False
        return
    try:
        yield True
    finally:
        taking.__exit__(None, None, None)


def _left_by(run: Path, run_id: str) -> Path | None:
    """The directory whose call logs record what the pass of ``run_id`` in
    the directory ``run`` spent: the directory itself where that pass's run
    stands there, else where a forced run carried it out to; None where
    neither holds it."""
    held = lineage_schema.load_lineage(run) if run.is_dir() else None
    if held is not None and str(held.get("run_id")) == run_id:
        return run
    return _replaced(run, run_id)


def _passes_left_open(left_open: Sequence[Mapping[str, Any]]) -> dict[tuple[str, str], list[str]]:
    """Each pass the reservations ``left_open`` belong to, by its directory and run id: its
    reservations, an id-less one by its stage name."""
    passes: dict[tuple[str, str], list[str]] = {}
    for line in left_open:
        directory, rid = line.get("run_dir"), line.get("run_id")
        if directory is None or rid is None:
            continue
        passes.setdefault((str(directory), str(rid)), []).append(
            line["reserves"] or str(line.get("stage")))
    return passes


def _passes_measured(run: Path, run_id: str | None, passes: Mapping[tuple[str, str], Any]
                     ) -> dict[tuple[str, str], tuple[Path, Path, tuple[float, float]]]:
    """Each pass of ``passes`` other than the run's own (``run_id`` in ``run``) that can be
    settled now, by its directory and run id: its directory, the directory whose logs record
    what it spent, and what they record. Writes nothing.

    A reservation of another directory is a pass not running where that run's lock can be taken
    (:func:`_not_running`), and is left unsettled where it cannot, that pass working on its run
    and settling its own, and where that run cannot be read or measured. A pass is settled from
    its run's logs where its run stands in its directory, and from those a forced run carried out
    beside it, ``<run>.replaced<n>``, where another run stands there; where neither holds them it
    is left unsettled."""
    settled: dict[tuple[str, str], tuple[Path, Path, tuple[float, float]]] = {}
    for (directory, rid), _ in passes.items():
        if directory == str(run) and rid == run_id:
            continue
        path = Path(directory)
        if directory == str(run):
            kept = _left_by(path, rid)
            if kept is not None:
                settled[(directory, rid)] = (path, kept,
                                             _measured(kept, replaced=kept != path))
            continue
        # Another run's pass: one working on its run settles its own, and one whose
        # run cannot be read or measured is left unsettled, never stopping this
        # gate. Its run's lock is held while its logs are read, and let go
        # before anything is written, so that run's own commands wait on
        # nothing longer.
        with _not_running(path) as free:
            if not free:
                continue
            try:
                kept = _left_by(path, rid)
                if kept is not None:
                    settled[(directory, rid)] = (path, kept,
                                                 _measured(kept, replaced=kept != path))
            except (lineage_schema.LineageError, OSError, grants.GrantError):
                continue
    return settled


def _bring_onto_the_bill(grant: grants.Grant, run: Path, *, afresh: bool = False,
                         standing: str | None = None) -> None:
    """Bring what the run has billed onto the grant's ledger before its
    gate decides, under the ledger's lock the caller holds: what its logs
    measure beyond what the ledger has accounted for it, and each
    reservation the ledger holds open that a pass that is not running
    left, settled at what that pass's own logs record, under its own run id.

    The caller holds the run's lock, so a pass of this directory is not
    running; which passes of other directories are, and what each one's logs
    record, is :func:`_passes_measured`. One written without an id, by a
    stage name, is settled by stage name, where every one of that stage left
    open can be.

    With ``afresh``, the run is about to be written afresh, and a run
    standing in the directory is the one it replaces, whose lock the caller
    holds and whose run id is ``standing``: a run standing there under
    another id, one written there after the caller looked, refuses before
    anything is written. That run's spend is its own: its reservations are
    settled, and nothing else of it is brought on.

    Only a directory that is a run is brought on — one a gate or a run
    wrote into, which always leaves a lineage. A directory with measurable
    spend but no lineage is not a run; it is a mis-shaped --out-dir.
    Pointed at the global runs directory, it would sweep every unrelated
    run's spend into this grant's ledger as if the grant had paid it. That
    shape refuses loudly, before any line of the ledger is written."""
    held = lineage_schema.load_lineage(run)
    there = str(held["run_id"]) if held is not None else None
    if afresh and there != standing:
        raise grants.GrantError(
            f"{run} now has run {there}, written after this command started: another command is "
            "writing to it. No provider call was made.")
    run_id = None if afresh else there
    left_open = grants.unsettled_reservations(grants.read_billing(grant.path) or [])
    passes = _passes_left_open(left_open)
    settled = _passes_measured(run, run_id, passes)
    # Id-less reservations are settled by count per stage, so a stage's are
    # settled only where every one of them is.
    settling_now = set(settled) | ({(str(run), run_id)} if run_id is not None else set())
    blocked = {str(line.get("stage")) for line in left_open
               if not line["reserves"]
               and (str(line.get("run_dir")), str(line.get("run_id"))) not in settling_now}
    for key, (path, kept, measured) in settled.items():
        _bring_up_to_date(grant.path, path, key[1],
                          [one for one in passes[key] if one not in blocked], measured,
                          kept=kept)
    if afresh:
        return
    if run_id is None:
        prior, _ = _measured(run)
        if prior > 0:
            measured = (f"{run} has ${prior:.4f} of measured spend but no lineage.json. It isn't "
                        "a single run, so its spend can't be added to this budget's ledger.")
            raise grants.GrantError(
                f"{measured} A budget's ledger takes one run, not a directory with several.",
                " --out-dir has to point to one run (e.g. <runs>/<package>/<run>), not a "
                "directory with several.", cli_statement=measured)
        return
    own = [one for one in passes.get((str(run), run_id), []) if one not in blocked]
    _bring_up_to_date(grant.path, run, run_id, own, _measured(run))


def bring_onto_the_bill(grant_path: str | None, out_dir: str | Path) -> None:
    """Bring what the run in ``out_dir`` has billed onto the grant's ledger,
    as a gate does before it decides, and decide nothing: no reservation,
    and nothing reconciled against what the grant approved. For a command
    that will spend nothing on the run, under the run's lock."""
    if not grant_path:
        return
    grant = grants.load_grant(grant_path)
    with grants.bill_lock(grant.path):
        _bring_onto_the_bill(grant, Path(out_dir).resolve())


def _billed(grant: grants.Grant, run: Path | None) -> tuple[float, float]:
    """What this grant has billed, and the part of it counted at unitemized
    charges: the ledger's sums when it has one, and when it does not, what the
    run's own call logs record beyond what other grants have billed of it;
    nothing for a run not written yet (``None``)."""
    on_the_bill = grants.billed_usd(grant.path)
    if on_the_bill is None:
        return _recorded(run)
    return on_the_bill, grants.unitemized_usd(grant.path)


def _recorded(run: Path | None) -> tuple[float, float]:
    """What a new grant's ledger would take on for this run before anything
    else: what its call logs record beyond what every grant has billed of it,
    where it is a run, and nothing where it is not yet one (``None`` for a run
    not written yet)."""
    held = lineage_schema.load_lineage(run) if run is not None else None
    if run is None or held is None:
        return 0.0, 0.0
    measured = _measured(run)
    billed = _billed_of(run, str(held["run_id"])).values()
    return (round(max(0.0, measured[0] - sum(usd for usd, _ in billed)), 6),
            round(max(0.0, measured[1] - sum(unitemized for _, unitemized in billed)), 6))


def standing_of(grant_path: str | None, out_dir: str | Path,
                estimate_report: Mapping[str, Any], *, what: str,
                afresh: bool) -> tuple[dict[str, Any], str] | None:
    """Where the grant ``grant_path`` stands for the command whose estimate
    is ``estimate_report``, as ``--estimate`` says it, writing nothing: what
    it approved, what it has billed, the part of that reserved by a command
    not settled yet, what it has left, what this command would reserve,
    and whether that fits; and the line that says so. None where no grant
    is given.

    What it has billed is what its ledger holds, each reservation not settled
    yet counted at what it reserved, and, for a run already written
    (``afresh`` false), what the run's call logs record that no grant has
    billed, which the gate brings onto the ledger before it decides. A
    reservation a pass left open is counted as it stands; the gate settles
    it at what that pass billed, so it decides on no more than this says."""
    if not grant_path:
        return None
    grant = grants.load_grant(grant_path)
    run = None if afresh else Path(out_dir).resolve()
    on_the_bill = grants.billed_usd(grant.path) or 0.0
    recorded, unitemized_recorded = _recorded(run)
    lines = grants.read_billing(grant.path) or []
    reconciliation = grants.reconcile(
        grant, measured_usd=on_the_bill + recorded,
        estimate_usd=reserved_usd(estimate_report),
        unitemized_usd=grants.unitemized_usd(grant.path) + unitemized_recorded)
    r = reconciliation
    open_usd = sum(float(line["usd"]) for line in grants.unsettled_reservations(lines))
    standing = {"grant": str(grant.path), "approved_usd": round(r.approved_usd, 4),
                "billed_usd": round(r.measured_usd, 4),
                "reserved_open_usd": round(open_usd, 4),
                "left_usd": round(r.budget_remaining_usd, 4),
                "reserves_usd": round(r.estimate_usd, 4), "fits": not r.needs_reapproval}
    line = (f"Budget: ${r.measured_usd:.4f} billed of ${r.approved_usd:.4f} approved, "
            f"${r.budget_remaining_usd:.4f} left — \"{r.scope}\", approved {r.granted}."
            + (f" ${open_usd:.4f} of that is reserved by a command that hasn't finished."
               if open_usd else "")
            + (f" {grants.unitemized_clause(r.unitemized_usd)}" if r.unitemized_usd else "")
            + f" {what[:1].upper()}{what[1:]} would reserve ${r.estimate_usd:.4f} (the estimate's "
              "usd_reserved): "
            + ("that doesn't fit, so it'll be refused before any model call unless you pass a "
               f"budget with ${-r.remaining_usd:.4f} more." if r.needs_reapproval
               else f"that fits, and ${r.remaining_usd:.4f} would remain."))
    return standing, line


def _refusal(grant: grants.Grant, run: Path | None, reconciliation: grants.Reconciliation,
             *, what: str) -> grants.GrantError:
    """Why the command does not run, and the grant that would let it: one of its
    own, whose ledger takes on the run's recorded spend before this command's
    estimate."""
    r = reconciliation
    recorded, unitemized = _recorded(run)
    message = (
        f"{what} needs a larger budget: it reserves ${r.estimate_usd:.4f} (the estimate's "
        f"usd_reserved), and ${r.budget_remaining_usd:.4f} remains of the ${r.approved_usd:.4f} "
        f"approved (${r.measured_usd:.4f} billed so far)."
    )
    # Named once where the grant's unitemized spend is the run's own, beside
    # the run's recorded spend below.
    if r.unitemized_usd and f"{r.unitemized_usd:.4f}" != f"{unitemized:.4f}":
        message += f" {grants.unitemized_clause(r.unitemized_usd)}"
    message += " No provider call was made."
    needed = grants.reconcile(grant, measured_usd=recorded,
                              estimate_usd=r.estimate_usd).total_usd
    advice = (f" To run it, write a budget of at least ${needed:.4f} to a new file with "
              "`evenwhen budget` and pass that file with --budget")
    stated = f" Running it needs a budget of at least ${needed:.4f}"
    if not recorded:
        return grants.GrantError(f"{message}{stated}.", f"{advice}.", cli_statement=message)
    ledger = (f". The new budget's ledger starts with the ${recorded:.4f} this run has recorded "
              f"that no budget has billed yet, then the ${r.estimate_usd:.4f} {what} reserves.")
    if unitemized:
        ledger += f" {grants.unitemized_clause(unitemized)}"
    return grants.GrantError(f"{message}{stated}{ledger}", f"{advice}{ledger}",
                             cli_statement=message)


def gate(
    *, grant_path: str | None, out_dir: str | Path, estimate_report: Mapping[str, Any], what: str,
    observer: Observer, afresh: Callable[[], None] | None = None, standing: str | None = None,
) -> Reservation | None:
    """Refuse a paid command whose estimate would clear its grant, and reserve
    that estimate on the grant's ledger before this returns.

    The reservation is what puts a command that raises after its provider calls
    but before `close` on the ledger at all: its spend is billed either way, and
    an unreserved one would undercount the grant. It is also what stops two
    commands launched at once under the same grant from each reading the same
    pre-spend sum and each finding room — the race the grant's ledger exists to
    close — and so bringing the run onto the ledger, the read, the decision and
    the reservation are one step under the ledger's lock.

    Named by the run's own resolved directory and its run id, under an id of
    its own that its settling line names. A gate within a ``settling``
    block is that block's to settle.

    ``afresh``, given for a run written afresh, makes its directory ready
    and takes the run's lock there, moving aside any run that stands in it:
    it is called once the estimate fits, under the same lock and before the
    grant is recorded or anything reserved, so a command the grant refuses
    leaves a run standing there where it stands, the reservation names the
    new run's id, and no other command takes the run between the two. Until
    then what stands there is not this run: ``standing`` is the run id of the
    run standing there whose lock the caller holds, None where none stood
    when it looked; its reservations left open are settled under its own
    id, none of its spend is this run's, and a run standing there under
    another id refuses before anything is written."""
    if not grant_path:
        return None
    grant = grants.load_grant(grant_path)
    run = Path(out_dir).resolve()
    pending = reserved_usd(estimate_report)
    with grants.bill_lock(grant.path):
        # A later `judge` of the run can need a new grant after actual usage
        # made the earlier estimate stale. The run's lineage keeps the earlier
        # grant when record_grant writes this citation. The new grant's own
        # ledger takes on the run's measured spend first, so it covers the
        # complete run rather than only the next `judge` in isolation.
        _bring_onto_the_bill(grant, run, afresh=afresh is not None, standing=standing)
        held = run if afresh is None else None
        measured, unitemized = _billed(grant, held)
        reconciliation = grants.reconcile(grant, measured_usd=measured, estimate_usd=pending,
                                          unitemized_usd=unitemized)
        observer.status(grants.render(reconciliation, what=what), quotes=False)
        if reconciliation.needs_reapproval:
            raise _refusal(grant, held, reconciliation, what=what)
        if afresh is not None:
            afresh()
        lineage.record_grant(run, cite=grant.cite())
        run_id = _run_id(run)
        line = grants.append_billing(grant.path, run_dir=run, run_id=run_id, usd=pending,
                                     reserves=True)
    reservation = Reservation(grant=grant, run=run, run_id=run_id, id=line["reserves"],
                              left_usd=reconciliation.budget_remaining_usd)
    opened = _opened.get()
    if opened is not None:
        opened.append(reservation)
    return reservation


def _run_id(run: Path) -> str:
    held = lineage_schema.load_lineage(run)
    if held is None:
        raise grants.GrantError(f"{run} has no lineage, so its spend can't be tied to a run")
    return str(held["run_id"])


def _settle(reservation: Reservation, observer: Observer, *, if_open: bool = False) -> bool:
    """Settle the reservation at what its run billed since the ledger last
    accounted for it, where nothing has settled it yet; where something has,
    and ``if_open`` is false, bring onto the ledger what the run's logs measure
    beyond the ledger. The caller holds the ledger's lock.

    Where the run's spend cannot be measured, as where a call names a model
    no rate prices, say so and leave the reservation unsettled: a later gate of
    the run measures it, or refuses. Returns whether the ledger is up to
    date with the run."""
    path = reservation.grant.path
    held = reservation.id in _open(path)
    if if_open and not held:
        return True
    try:
        _bring_up_to_date(path, reservation.run, reservation.run_id,
                          [reservation.id] if held else [], _measured(reservation.run))
    except grants.GrantError as exc:
        why = exc.__cause__ or exc
        kept = (f"so {grants.bill_path(path)} keeps this command's reservation until a later "
                "budget check on the run measures it")
        observer.status(f"warning: the spend of {reservation.run} can't be measured ({why}), "
                        f"{kept}", quotes=True,
                        cli_statement=f"warning: the spend of {reservation.run} can't be measured "
                        f"({cli_text_of(why)}), {kept}")
        return False
    return True


@contextlib.contextmanager
def settling(observer: Observer) -> Iterator[None]:
    """Settle, as the block ends however it ends, each reservation a gate
    within it opened that nothing has settled yet: at what the run billed
    since the ledger last accounted for it, nothing where it died before a
    call. A command that raises between `gate` and `close` otherwise leaves
    its estimate reserved against the grant until the run's next gate.

    Only those: a command refused or failed before its own gate settles
    nothing, whatever reservation another pass working on the same run
    holds."""
    opened: list[Reservation] = []
    token = _opened.set(opened)
    try:
        yield
    finally:
        _opened.reset(token)
        for reservation in opened:
            with grants.bill_lock(reservation.grant.path):
                _settle(reservation, observer, if_open=True)


def close(reservation: Reservation | None, observer: Observer) -> None:
    """Record the completed run's measured grant reconciliation.

    Also writes the run's own measured line into the grant's ledger — the
    figure every later gate reads. The line settles the reservation this
    command's gate opened, by its id, so the estimate stops being reserved
    against the grant and the measurement takes its place."""
    if reservation is None:
        return
    opened = _opened.get()
    if opened is not None and reservation in opened:
        # Settled here, or said here that it cannot be: not again as the
        # block ends.
        opened.remove(reservation)
    grant, run = reservation.grant, reservation.run
    with grants.bill_lock(grant.path):
        if not _settle(reservation, observer):
            return
        measured, unitemized = _billed(grant, run)
    reconciliation = grants.reconcile(grant, measured_usd=measured, unitemized_usd=unitemized)
    observer.status(grants.render(reconciliation, what="the run"), quotes=False)
    lineage.record_grant(run, cite=grant.cite(), reconciliation=reconciliation.to_dict())
