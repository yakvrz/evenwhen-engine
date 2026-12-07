"""The files kept of a package's versions that a report reads: the approvals of its versions
and the figures of what its judging was measured at, each at the path its caller gives
(:class:`~evenwhen.evaluation.package_records.PackageRecords`)."""
from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from evenwhen.core.contracts import APPROVALS_SCHEMA, JUDGING_ERROR_SCHEMA
from evenwhen.core.json_contracts import load_json_object
from evenwhen.core.refusal import RefusedValue
from evenwhen.evaluation.judge_setup import SETUP
from evenwhen.evaluation.report_text import setup_name

_FINGERPRINT = re.compile(r"[0-9a-f]{64}")


def is_fingerprint(value: Any) -> bool:
    """Whether ``value`` names a package version, by its whole fingerprint."""
    return isinstance(value, str) and bool(_FINGERPRINT.fullmatch(value))


def kept_entries(path: Path, schema: str, field: str) -> list[Mapping[str, Any]]:
    """The entries under ``field`` of a file a person keeps beside the
    package, at ``path``: none where there is no file. One that cannot be
    read, of another schema, or whose ``field`` is not a list of objects is
    refused, naming it."""
    held = _kept_file(path, schema)
    return [] if held is None else _entries(path, held, field)


def _kept_file(path: Path, schema: str, remedy: str = "") -> Mapping[str, Any] | None:
    """The file a person keeps beside the package at ``path``, None where there is none. One
    that cannot be read or is of another schema is refused, naming it and ending with
    ``remedy``."""
    if not path.is_file():
        return None
    try:
        held = load_json_object(path, str(path))
    except (OSError, ValueError) as error:
        raise RefusedValue(f"{path} can't be read: {error}") from None
    if held.get("schema") != schema:
        raise RefusedValue(f"{path} is of schema {held.get('schema')!r}, and this version of "
                           f"Evenwhen reads {schema}{remedy}")
    return held


def _entries(path: Path, held: Mapping[str, Any], field: str) -> list[Mapping[str, Any]]:
    """The entries under ``field`` of the file at ``path``, ``held``; refused unless they are a
    list of objects."""
    entries = held.get(field)
    if not isinstance(entries, list) or not all(isinstance(one, Mapping) for one in entries):
        raise RefusedValue(f"{path}: {field} must be a list of objects")
    return entries


#: What an approval and its withdrawal hold in ``APPROVALS_FILE``: an
#: approval names its version, who approved it and when; a withdrawal names
#: the approval it withdraws, by its version and when it was given, who
#: withdrew it, when and why.
APPROVAL = ("package", "approved_by", "approved_at")
WITHDRAWAL = ("package", "approved_at", "withdrawn_by", "withdrawn_at", "why")


def read_approvals(path: Path) -> dict[str, list[dict[str, Any]]]:
    """The ``approvals`` and the ``withdrawals`` in the approvals file at ``path``, each in the
    order it was recorded; none where there is no file. An entry not of
    its fields, each a non-empty string, the package by its whole
    fingerprint, a withdrawal of no approval the file holds, and a second
    withdrawal of one approval are refused, naming it by its absolute path."""
    path = path.resolve()
    held: dict[str, list[dict[str, Any]]] = {}
    for field, fields in (("approvals", APPROVAL), ("withdrawals", WITHDRAWAL)):
        held[field] = []
        for n, entry in enumerate(kept_entries(path, APPROVALS_SCHEMA, field), 1):
            if (set(entry) != set(fields)
                    or not all(isinstance(value, str) and value for value in entry.values())
                    or not is_fingerprint(entry["package"])):
                raise RefusedValue(f"{path}: {field[:-1]} {n} must be {{{', '.join(fields)}}}, "
                                   "with package as its full fingerprint")
            held[field].append(dict(entry))
    given = [(one["package"], one["approved_at"]) for one in held["approvals"]]
    withdrawn: set[tuple[str, str]] = set()
    for n, entry in enumerate(held["withdrawals"], 1):
        of = (entry["package"], entry["approved_at"])
        if of not in given or of in withdrawn:
            raise RefusedValue(f"{path}: withdrawal {n} is for "
                               + ("an approval already withdrawn" if of in withdrawn else
                                  "an approval that isn't in the file")
                               + f": version {of[0]} at {of[1]}")
        withdrawn.add(of)
    return held


def approval_of(approvals: Path, package: Mapping[str, Any]) -> dict[str, Any] | None:
    """The approval of the package version ``package``, its identity, gives:
    the last one the approvals file at ``approvals`` holds for its fingerprint,
    ``{package, approved_by, approved_at, withdrawal}``, its ``withdrawal``
    ``{withdrawn_by, withdrawn_at, why}`` where it was withdrawn and None
    where it stands; None where the file holds none. A later version is
    another fingerprint, approved only by an approval of its own."""
    held = read_approvals(approvals)
    approval = next((one for one in reversed(held["approvals"])
                     if one["package"] == package["sha256"]), None)
    if approval is None:
        return None
    withdrawal = next((one for one in held["withdrawals"]
                       if (one["package"], one["approved_at"])
                       == (approval["package"], approval["approved_at"])), None)
    return {**approval, "withdrawal": None if withdrawal is None else {
        field: withdrawal[field] for field in ("withdrawn_by", "withdrawn_at", "why")}}


def judging_error_of(path: Path, package: Mapping[str, Any],
                     held: Mapping[str, Any]) -> dict[str, Any] | None:
    """The entry of the figures in the file at ``path`` for judge configuration
    ``held``, where their stamp is the package as ``package``, its identity,
    gives it; None otherwise, and where there is no file. A file that cannot be read, or is of
    another schema, or an entry without its two figures, is refused, saying why and naming it
    by its absolute path."""
    path = path.resolve()
    held_figures = _kept_file(path, JUDGING_ERROR_SCHEMA,
                              ": run calibrate again to write a new one")
    if held_figures is None:
        return None
    stamp = held_figures.get("package")
    if (not isinstance(stamp, Mapping)
            or (stamp.get("sha256"), stamp.get("files")) != (package["sha256"],
                                                             package["files"])):
        return None
    entries = _entries(path, held_figures, "entries")
    wanted = {field: held[field] for field in SETUP}
    entry = next((one for one in entries
                  if {field: one.get(field) for field in SETUP} == wanted), None)
    if entry is None:
        return None
    why = _misshapen(entry)
    if why:
        raise RefusedValue(f"{path}: the entry for {setup_name(held)} {why}")
    return dict(entry)


def _misshapen(entry: Mapping[str, Any]) -> str:
    """What in an entry of the figures a report cannot read, every field
    its lines read; nothing where it can read all of it."""
    def is_count(value: Any) -> bool:
        return isinstance(value, int) and not isinstance(value, bool)

    def interval(value: Any) -> bool:
        return value is None or (isinstance(value, Mapping) and all(
            isinstance(value.get(bound), (int, float)) for bound in ("lower", "upper")))

    def rows(value: Any, fields: Sequence[str]) -> bool:
        return isinstance(value, list) and all(
            isinstance(row, Mapping) and isinstance(row.get("requirement"), str)
            and all(is_count(row.get(field)) for field in fields) for row in value)

    def caught(value: Any) -> bool:
        return (isinstance(value, Mapping)
                and all(is_count(value.get(field))
                        for field in ("detected", "of", "faults", "scenarios")))

    score = entry.get("mutation_score")
    held = score if isinstance(score, Mapping) else {}
    judge = held.get("judge")
    if not (caught(held.get("code")) and caught(judge) and interval(judge.get("interval"))
            and rows(held.get("requirements"), ("triggered", "detected_by_code",
                                                "detected_by_judge",
                                                "clean_flags", "clean_came_up"))):
        return ("has no valid mutation_score: code and judge must each give {detected, of, "
                "faults, scenarios}, and each entry of requirements must count what was detected "
                "and flagged")
    agreement = entry.get("agreement")
    if not (isinstance(agreement, list) and all(
            isinstance(one, Mapping) and isinstance(one.get("annotator"), str)
            and all(is_count((one.get(side) or {}).get(field))
                    for side in ("flags", "non_flags") for field in ("count", "of"))
            for one in agreement)):
        return ("has no valid agreement: it must be a list giving each annotator with its flags "
                "and non_flags, each {count, of}")
    return ""
