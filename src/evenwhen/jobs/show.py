"""One run shown: a summary of it, one of its conversations, or its quality metrics, as data and as
text (:mod:`~evenwhen.jobs.show_text`)."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from evenwhen.core.contracts import READABLE_REPORT_SCHEMAS, REPORT_SCHEMA, report_as_current
from evenwhen.core.data import read_jsonl
from evenwhen.core.json_contracts import load_json_object
from evenwhen.core.observer import Observer
from evenwhen.core.refusal import Refusal, RefusedValue
from evenwhen.episodes.planned import in_planned_order
from evenwhen.evaluation import untested
from evenwhen.evaluation.models_run_on import models_run_on
from evenwhen.jobs import show_text
from evenwhen.jobs.second_pass_labels import (
    answers_of_kept_by,
    flags_by_rule,
    refuse_readings_alone,
    second_pass_counted,
)
from evenwhen.package.call_record import measured_in
from evenwhen.package.loaded import refuse_stale_snapshot
from evenwhen.package.metrics import pooled
from evenwhen.package.speech_figures import FIGURES, refuse_stale
from evenwhen.package.transcript import transcript
from evenwhen.runs import artifacts as run_artifacts
from evenwhen.runs import code_revision, discovery, lineage, lineage_schema, verification
from evenwhen.runs.withheld import CustomerCopy


class NotShown(Refusal):
    """A run, a conversation or metrics with nothing to show."""


@dataclass(frozen=True)
class ShowRequest:
    """A run to show, by its directory: with ``conversation``, the one conversation whose ID
    starts so; with ``metrics``, its quality metrics; otherwise its summary, with its flags by
    rule read through the second pass by ``second_pass`` whose labels are in ``labels``, or the
    one its directory holds; as a customer's copy, ``customer``, None for the operator's own
    (:class:`~evenwhen.runs.withheld.CustomerCopy`)."""

    run: str
    observer: Observer
    conversation: str | None = None
    metrics: bool = False
    second_pass: str | None = None
    labels: Sequence[str] = ()
    customer: CustomerCopy | None = None


@dataclass(frozen=True)
class Shown:
    """What a run's showing holds, as data, and as text to read."""

    data: Mapping[str, Any]
    text: str


def show(request: ShowRequest) -> Shown:
    """The run shown as the request asks, as the customer's copy names it where the request
    asks for one. A conversation the run doesn't hold, a run with no conversations and metrics
    a run can't give raise :class:`NotShown`."""
    shown = _shown(request)
    if request.customer is None:
        return shown
    return Shown(request.customer.named(shown.data), request.customer.named(shown.text))


def _shown(request: ShowRequest) -> Shown:
    read_again = _flags_read_again(request)
    if request.conversation is not None:
        return _conversation(Path(request.run), request.conversation)
    if request.metrics:
        return _metrics(Path(request.run))
    summary, left = _summary(request.run, read_again)
    if "report" in summary:
        held = discovery.reports_said(request.run, Path(request.run) / summary["report"])
        if held is not None:
            request.observer.status(f"note: show {held}", quotes=False)
    return Shown(summary, show_text.summary_text(summary, left, read_again,
                                                 customer=request.customer is not None))


def _flags_read_again(request: ShowRequest) -> dict[str, Any] | None:
    """The run's flags by rule and the headline figures over them, as ``calibrate`` gives a
    clean desk of this one run, read through the second pass the request names, or the one the
    run's directory holds; None where there is none, or the request shows one conversation or
    the metrics. Named, a run with no whole report or none of its pairs judged is refused, and so
    is one that plants a fault: what a fault's run flags is scored against what it was built to
    break. Held in the run, each is said and shows nothing more."""
    refuse_readings_alone(request.second_pass, request.labels)
    run = Path(request.run)
    if request.second_pass is not None:
        if request.conversation is not None or request.metrics:
            raise RefusedValue("the run's flags by rule read through a second pass are shown "
                               "alone, without a conversation or the metrics",
                               cli_statement="--second-pass shows the run's flags by rule, so it "
                               "can't be combined with --conversation or --metrics")
        return flags_by_rule(run, request.second_pass,
                             answers_of_kept_by(request.second_pass, request.labels))
    if request.conversation is not None or request.metrics:
        return None
    annotator, answers = second_pass_counted(request.second_pass, request.labels, [run])
    if annotator is None:
        return None
    try:
        return flags_by_rule(run, annotator, answers)
    except Refusal as refused:
        request.observer.status(f"note: {refused.statement}", quotes=True,
                                advice=refused.advice,
                                cli_statement=f"note: {refused.cli_statement}")
        return None


def _summary(run_dir: str, read_again: dict[str, Any] | None
             ) -> tuple[dict[str, Any], untested.Untested | None]:
    """The run's summary, and what it did not test or detect, None where there is none."""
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
        **({"flags_by_rule": read_again} if read_again is not None else {}),
    }, left


def _report_of(run_dir: str) -> dict[str, Any] | None:
    """The run's latest report as it reads now (:func:`~evenwhen.runs.discovery.latest_report`);
    None where it holds none."""
    path = discovery.latest_report(run_dir)
    if not path.is_file():
        return None
    return report_as_current(load_json_object(path, str(path)))


def _not_decided_of(run_dir: str, report: Mapping[str, Any] | None
                    ) -> tuple[dict[str, Any], untested.Untested | None]:
    """Everything the run's ``report`` left not decided and, of a whole report, what the run
    did not test or detect (`evaluation/untested.py`); where its report is of another schema,
    why it is not read; nothing where it holds no report. Beside it, the list of what the run
    did not test or detect, None where there is none."""
    if report is None:
        return {}, None
    if report.get("schema") not in READABLE_REPORT_SCHEMAS:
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
    report = report_as_current(load_json_object(path, str(path)))
    return (None if report.get("pending") or report.get("schema") not in READABLE_REPORT_SCHEMAS
            else report)
