"""What ``show`` shows: the runs found under a directory, or one run's summary, one of its
conversations, its quality metrics or what its model calls cost, as data and as text
(:mod:`~evenwhen.jobs.show_text`)."""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from evenwhen.core.contracts import REPORT_SCHEMA
from evenwhen.core.data import read_jsonl
from evenwhen.core.json_contracts import load_json_object
from evenwhen.core.observer import Observer
from evenwhen.core.refusal import Refusal
from evenwhen.core.report_format import counted
from evenwhen.episodes.planned import in_planned_order
from evenwhen.evaluation import untested
from evenwhen.evaluation.models_run_on import models_run_on
from evenwhen.jobs import show_text
from evenwhen.package.call_record import measured_in
from evenwhen.package.loaded import refuse_stale_snapshot
from evenwhen.package.metrics import pooled
from evenwhen.package.speech_figures import FIGURES, refuse_stale
from evenwhen.package.transcript import transcript
from evenwhen.runs import artifacts as run_artifacts
from evenwhen.runs import code_revision, discovery, lineage, lineage_schema, verification
from evenwhen.runs.cost_markdown import to_markdown
from evenwhen.runs.cost_report import analyze_cost


class NotShown(Refusal):
    """A run, a conversation or metrics with nothing to show."""


@dataclass(frozen=True)
class ShowRequest:
    """What to show: with no ``run``, the runs found under ``root``; of the run at ``run``, with
    ``conversation``, the one conversation whose ID starts so; with ``metrics``, its quality
    metrics; with ``cost``, what its model calls cost; otherwise its summary."""

    run: str | None
    observer: Observer
    root: str = "."
    conversation: str | None = None
    metrics: bool = False
    cost: bool = False


@dataclass(frozen=True)
class Shown:
    """What is shown, as data, and as text to read."""

    data: Any
    text: str


def show(request: ShowRequest) -> Shown:
    """What the request asks. A conversation the run doesn't hold, a run with no conversations
    and metrics a run can't give raise :class:`NotShown`."""
    if request.run is None:
        rows = list_runs(request.root, request.observer)
        return Shown(rows, show_text.runs_text(rows, request.root))
    if request.conversation is not None:
        return _conversation(Path(request.run), request.conversation)
    if request.metrics:
        return _metrics(Path(request.run))
    if request.cost:
        report = analyze_cost(request.run)
        return Shown(report.to_dict(), to_markdown(report))
    summary, left = _summary(request.run)
    if "report" in summary:
        held = discovery.reports_said(request.run, Path(request.run) / summary["report"])
        if held is not None:
            request.observer.status(f"note: show {held}", quotes=False)
    return Shown(summary, show_text.summary_text(summary, left))


def list_runs(root: str, observer: Observer) -> list[dict[str, Any]]:
    """One row per run found under ``root``, most recent first: its name, its package, whether
    it was judged, when it finished and its directory. The name is its path under the root,
    without the ``.evenwhen/runs/`` a run is usually kept under. A run whose lineage can't be
    read is passed over and named, and so are the runs under a directory whose name starts with
    a dot."""
    resolved_root = Path(root).resolve()
    rows, passed_over = [], []
    unlisted: list[Path] = []
    for run in discovery.discover_runs(resolved_root, unlisted=unlisted):
        held, why = lineage_schema.discovered_lineage(run.run_dir)
        if why is not None:
            passed_over.append(why)
            continue
        try:
            relative = run.run_dir.relative_to(resolved_root)
        except ValueError:
            relative = run.run_dir
        finished = (held or {}).get("recorded_at")
        rows.append({"name": _run_name(relative), "package": run.package,
                     "judged": "yes" if run.judged else "partial" if run.partial else "no",
                     "finished": (str(finished) if finished else "-")[:16],
                     "dir": str(relative)})
    rows.sort(key=lambda r: (r["finished"], r["name"]), reverse=True)
    for why in passed_over:
        observer.status(f"note: skipped a run whose {run_artifacts.LINEAGE} can't be read: "
                        f"{why}", quotes=True)
    if unlisted:
        observer.status(
            f"note: not listing {counted(len(unlisted), 'run')} under a directory whose name "
            "starts with a dot: "
            + ", ".join(str(run.relative_to(resolved_root)) for run in sorted(unlisted)),
            quotes=False)
    return rows


def _run_name(relative: Path) -> str:
    parts = list(relative.parts)
    if parts[:2] == [".evenwhen", "runs"]:
        parts = parts[2:]
    return "/".join(parts) or str(relative)


def _summary(run_dir: str) -> tuple[dict[str, Any], untested.Untested | None]:
    """The run's summary, and what it did not test, None where there is none."""
    run_lineage = lineage_schema.load_lineage(run_dir)
    # The same audit `verify` runs: two surfaces disagreeing about one run's
    # provenance is the defect, whichever is right. A run whose last pass
    # stopped while publishing is not audited as it stands: `verify`
    # finishes the publishing first, and `show` only reads, so it says so.
    unfinished = len(lineage.unfinished_publishing(run_dir)) if run_lineage else 0
    audit = verification.verify_run(run_dir) if run_lineage and not unfinished else None
    report = _report_of(run_dir)
    decided, left = _not_decided_of(run_dir, report)
    return {
        "run_dir": str(Path(run_dir).resolve()),
        "run_id": (run_lineage or {}).get("run_id"),
        "package": discovery.run_package_name(run_dir),
        "judged": discovery.has_report(run_dir),
        **({"report": discovery.latest_report(run_dir).name} if report is not None else {}),
        **({"partial": True} if discovery.has_partial_report(run_dir) else {}),
        **decided,
        # The three-valued verdict, not a boolean: a boolean cannot
        # distinguish "checked and clean" from "could not check".
        "lineage": audit["lineage"] if audit else None,
        "lineage_counts": audit["counts"] if audit else None,
        **({"unfinished_publishing": unfinished} if unfinished else {}),
        "models": models_run_on(Path(run_dir), run_lineage or {}, report),
        "code_revision": code_revision.code_revision_summary(run_lineage),
        "environment": code_revision.environment_summary(run_lineage),
        "conversations": _episodes_of(run_dir),
    }, left


def _report_of(run_dir: str) -> dict[str, Any] | None:
    """The run's latest report as it reads now (:func:`~evenwhen.runs.discovery.latest_report`);
    None where it holds none."""
    path = discovery.latest_report(run_dir)
    if not path.is_file():
        return None
    return load_json_object(path, str(path))


def _not_decided_of(run_dir: str, report: Mapping[str, Any] | None
                    ) -> tuple[dict[str, Any], untested.Untested | None]:
    """Everything the run's ``report`` left not decided and, of a whole report, what the run
    did not test (`evaluation/untested.py`); where its report is of another schema,
    why it is not read; nothing where it holds no report. Beside it, the list of what the run
    did not test, None where there is none."""
    if report is None:
        return {}, None
    if report.get("schema") != REPORT_SCHEMA:
        return {"why": f"its report is of schema {report.get('schema')!r}, and this version of "
                       f"Evenwhen reads {REPORT_SCHEMA}: judge the run again"}, None
    if report.get("pending"):
        return {"not_decided": report["not_decided"]}, None
    left = untested.of_run(run_dir, report)
    return {"not_decided": report["not_decided"], **left.as_json()}, left


def _episodes_of(run_dir: str) -> list[dict[str, Any]]:
    """The episodes a run holds, in the order it planned them: each one's id,
    its scenario and how it ended. None where it holds none."""
    rows = Path(run_dir) / run_artifacts.EPISODES
    if not rows.is_file():
        return []
    return [{"conversation_id": row.get("episode"), "scenario": row.get("scenario"),
             "status": row.get("status"), "stop_reason": row.get("stop_reason")}
            for row in in_planned_order(Path(run_dir), read_jsonl(rows), "episode")]


def _conversation(run_dir: Path, wanted: str) -> Shown:
    """One episode of a run, as its transcript: every message, response and
    call under the name a check's record gives it, so what a report names is
    found under the same name here; and for a spoken episode, each message
    and response with when it was spoken, and where its recording's tracks
    are in the run's folder, where it holds them; a recording kept only in
    the record of the run's calls is heard on the results page
    (`evaluation/results.py`)."""
    rows = run_dir / run_artifacts.EPISODES
    if not rows.is_file():
        raise NotShown(f"no {run_artifacts.EPISODES} at {rows}: this run has no conversations")
    found = [row for row in in_planned_order(run_dir, read_jsonl(rows), "episode")
             if str(row.get("episode") or "").startswith(wanted)]
    if not found:
        raise NotShown(f"{rows} has no conversation with an ID starting {wanted!r}")
    if len(found) > 1:
        named = ", ".join(str(row["episode"]) for row in found)
        raise NotShown(f"{wanted!r} matches {len(found)} conversations: {named}. Give more of "
                       "the ID")
    (row,) = found
    shown = transcript(row.get("turns") or ())
    speech = row.get("speech") or {}
    recordings = {speaker: held["path"] for speaker, held in
                  (speech.get("recordings") or {}).items() if (run_dir / held["path"]).is_file()}
    offset = speech.get("clock_offset")
    data = {"conversation_id": row["episode"], "scenario": row.get("scenario"),
            "status": row.get("status"), "stop_reason": row.get("stop_reason"),
            "transcript": shown,
            **({"recordings": recordings} if recordings else {}),
            **({"clock_offset": offset} if speech else {})}
    return Shown(data, show_text.conversation_text(run_dir, row, shown, recordings, offset))


def _metrics(run: Path) -> Shown:
    """A run's quality metrics: as its report holds them, where it has a whole report that holds
    any; otherwise each spoken episode measured from what the run keeps of it, its recording, its
    timing and its transcripts, as the record of its calls gives them; each conversation in the
    order the run planned them, and the figures over them, by scenario and by manner in the order
    the package the run played declares them. A run whose spoken episodes were recorded under
    another episode schema, or whose package snapshot under another snapshot schema, is refused as
    stale
    (:func:`~evenwhen.package.speech_figures.refuse_stale`,
    :func:`~evenwhen.package.loaded.refuse_stale_snapshot`). It only reads."""
    report = _whole_report_of(run)
    if report is not None and report.get("metrics"):
        return Shown({"conversations": [
            {key: one[key] for key in ("conversation_id", "scenario", "manner", "metrics")}
            for one in in_planned_order(run, report["conversations"], "conversation_id")
            if "metrics" in one],
            "metrics": report["metrics"]}, show_text.metrics_text(report["metrics"]))
    rows = run / run_artifacts.EPISODES
    if not rows.is_file():
        raise NotShown(f"no {run_artifacts.EPISODES} at {rows}: this run has no conversations")
    snapshot_at = run / run_artifacts.PACKAGE_SNAPSHOT
    if not snapshot_at.is_file():
        raise NotShown(f"no {run_artifacts.PACKAGE_SNAPSHOT} at {run}: the run has no record of "
                       "the package it played")
    held = in_planned_order(run, read_jsonl(rows), "episode")
    refuse_stale(held, rows)
    played = load_json_object(snapshot_at, str(snapshot_at))
    refuse_stale_snapshot(played, snapshot_at)
    episodes = [{"conversation_id": row["episode"], "scenario": row["scenario"],
                 "manner": row["manner"], "metrics": measured_in(run, row["speech"])}
                for row in held if row.get("speech")]
    if not episodes:
        raise NotShown(f"{rows} has no spoken conversations, and this run has no report that "
                       "holds metrics. A package's own metrics are worked out when a run is "
                       "judged, so judge it first")
    found = pooled(episodes, units=FIGURES, scenarios=[one["name"] for one in played["scenarios"]],
                   manners=played["manners"])
    return Shown({"conversations": episodes, "metrics": found}, show_text.metrics_text(found))


def _whole_report_of(run: Path) -> dict[str, Any] | None:
    """The run's report as it reads now, where it has a whole one this version reads; None where
    it has none."""
    path = run / run_artifacts.REPORT
    if not path.is_file():
        return None
    report = load_json_object(path, str(path))
    return (None if report.get("pending") or report.get("schema") != REPORT_SCHEMA
            else report)
