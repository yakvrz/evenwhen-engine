"""Run discovery — the one crawl that finds a root's runs.

Every reader that needs a root's runs comes through here rather than crawling
the filesystem itself — a second crawl in a higher layer is a layering inversion
waiting to happen. It imports only the low artifact and JSON utilities, so it
stays at the bottom of the layers.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from evenwhen.core.contracts import is_replaced_pass, run_reports
from evenwhen.core.data import is_backup
from evenwhen.core.json_contracts import load_json_object
from evenwhen.runs import artifacts as run_artifacts

# Conventional subdirectories of a project root that hold runs, searched in addition to
# the root itself so one root surfaces both a run and the runs under ``.evenwhen``.
CONVENTIONAL_RUN_DIRS = (".evenwhen",)
# The organized shape inside a conventional run root: runs grouped by package
# (``.evenwhen/runs/<package>/<YYYY-MM-DD>_<intent>/``). Each package dir is one
# more discovery base; a run put beyond discovery's reach goes under
# ``.evenwhen/.archive/`` — the same ``.archive`` convention discovery already
# skips — so archiving one is a single move.
RUNS_SUBDIR = "runs"


@dataclass(frozen=True)
class DiscoveredRun:
    """One run found under a root. ``judged`` is True when the run has been
    judged — when a whole ``report.json`` is there to open — and ``partial``
    when the report there is partial, some outcomes still waiting on pages not
    answered. ``package`` is its package's name (:func:`run_package_name`)."""

    run_dir: Path  # resolved absolute path
    judged: bool
    partial: bool = False
    package: str = ""


def report_path(run_dir: str | Path) -> Path:
    """The run's own ``report.json``, at the top of the run directory."""
    return Path(run_dir) / run_artifacts.REPORT


def latest_report(run_dir: str | Path) -> Path:
    """The report a reader of the run reads when given its directory: of the run's whole reports,
    leaving out a second pass's, which re-reads a sample of flags, the one whose last judging is
    the latest, as when a rule was rewritten and judged again under a new package version; the
    run's own ``report.json`` where none is later, which may not exist."""
    best, latest = report_path(run_dir), ""
    for path in run_reports(run_dir):
        report = _read(path)
        if not report or report.get("sample") or _partial(report):
            continue
        judged = str(((report.get("judgings") or [{}])[-1] or {}).get("judged_at") or "")
        if judged > latest:
            best, latest = path, judged
    return best


def report_to_show(run_dir: str | Path) -> Path | None:
    """The report a reader of the run is shown now: its latest whole report
    (:func:`latest_report`), one that judged only some of the package's rules among them, since
    such a report names those it left out, ``rules_not_judged``, and is the latest judging of
    those it holds. None where the run holds no whole report: a report waiting on an answers
    file's prompts is never shown on its own, since what waits on a prompt is no result yet."""
    path = latest_report(run_dir)
    return path if _whole(_read(path)) else None


def reports_said(run_dir: str | Path, read: Path,
                 chosen: str = "the run's latest report") -> str | None:
    """Which report of the run a reader read, ``read``, and why, ``chosen``, as a sentence that
    names the package version and judging time of each whole report the run holds, leaving out
    a second pass's; None where the run holds no other."""
    held = []
    for path in run_reports(run_dir):
        report = _read(path)
        if not report or report.get("sample") or _partial(report):
            continue
        last = (report.get("judgings") or [{}])[-1] or {}
        version = str((report.get("package") or {}).get("sha256") or "")[:12]
        held.append((path, f"{path.name} (package version {version}, judged "
                           f"{str(last.get('judged_at') or 'at a time not recorded')[:16]})"))
    if len(held) < 2:
        return None
    others = [said for path, said in held if path != read]
    mine = next((said for path, said in held if path == read), read.name)
    return (f"reads {mine}, {chosen}; it also holds {', '.join(others)}. Give a report's path "
            "in place of the run to read another")


def has_report(run_dir: str | Path) -> bool:
    """Whether this run has been judged: its report is on disk, and whole."""
    return _whole(_report(run_dir))


def has_partial_report(run_dir: str | Path) -> bool:
    """Whether the run's report is partial: some of its outcomes still wait
    on pages its answers file does not answer."""
    return _partial(_report(run_dir))


#: How discovery reads a run's report: :func:`_report`, or the same read once per run.
ReportOf = Callable[[Path], "dict[str, Any] | None"]


def _report(run_dir: str | Path) -> dict[str, Any] | None:
    """The run's report as discovery reads it: None where there's no report, and
    an empty object where it can't be read."""
    report = report_path(run_dir)
    if not report.is_file():
        return None
    try:
        return load_json_object(report, "")
    except (OSError, ValueError):
        return {}


def _read(path: Path) -> dict[str, Any] | None:
    """A report at ``path``; None where it can't be read."""
    try:
        return load_json_object(path, "")
    except (OSError, ValueError):
        return None


def _whole(report: dict[str, Any] | None) -> bool:
    return report is not None and not _partial(report)


def _partial(report: dict[str, Any] | None) -> bool:
    return bool((report or {}).get("pending"))


def exported(run_dir: str | Path) -> bool:
    """Whether the run is one an export holds: the folder named
    ``EXPORTED_RUN`` beside an export's manifest, a copy of a run, which
    keeps the run's id."""
    run_dir = Path(run_dir)
    manifest = run_dir.parent / run_artifacts.EXPORT_MANIFEST
    if run_dir.name != run_artifacts.EXPORTED_RUN or not manifest.is_file():
        return False
    try:
        return (load_json_object(manifest, "").get("schema")
                in run_artifacts.READABLE_EXPORT_SCHEMAS)
    except (OSError, ValueError):
        return False


def run_package_name(run_dir: str | Path) -> str:
    """Package name for a run, used to group the run selector by package.

    The report names the package it was drawn from, and the episodes'
    summary the package they were played under, wherever the run sits. A run
    holding neither falls back to the package tier of the organized layout,
    and last to the directory name — last on purpose, because a directory
    name is a display label, never an identity.
    """
    return _package_name(Path(run_dir), _report(run_dir))


def _package_name(run_dir: Path, report: dict[str, Any] | None) -> str:
    """:func:`run_package_name`, the run's report already read (:func:`_report`)."""
    package_name = (report or {}).get("package_name")
    if not (isinstance(package_name, str) and package_name):
        package_name = _summary_package_name(run_dir / run_artifacts.EPISODES_SUMMARY)
    if isinstance(package_name, str) and package_name:
        return package_name
    return _layout_package(run_dir) or run_dir.name


def _summary_package_name(summary: Path) -> Any:
    """The package the episodes' summary names, where it can be read."""
    if not summary.is_file():
        return None
    try:
        return load_json_object(summary, "").get("package_name")
    except (OSError, ValueError):
        return None


def _layout_package(run_dir: Path) -> str | None:
    """The package segment of the organized layout, ``<root>/.evenwhen/runs/<package>/``.

    This tier is written and relied on by ``discover_runs`` itself (it makes each package
    dir a discovery base), so reading it is reading a layout Evenwhen wrote — unlike the
    directory name, which is a display label. It is the last resort before that label."""
    parts = run_dir.parts
    for i in range(len(parts) - 2, 0, -1):
        if parts[i] == RUNS_SUBDIR and parts[i - 1] in CONVENTIONAL_RUN_DIRS:
            return parts[i + 1]
    return None


def judged_run_names(base_dir: str | Path, report_of: ReportOf = _report) -> list[str]:
    """Names of the judged run directories directly under ``base_dir``, ordered by
    package name (then run directory name) so runs of the same package group together in the
    selector rather than interleaving by directory name. ``report_of`` reads a run's
    report (:func:`_report`)."""
    base = Path(base_dir)
    if not base.is_dir():
        return []
    runs = [child for child in base.iterdir()
            if child.is_dir() and not _hidden(child.name) and _whole(report_of(child))]
    return [
        run.name
        for run in sorted(runs, key=lambda run: (_package_name(run, report_of(run)).lower(),
                                                 run.name))
    ]


def discover_runs(root: str | Path, *,
                  unlisted: list[Path] | None = None) -> list[DiscoveredRun]:
    """Every run reachable from ``root``, judged runs first: the root itself if it
    holds a report, then the children of the root that do, the conventional run
    dirs (``.evenwhen``), and each package tier under
    ``.evenwhen/runs/<package>/``, package-ordered.

    Then every directory under ``root`` carrying a run's lineage: a run whose
    episodes were played but never judged is still a run. Nothing under a
    directory whose name starts with a dot is a run, the conventional run dirs
    apart: ``.archive`` exists precisely so discovery stops seeing a run, and
    a forced run's backup holds an earlier pass of the run beside it, not
    another run. A pass a forced run replaced keeps a copy of its lineage
    beside its call logs, and is no run either.
    Deduplicated by resolved path (first occurrence wins), so a judged run is
    never re-listed as unjudged.

    ``unlisted``, where given, takes the run directories the walk passes over
    under any other dot-named directory, so a reader can name them and a run
    written there is never silently invisible: all but those under
    ``.archive``, under a forced run's backup, and under a ``.evenwhen``
    beneath the dot-named directory, another checkout's runs.

    Each run's report is read once for the walk, however many of these questions
    ask of it."""
    root = Path(root).resolve()
    out: list[DiscoveredRun] = []
    seen: set[Path] = set()
    reports: dict[Path, dict[str, Any] | None] = {}

    def report_of(run_dir: Path) -> dict[str, Any] | None:
        resolved = run_dir.resolve()
        if resolved not in reports:
            reports[resolved] = _report(resolved)
        return reports[resolved]

    def add(run_dir: Path, judged: bool) -> None:
        resolved = run_dir.resolve()
        if resolved in seen:
            return
        seen.add(resolved)
        report = report_of(resolved)
        out.append(DiscoveredRun(resolved, judged, _partial(report),
                                 _package_name(resolved, report)))

    if _whole(report_of(root)):
        add(root, True)
    bases = [root, *(root / d for d in CONVENTIONAL_RUN_DIRS)]
    # The per-package tier: .evenwhen/runs/<package>/ dirs are one base each.
    for conventional in (root / d for d in CONVENTIONAL_RUN_DIRS):
        runs_tier = conventional / RUNS_SUBDIR
        if runs_tier.is_dir():
            bases.extend(sorted(p for p in runs_tier.iterdir() if p.is_dir()))
    for base in bases:
        if not base.is_dir():
            continue
        for name in judged_run_names(base, report_of):
            add(base / name, True)

    if root.is_dir():
        for lineage in root.rglob(run_artifacts.LINEAGE):
            if is_replaced_pass(lineage.parent):
                continue
            parts = lineage.relative_to(root).parts[:-1]
            hidden = next((at for at, part in enumerate(parts) if _hidden(part)), None)
            if hidden is not None:
                if unlisted is not None and not any(
                        part == ".archive" or is_backup(part) for part in parts) \
                        and not any(part in CONVENTIONAL_RUN_DIRS for part in parts[hidden:]):
                    unlisted.append(lineage.parent.resolve())
                continue
            run_dir = lineage.parent.resolve()
            if run_dir in seen:
                continue
            add(run_dir, _whole(report_of(run_dir)))
    return out


def _hidden(name: str) -> bool:
    """Whether a directory of this name is out of discovery's sight: a dot
    name that is not one of the conventional run dirs."""
    return name.startswith(".") and name not in CONVENTIONAL_RUN_DIRS
