"""The operator's approval of a package version, and its withdrawal.

The operator approves a package version by its fingerprint with
``approve``, recorded with who and when in the approvals file its caller names
(:class:`~evenwhen.evaluation.package_records.PackageRecords`). A later version is another
fingerprint, approved only by an approval of its own. An approval is withdrawn with ``approve
--withdraw``, by whom, when and why, a withdrawal appended to the same
file: nothing in it is ever deleted, so the file is the version's whole
record, and a version withdrawn is approved again only by a new approval.
Nothing is refused for want of an approval: a report says whether the
version it was judged under is approved, or that its approval was
withdrawn, by whom and when, as the file held it when the report was
written.
"""
from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from evenwhen.core.contracts import APPROVALS_SCHEMA
from evenwhen.core.data import write_json
from evenwhen.core.refusal import RefusedValue
from evenwhen.evaluation.package_files import approval_of, is_fingerprint, read_approvals


def approve(approvals: Path, package: Mapping[str, Any], fingerprint: str,
            by: str) -> dict[str, Any]:
    """Record the operator's approval of the package version ``fingerprint``,
    by ``by``, now, in the approvals file at ``approvals``, the package as ``package``,
    its identity, gives it; the approval. Refused where the package as it
    stands is another version, so a version is approved only as it was
    read, where no one is named, and where the version is approved
    already."""
    if fingerprint != package["sha256"]:
        raise RefusedValue(f"the package at {package['path']} is version {package['sha256']}, "
                           f"not {fingerprint}: approve the current version, using the "
                           "fingerprint from its validation report")
    if not by.strip():
        raise RefusedValue("an approval must name who approves the version",
                           cli_statement="--by must name who approves the version")
    held = read_approvals(approvals)
    earlier = approval_of(approvals, package)
    if earlier is not None and earlier["withdrawal"] is None:
        raise RefusedValue(f"version {fingerprint} is already approved, by "
                           f"{earlier['approved_by']} at {earlier['approved_at']}")
    approval = {"package": fingerprint, "approved_by": by.strip(),
                "approved_at": _now()}
    if earlier is not None and earlier["approved_at"] == approval["approved_at"]:
        raise RefusedValue(f"version {fingerprint} was approved and withdrawn within the last "
                           "second: approve it again in a moment")
    write_json(approvals,
               {"schema": APPROVALS_SCHEMA, "approvals": [*held["approvals"], approval],
                "withdrawals": held["withdrawals"]})
    return {**approval, "withdrawal": None}


def withdraw(approvals: Path, fingerprint: str, by: str, why: str) -> dict[str, Any]:
    """Withdraw the approval of the package version ``fingerprint`` that
    stands, by ``by``, now, because ``why``: a withdrawal appended to
    the approvals file at ``approvals``, nothing in it
    deleted; the approval as it now stands, its ``withdrawal`` given. The
    version need not be the package as it stands: an approval is withdrawn
    from a version already left behind as from the current one. Refused
    where the version is not named by its whole fingerprint, has no
    approval that stands, or no one or no reason is given."""
    if not is_fingerprint(fingerprint):
        raise RefusedValue(f"{fingerprint!r} isn't a package version's full fingerprint",
                           cli_statement=f"--fingerprint {fingerprint!r}: give the package "
                           "version's full fingerprint")
    if not by.strip():
        raise RefusedValue("a withdrawal must name who withdraws the approval",
                           cli_statement="--by must name who withdraws the approval")
    if not why.strip():
        raise RefusedValue("a withdrawal must say why the approval is withdrawn",
                           cli_statement="--reason must say why the approval is withdrawn")
    held = read_approvals(approvals)
    approval = approval_of(approvals, {"sha256": fingerprint})
    if approval is None:
        raise RefusedValue(f"version {fingerprint} has no approval to withdraw")
    if approval["withdrawal"] is not None:
        done = approval["withdrawal"]
        raise RefusedValue(f"the approval of version {fingerprint} by "
                           f"{approval['approved_by']} at {approval['approved_at']} was already "
                           f"withdrawn by {done['withdrawn_by']} at {done['withdrawn_at']}")
    withdrawal = {"package": fingerprint, "approved_at": approval["approved_at"],
                  "withdrawn_by": by.strip(), "withdrawn_at": _now(), "why": why.strip()}
    write_json(approvals,
               {"schema": APPROVALS_SCHEMA, "approvals": held["approvals"],
                "withdrawals": [*held["withdrawals"], withdrawal]})
    return {**{field: approval[field] for field in ("package", "approved_by", "approved_at")},
            "withdrawal": {field: withdrawal[field]
                           for field in ("withdrawn_by", "withdrawn_at", "why")}}


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")
