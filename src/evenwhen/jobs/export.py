"""A judged run exported as a record anyone can check without Evenwhen.

**What it writes.** One folder of plain JSON, Markdown and Python files:

- ``run/``: the run's own files: its lineage, package snapshot, planned
  conversations, conversations and their snapshots, the conversations that failed to run, the
  exported report and its rendering, each spoken conversation's recording the run's folder holds
  and, if the run has a second pass, its report, rendering, label table and samples. A recording
  kept only in the record of the run's calls, where Evenwhen keeps it, isn't in the export. One
  record has both passes. The judge's prompts, its replies and the record of each model call
  aren't the customer's results, and no export holds them: the manifest lists the run's files it
  leaves out under ``files_left_out``. Each file is copied byte for byte, but the conversations
  of a run whose rows hold the simulated user's reply as it came, which the export leaves out of
  each turn and the lineage then gives the sha256 of as the export holds it.
- ``package/``: the files of the package the run was judged with, each one whose bytes match the
  sha256 in the report, read from the package given or otherwise from the path in the report. A file
  that isn't found there, or doesn't match, is left out, and the manifest and README list it: a run
  keeps its package's sha256s, not its files.
- ``manifest.json``: the sha256 of every other file, the run's files the record leaves out, which
  report the record is for, where each
  package file is, each standard the package adopts by name, version and the sha256 of its text and
  code, as the report records them (the standards' code is Evenwhen's, so the export identifies it
  and doesn't include it) and, for a run with a second pass, its annotator and files.
- ``check.py``: a check of the record using only Python's standard library
  (`cli/record_check.py`), which prints what passed and what didn't, and what the record leaves
  out, and exits 0 only if all of it passed. Next to it are ``quotes.py``, the code Evenwhen finds
  a quote with (`core/quotes.py`), and ``endings.py``, the code it judges a conversation with
  according to how it ended (`core/endings.py`). ``check.py`` reads both, so it finds quotes and
  applies endings the same way the judging did.
- ``README.md``: what's in the folder and how to check it.

**A customer's copy** leaves out what the run's model calls cost (:mod:`~evenwhen.runs.withheld`):
its reports and their renderings and its lineage are rewritten without it
(:mod:`~evenwhen.jobs.export_withheld`), and the manifest lists each field left out under
``withheld``, which is empty in any other export.

**What it refuses.** A run whose files don't verify, one a pass is working on and one whose last
pass stopped while publishing, the same as ``recheck`` (:func:`~evenwhen.jobs.run_files.audited`);
a run that wasn't judged; one with no package snapshot or no conversations; a report with another
schema, for another run, or partial; and a folder that isn't empty. It calls no model, uses no
network and writes nothing into the run.
"""
from __future__ import annotations

import hashlib
import json
import shutil
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path
from typing import Any

from evenwhen.core import endings, quotes
from evenwhen.core.contracts import (
    EPISODE_SCHEMA,
    EPISODE_SCHEMAS_READ,
    READABLE_REPORT_SCHEMAS,
    REPORT_SCHEMA,
    label_file,
    report_as_current,
)
from evenwhen.core.data import read_jsonl, sha256_file
from evenwhen.core.json_contracts import load_json_object
from evenwhen.core.observer import Observer
from evenwhen.core.refusal import RefusedValue
from evenwhen.core.report_format import listed
from evenwhen.evaluation import second_passes, selections
from evenwhen.evaluation.report_readers import refuse_partial
from evenwhen.jobs.export_readme import readme, rendered_name
from evenwhen.jobs.export_withheld import withhold_cost, without_raw_replies
from evenwhen.jobs.run_files import audited
from evenwhen.package.layout import METRICS_FILE
from evenwhen.package.loaded import refuse_stale_snapshot
from evenwhen.runs import artifacts as run_artifacts
from evenwhen.runs import discovery
from evenwhen.runs.artifacts import EXPORT_MANIFEST, EXPORT_SCHEMA, EXPORTED_RUN
from evenwhen.runs.lineage_schema import load_lineage

README = "README.md"
CHECK = "check.py"
QUOTES = "quotes.py"
ENDINGS = "endings.py"
#: Where the package's files go in the export, next to the run's.
PACKAGE = "package"

#: The source of ``check.py``, among the command line's files, and of the ``quotes.py`` and
#: ``endings.py`` it reads.
_CHECK_SOURCE = resources.files("evenwhen").joinpath("cli", "record_check.py")
_QUOTES_SOURCE = Path(quotes.__file__)
_ENDINGS_SOURCE = Path(endings.__file__)

#: The run's files an export includes along with its report, named as in the run; each goes at
#: the path the run's lineage records.
_RUN_FILES = (run_artifacts.LINEAGE, run_artifacts.PACKAGE_SNAPSHOT,
              run_artifacts.PLANNED_EPISODES, run_artifacts.EPISODES, run_artifacts.SNAPSHOTS,
              run_artifacts.FAILED_TO_RUN, run_artifacts.REGISTRATION)
_REQUIRED = (run_artifacts.LINEAGE, run_artifacts.PACKAGE_SNAPSHOT, run_artifacts.EPISODES)


@dataclass(frozen=True)
class ExportRequest:
    """A judged run to export: ``run``, its directory, exported with its latest report, or a
    report in it; into ``out``, an empty folder or none; the package's files read from
    ``package``, None for the path the run's lineage records; the second pass by the annotator
    ``second_pass``, None for the one the run has; and with ``customer``, the copy a customer
    reads, which leaves out what the run's model calls cost."""

    run: str
    out: str
    observer: Observer
    package: str | None = None
    second_pass: str | None = None
    customer: bool = False


@dataclass(frozen=True)
class Exported:
    """What an export wrote: the folder, ``out``, as an absolute path; how many ``files``, the
    manifest among them; the manifest's sha256; the package files left out, not found with the
    bytes the report was judged under; the report exported, by its path in the export; the
    annotator of the second pass it holds, None for none; and of a customer's copy, what it
    leaves out, as its manifest lists it under ``withheld``."""

    out: str
    files: int
    manifest_sha256: str
    package_left_out: list[str]
    report: str
    second_pass: str | None = None
    withheld: Mapping[str, list[str]] = field(default_factory=dict)


def export(request: ExportRequest) -> Exported:
    """Export the run the request names, as the module says. Given a run's directory that holds
    several reports, which those are is said."""
    run, report_at = _located(Path(request.run))
    out = Path(request.out)
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        raise RefusedValue(f"{out} isn't an empty folder: an export needs a new one")
    audit = audited(run, "export")
    report = _report(report_at, run)
    # The lineage records every file of the run but itself.
    recorded = {entry["path"] for entry in audit["artifacts"]} | {run_artifacts.LINEAGE}
    rows = _conversations(run)
    second_pass, its_files = _second_pass(run, report, recorded, request.second_pass)
    held = list(dict.fromkeys(_held(run, report_at.name, recorded, its_files, rows)))
    left_out = sorted(entry["path"] for entry in
                      ((load_lineage(run) or {}).get("artifacts") or {}).values()
                      if run_artifacts.evenwhens_own(str(entry.get("path"))))
    judged_under = report.get("package") or {}
    played_from = Path(request.package if request.package is not None
                       else str(judged_under.get("path") or ""))
    out.mkdir(parents=True, exist_ok=True)
    for name in held:
        target = out / EXPORTED_RUN / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(run / name, target)
    without_raw_replies(out / EXPORTED_RUN)
    withheld = (withhold_cost(run, out / EXPORTED_RUN, held,
                              [report_at.name, *(Path(one).name for one in
                                                 (second_pass or {}).get("reports") or ())])
                if request.customer else None)
    files = _package_files(judged_under.get("files") or {}, played_from, out)
    metrics = _metrics_file(judged_under.get("metrics_sha256"), played_from, out)
    _write_checks(out, customer=request.customer)
    (out / README).write_text(readme(report, report_at.name, rows, files, second_pass, withheld,
                                     recordings=bool(_recordings(recorded, rows))),
                              encoding="utf-8")
    held_files = {path.relative_to(out).as_posix(): sha256_file(path)
                  for path in sorted(out.rglob("*")) if path.is_file()}
    manifest = {"schema": EXPORT_SCHEMA, "run_id": (report.get("run") or {}).get("run_id"),
                "report": f"{EXPORTED_RUN}/{report_at.name}", "package": {
                    "name": report.get("package_name"), "sha256": judged_under.get("sha256"),
                    "files": files, "standards": judged_under.get("standards") or [],
                    **({"metrics": metrics} if metrics is not None else {})},
                **({"second_pass": second_pass} if second_pass is not None else {}),
                "files_left_out": left_out, "withheld": withheld or {},
                "files": held_files}
    text = json.dumps(manifest, indent=2, sort_keys=True) + "\n"
    (out / EXPORT_MANIFEST).write_text(text, encoding="utf-8")
    said = discovery.reports_said(run, report_at)
    if said and Path(request.run).resolve().is_dir():
        request.observer.status(f"note: export {said}", quotes=False)
    return Exported(out=str(out.resolve()), files=len(held_files) + 1,
                    manifest_sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
                    package_left_out=sorted(name for name, at in files.items() if at is None),
                    report=f"{EXPORTED_RUN}/{report_at.name}",
                    second_pass=second_pass["annotator"] if second_pass is not None else None,
                    withheld=withheld or {})


def _conversations(run: Path) -> list[dict[str, Any]]:
    """The run's conversations, refused where the run has no package snapshot or none, or they
    were recorded under another schema."""
    absent = [name for name in _REQUIRED if not (run / name).is_file()]
    if absent:
        raise RefusedValue(f"{run} has no {listed(absent)}: an export needs the package the run "
                           "played and its conversations, so there's nothing to export")
    snapshot = load_json_object(run / run_artifacts.PACKAGE_SNAPSHOT, "the package snapshot")
    refuse_stale_snapshot(snapshot, run / run_artifacts.PACKAGE_SNAPSHOT)
    rows = list(read_jsonl(run / run_artifacts.EPISODES))
    stale = sorted({str(row.get("schema")) for row in rows} - EPISODE_SCHEMAS_READ)
    if stale:
        raise RefusedValue(f"{run / run_artifacts.EPISODES} has conversations recorded as "
                           f"{', '.join(stale)}, but this version reads {EPISODE_SCHEMA}: the run "
                           "is out of date, so run it again")
    return rows


def _held(run: Path, report_name: str, recorded: Collection[str], its_files: Sequence[str],
          rows: Sequence[Mapping[str, Any]]) -> list[str]:
    """The run's files the export holds, by their paths in the run, each one the lineage
    records; refused where it doesn't record one. A call's recording is held where the run's
    folder holds it (:func:`_recordings`)."""
    held = [*_REQUIRED, report_name,
            *(name for name in (*_RUN_FILES, rendered_name(report_name)) if name in recorded),
            *its_files, *_recordings(recorded, rows)]
    missing = [name for name in dict.fromkeys(held) if name not in recorded]
    if missing:
        raise RefusedValue(f"the lineage of {run} has no record of {', '.join(missing)}, so "
                           "there's nothing to export")
    return held


def _recordings(recorded: Collection[str], rows: Sequence[Mapping[str, Any]]) -> list[str]:
    """The tracks of the calls ``rows`` hold that the run's folder holds, as its lineage records
    them, by their paths in the run."""
    return sorted({str(one["path"]) for row in rows
                   for one in ((row.get("speech") or {}).get("recordings") or {}).values()}
                  & set(recorded))


#: What ``check.py`` says that names one of Evenwhen's commands, how many times, and what a
#: customer's copy says in its place.
_WITHOUT_COMMANDS = ((b" (`evenwhen recheck`)", 2, b""),
                     (b"the one `evenwhen export` printed", 1,
                      b"the one given when the export was made"))


def _write_checks(out: Path, *, customer: bool) -> None:
    """The check of the record and the code it reads, beside it; in a ``customer``'s copy, the
    check names no command of Evenwhen's (:data:`_WITHOUT_COMMANDS`)."""
    source = _CHECK_SOURCE.read_bytes()
    for said, times, instead in _WITHOUT_COMMANDS if customer else ():
        if source.count(said) != times:
            raise RuntimeError(f"check.py says {said!r} {source.count(said)} times, not {times}")
        source = source.replace(said, instead)
    (out / CHECK).write_bytes(source)
    shutil.copyfile(_QUOTES_SOURCE, out / QUOTES)
    shutil.copyfile(_ENDINGS_SOURCE, out / ENDINGS)


def _second_pass(run: Path, report: Mapping[str, Any], recorded: Collection[str],
                 named: str | None) -> tuple[dict[str, Any] | None, list[str]]:
    """What the manifest says about the run's second pass, by the annotator ``named`` or the one
    the run has, and its files in the run: its annotator, its reports with their renderings, its
    label table and its samples, of those the run recorded, and the passes ``left_out``: the report
    of a pass taken against another judging of the run than ``report`` holds is left out
    (:func:`~evenwhen.evaluation.second_passes.second_passes_against`). The label table is the
    run's, whole. None and no files if the run has
    none, or if the report exported is a second pass's own, which then is the record's whole
    report. An annotator with no second pass on the run is refused."""
    if report.get("sample") in second_passes.second_pass_ids(run):
        return None, []
    annotator = named if named is not None else second_passes.second_pass_annotator([run])
    if annotator is None:
        return None, []
    ids = {one["id"] for one in second_passes.second_pass_selections(run)
           if one["chosen"][selections.ANNOTATOR] == annotator}
    if not ids:
        raise RefusedValue(f"{run} has no second pass by the annotator {annotator!r}",
                           cli_statement=f"--second-pass {annotator!r}: {run} has no second pass "
                           "by that annotator")
    kept, left_out = second_passes.second_passes_against(run, report, annotator)
    reports = [path.name for path in run_artifacts.reports(run)
               if report_as_current(load_json_object(path, str(path))).get("sample") in kept
               and path.name in recorded]
    tables = {"table": label_file(run, run_artifacts.READINGS).name,
              "selections": label_file(run, run_artifacts.SELECTIONS).name}
    return ({"annotator": annotator, "reports": [f"{EXPORTED_RUN}/{name}" for name in reports],
             "left_out": left_out,
             **{field: f"{EXPORTED_RUN}/{name}" if name in recorded else None
                for field, name in tables.items()}},
            [*reports, *(rendered_name(name) for name in reports
                         if rendered_name(name) in recorded),
             *(name for name in tables.values() if name in recorded)])


def _located(path: Path) -> tuple[Path, Path]:
    """The run and its report, from ``path``: the run's directory, read through its latest report
    (:func:`~evenwhen.runs.discovery.latest_report`), or a report in it."""
    path = path.resolve()
    if path.is_dir():
        return path, discovery.latest_report(path)
    if path.is_file():
        return path.parent, path
    raise RefusedValue(f"{path} is neither a run directory nor a report in one")


def _report(path: Path, run: Path) -> dict[str, Any]:
    """The whole report at ``path``, with a schema this reads, for the run at ``run``. Refused
    otherwise."""
    if not path.is_file():
        raise RefusedValue(f"no {path.name} at {path}: the run wasn't judged, so there's no result "
                           "to export")
    report = report_as_current(load_json_object(path, str(path)))
    if report.get("schema") not in READABLE_REPORT_SCHEMAS:
        raise RefusedValue(f"{path} has report schema {report.get('schema')!r}, but export reads "
                           f"{REPORT_SCHEMA!r}")
    run_id = load_json_object(run / run_artifacts.LINEAGE, "the lineage").get("run_id")
    judged = (report.get("run") or {}).get("run_id")
    if judged != run_id:
        raise RefusedValue(f"{path} is a report for run {judged}, but it's in run {run_id}")
    refuse_partial(report, str(path))
    return report


def _package_files(fingerprints: Mapping[str, str], played_from: Path,
                   out: Path) -> dict[str, str | None]:
    """Each file of the package the run was judged with, by its path in the package, as the
    report's sha256s list it (``fingerprints``), with where the export puts it: copied from
    ``played_from`` if its bytes match, None if they don't or it isn't there. A file next to the
    package's directory goes under ``beside/``."""
    held: dict[str, str | None] = {}
    for name, sha in sorted(fingerprints.items()):
        source = played_from / name
        inside = "/".join("beside" if part == ".." else part for part in Path(name).parts)
        if not (played_from.is_dir() and source.is_file() and sha256_file(source) == sha):
            held[name] = None
            continue
        target = out / PACKAGE / inside
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        held[name] = f"{PACKAGE}/{inside}"
    return held


def _metrics_file(sha: str | None, played_from: Path, out: Path) -> str | None:
    """Where the export puts the package's ``metrics.py``, copied from ``played_from`` if its bytes
    are the file the report ran, by its sha256 ``sha``; None if they aren't, or it ran none."""
    source = played_from / METRICS_FILE
    if not sha or not source.is_file() or sha256_file(source) != sha:
        return None
    target = out / PACKAGE / METRICS_FILE
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)
    return f"{PACKAGE}/{METRICS_FILE}"
