"""The run a command works on: the run it names, resolved, the table of labels it reads, where
the package's records are kept, and the folder of recorded runs above it."""
from __future__ import annotations

import argparse
import sys
from collections.abc import Callable
from pathlib import Path

from evenwhen.core.report_format import counted
from evenwhen.evaluation.package_records import PackageRecords
from evenwhen.jobs.label import label_table
from evenwhen.runs import discovery, lineage_schema


def the_table(args: argparse.Namespace) -> Path:
    """The table of readings: the path given, or the one beside the package."""
    return label_table(args.readings, args.package)


def the_records_of(readings: str | None) -> Callable[[str], PackageRecords]:
    """Where the package's records are kept, given the package's directory: beside the package,
    the table of readings at ``readings`` where it names one."""
    return lambda package: PackageRecords.beside(package, readings)


def recorded_runs_of(run_dir: str | Path) -> Path | None:
    """The folder of recorded runs an estimate for the run in ``run_dir`` learns from: the
    nearest directory above it named ``runs``; None where there is none."""
    return next((parent for parent in Path(run_dir).resolve().parents
                 if parent.name == "runs"), None)


def resolve_run_positional(run: str, root: str = ".") -> str:
    """Resolve the ``run`` positional ``add_run_arg`` declares — a durable run_id or a
    path — to a run directory.

    An existing path is used as-is. That includes a file, because a command that
    accepts a file directly is handed one, and every other command fails on its
    own missing artifacts. Otherwise the value is treated as a run_id and matched
    against the run_id every discovered run's lineage carries. Fails loudly if
    neither resolves.

    Resolved by crawling rather than through a cache: a run_id is stamped in the
    run's own lineage, so the crawl is the authority and a stale cache cannot
    address the wrong directory."""
    if Path(run).exists():
        return run
    matches, passed_over = [], []
    for discovered in discovery.discover_runs(root):
        held, why = lineage_schema.discovered_lineage(discovered.run_dir)
        if why is not None:
            passed_over.append(why)
        elif (held or {}).get("run_id") == run:
            matches.append(str(discovered.run_dir))
    matches.sort()
    if not matches:
        raise SystemExit(f"error: {run} doesn't exist: it isn't a path, and no run under {root!r} "
                         "has that ID (`evenwhen ls` lists runs and their IDs)."
                         + _passed_over(passed_over))
    if len(matches) > 1:
        # A run_id is a ULID and should be globally unique; >1 means a run dir was
        # copied (cp -r) so two lineages carry the same id. Warn rather than
        # silently address an arbitrary copy.
        print(f"warning: run ID {run} matches {len(matches)} directories (a copied run?): "
              f"{', '.join(matches)}. Using {matches[0]}", file=sys.stderr)
    return matches[0]


#: How many runs passed over a refusal names one by one; past it, it counts them.
_NAMED_AT_MOST = 3


def _passed_over(passed_over: list[str]) -> str:
    """The runs a search for a run id passed over, their lineage unreadable:
    each named where they are few, and counted where they are many, since a
    tree of old runs would bury the refusal under them."""
    if not passed_over:
        return ""
    if len(passed_over) > _NAMED_AT_MOST:
        return (f" {counted(len(passed_over), 'run')} there skipped because the lineage can't be "
                "read. `evenwhen ls` names each.")
    return (f" {counted(len(passed_over), 'run')} there skipped because the lineage can't be read: "
            f"{'; '.join(passed_over)}")
