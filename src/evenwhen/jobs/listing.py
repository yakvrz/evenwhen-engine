"""The runs found under a directory, one row each."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from evenwhen.core.observer import Observer
from evenwhen.core.report_format import counted
from evenwhen.runs import artifacts as run_artifacts
from evenwhen.runs import discovery
from evenwhen.runs.lineage_schema import discovered_lineage


@dataclass(frozen=True)
class ListRequest:
    """The runs to list: those under ``root``, of the package ``package`` alone where it names
    one, at most ``limit`` of them, most recent first, where it is given."""

    root: str
    observer: Observer
    package: str | None = None
    limit: int | None = None


def list_runs(request: ListRequest) -> list[dict[str, Any]]:
    """One row per discovered run — the crawl itself, with no cache between it
    and the answer: its name, kind, package, whether it was judged, when it finished and its
    directory, most recent first.

    The name is always qualified `<parent>/<run>` so it can be used as a key, and the
    directory is relative to the root. A run whose lineage cannot be read is passed over, and
    named, so one run of another schema does not hide every other; so are
    the runs under a dot-named directory, which discovery does not list. The
    copy of a run an export holds is of the kind ``export``, every
    other ``run``, since the copy keeps the run's id."""
    resolved_root = Path(request.root).resolve()
    rows, passed_over = [], []
    unlisted: list[Path] = []
    for run in discovery.discover_runs(resolved_root, unlisted=unlisted):
        held, why = discovered_lineage(run.run_dir)
        if why is not None:
            passed_over.append(why)
            continue
        run_lineage = held or {}
        try:
            relative = run.run_dir.relative_to(resolved_root)
        except ValueError:
            relative = run.run_dir
        finished = run_lineage.get("recorded_at")
        rows.append({
            "name": _run_name(relative),
            "kind": "export" if discovery.exported(run.run_dir) else "run",
            "package": run.package,
            "judged": "yes" if run.judged else "partial" if run.partial else "no",
            "finished": (str(finished) if finished else "-")[:16],
            "dir": str(relative),
        })
    rows.sort(key=lambda r: (r["finished"], r["name"]), reverse=True)
    if request.package:
        rows = [r for r in rows if r["package"] == request.package]
    if request.limit is not None:
        rows = rows[: max(request.limit, 0)]
    for why in passed_over:
        request.observer.status(f"note: skipped a run whose {run_artifacts.LINEAGE} can't be "
                                f"read: {why}", quotes=True)
    if unlisted:
        request.observer.status(
            f"note: not listing {counted(len(unlisted), 'run')} under a directory whose name "
            "starts with a dot: "
            + ", ".join(str(run.relative_to(resolved_root)) for run in sorted(unlisted)),
            quotes=False)
    return rows


def _run_name(relative: Path) -> str:
    """A run's name in ``ls``: its path under the root, minus the conventional
    container prefix.

    Runs live at ``.evenwhen/runs/<package>/<run>``, so stripping that prefix leaves
    ``<package>/<run>`` — unique, stable, and short enough to scan. A run kept somewhere
    else keeps its whole relative path rather than being silently shortened into a name
    that might collide with another."""
    parts = list(relative.parts)
    if parts and parts[0] == ".evenwhen":
        parts.pop(0)
        if parts and parts[0] == "runs":
            parts.pop(0)
    return "/".join(parts) or str(relative)
