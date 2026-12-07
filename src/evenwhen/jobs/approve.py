"""A package version approved by its fingerprint, with the evidence behind it, or an approval of
it withdrawn."""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from evenwhen.core.observer import Observer
from evenwhen.core.refusal import RefusedValue
from evenwhen.evaluation import approvals, validation
from evenwhen.evaluation.package_records import PackageRecords
from evenwhen.jobs.loading import say_what_the_load_said
from evenwhen.package.loader import DEFAULT_LOADING, PackageLoading, load
from evenwhen.runs import discovery
from evenwhen.runs.lineage_schema import discovered_lineage
from evenwhen.runs.withheld import CustomerCopy


@dataclass(frozen=True)
class ApproveRequest:
    """The operator's approval, by ``by``, of the package version ``fingerprint`` names, of the
    package at ``package`` as it stands, loaded as ``loading`` says
    (:class:`~evenwhen.package.loader.PackageLoading`); the evidence behind it found among the
    runs under ``root``. With ``withdraw``, the approval of that version that
    stands is withdrawn instead, because of ``reason``. As a customer's copy, ``customer``, None
    for the operator's own, what comes back names each run and the package as the copy says
    (:class:`~evenwhen.runs.withheld.CustomerCopy`)."""

    package: str
    fingerprint: str
    by: str
    observer: Observer
    withdraw: bool = False
    reason: str | None = None
    root: str = "."
    loading: PackageLoading = DEFAULT_LOADING
    customer: CustomerCopy | None = None


@dataclass(frozen=True)
class Approved:
    """The approval as it now stands, the file it is kept in, and, of an approval, what stands
    behind the version (:func:`~evenwhen.evaluation.validation.standing_behind`), its runs by
    where they were found; None for a withdrawal."""

    approval: Mapping[str, Any]
    kept: Path
    behind: Mapping[str, Any] | None


def approve(request: ApproveRequest) -> Approved:
    """Record the approval the request names beside the package, refused where the package as it
    stands is another version; or withdraw it. What stands behind the version is worked out
    before the approval is written, so a refusal on the way writes nothing; approving is the
    operator's call and is never refused for want of evidence. A package the load refuses raises
    :class:`~evenwhen.package.loaded.Refused`. What comes back is the customer's copy where the
    request asks for one."""
    approved = _approved(request)
    customer = request.customer
    if customer is None:
        return approved
    return Approved(customer.named(approved.approval), Path(customer.named(str(approved.kept))),
                    customer.named(approved.behind))


def _approved(request: ApproveRequest) -> Approved:
    if request.reason is not None and not request.withdraw:
        raise RefusedValue("a reason is given, and it says why an approval is withdrawn, but "
                           "nothing is withdrawn", ": pass --withdraw",
                           cli_statement="--reason says why an approval is withdrawn")
    package = load(request.package, with_dry_run=True, loading=request.loading, plays=False)
    say_what_the_load_said(package, request.observer)
    records = PackageRecords.beside(request.package)
    kept = records.approvals
    if request.withdraw:
        if request.reason is None:
            raise RefusedValue("a withdrawal needs a reason, saying why the approval is withdrawn",
                               cli_statement="--withdraw needs --reason, saying why the approval "
                               "is withdrawn")
        return Approved(approvals.withdraw(kept, request.fingerprint, request.by,
                                           request.reason), kept, None)
    identity = package.identity()
    runs, mutants = _judged_runs_under(request.root)
    behind = validation.standing_behind(
        identity, [one.name for one in package.requirements], runs, records, mutants,
        customer=request.customer is not None)
    approval = approvals.approve(kept, identity, request.fingerprint, request.by)
    return Approved(approval, kept, behind)


def _judged_runs_under(root: str
                       ) -> tuple[list[tuple[str, Path]], list[tuple[str, Path]]]:
    """Each judged run under ``root`` by its id: those whose agent is no
    mutant, and those whose agent is. A run whose lineage cannot be read is
    passed over, as ``ls`` passes it over, and so is a run an export holds,
    a copy of a run, whose id is the run's own."""
    found: tuple[list[tuple[str, Path]], list[tuple[str, Path]]] = ([], [])
    for run in discovery.discover_runs(root):
        held, why = discovered_lineage(run.run_dir)
        if (why is not None or not run.judged or not (held or {}).get("run_id")
                or discovery.exported(run.run_dir)):
            continue
        mutant = bool(((held.get("config") or {}).get("agent") or {}).get("mutant"))
        found[mutant].append((str(held["run_id"]), run.run_dir))
    return found
