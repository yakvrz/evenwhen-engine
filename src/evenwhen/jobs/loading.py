"""Loading the package a job names, and the fault a mutant is declared to plant in it."""
from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from evenwhen.core.observer import Observer
from evenwhen.core.refusal import Refusal, as_refusal
from evenwhen.evaluation.fault_triggers import refuse_unknown
from evenwhen.package.loaded import Package, Refused
from evenwhen.package.loader import PackageLoading, load


def load_package(path: str, observer: Observer, loading: PackageLoading, *,
                 quietly: bool = False, dry_run: bool = True,
                 origin: str | None = None, plays: bool = False) -> Package:
    """The package, loaded as ``loading`` says, or the reasons the load refuses it, as a
    refusal. What the load warns of, and what it says beside, are said, unless ``quietly``,
    where a later step says them. Without ``dry_run``, for a job that only reads results, the
    load skips the dry run; ``origin`` reaches its registration's agent and hooks there; and
    ``plays`` says whether the job calls the package's agent, its account set-up or its records
    reader (:func:`~evenwhen.package.loader.load`)."""
    try:
        package = load(path, with_dry_run=dry_run, origin=origin, loading=loading, plays=plays)
    except Refused as refused:
        raise as_refusal(refused) from refused
    if not quietly:
        say_what_the_load_said(package, observer)
    return package


def say_what_the_load_said(package: Package, observer: Observer) -> None:
    """What the package's load warns of, and what it says beside."""
    for warning in package.warnings:
        observer.status(f"warning: {warning}", quotes=True)
    for note in package.notes:
        observer.status(f"note: {note}", quotes=True)


def the_mutant(package: Package, mutant_of: str | None, breaks: Sequence[str] | None,
               agent_version: str | None) -> dict[str, Any] | None:
    """The mutant a run declares its agent to be, ``{"of", "breaks"}``: a copy of the agent
    version ``mutant_of`` changed to break the rules ``breaks`` names; None where neither is
    given. One without the other is refused, as are a mutant with no version of its own,
    ``agent_version``, a mutant named the same as the version it was made from, and a requirement
    the package does not declare."""
    if not mutant_of and not breaks:
        return None
    if not mutant_of or not breaks:
        raise Refusal("a mutant is declared by the agent version it was made from and the rules "
                      "it breaks, and only one of them is given",
                      cli_statement="--mutant-of names the agent version a mutant was made from, "
                      "and --breaks the rules it breaks: give both")
    if not agent_version:
        raise Refusal(f"the run declares a mutant of {mutant_of}, which needs a version name of "
                      "its own, and names none",
                      ": name it with --agent-version, or carry a recording that names one",
                      cli_statement=f"--mutant-of {mutant_of} declares a mutant, which needs a "
                      "version name of its own")
    if mutant_of == agent_version:
        raise Refusal(f"the mutant of {mutant_of} has the same version name as the version it "
                      "was made from: a mutant needs a version name of its own",
                      ": give the mutant a version name of its own",
                      cli_statement=f"--mutant-of {mutant_of} is the same name as "
                      "--agent-version")
    refuse_unknown(breaks, package)
    return {"of": mutant_of, "breaks": list(dict.fromkeys(breaks))}
