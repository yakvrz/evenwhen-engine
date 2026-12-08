"""Loading the package a job names."""
from __future__ import annotations

from evenwhen.core.observer import Observer
from evenwhen.core.refusal import as_refusal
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
