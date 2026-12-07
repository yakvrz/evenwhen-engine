"""A run's results written as one HTML page, compared with a baseline where one is named; and the
copy a customer reads, which leaves out what the run's model calls cost and names no form of a
command (:mod:`~evenwhen.runs.withheld`)."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from evenwhen.core.contracts import AS_THIS_SCHEMA
from evenwhen.core.data import write_json
from evenwhen.core.observer import Observer
from evenwhen.core.refusal import RefusedValue
from evenwhen.episodes.reported_system import NO_SPANS_EXPORTED, NO_SPANS_EXPORTED_TO_A_CUSTOMER
from evenwhen.evaluation import report_readers, results, results_run, scored_runs
from evenwhen.jobs.judged_under import judged_under, pass_at
from evenwhen.jobs.second_pass_labels import (
    answers_of_kept_by,
    refuse_readings_alone,
    second_pass_counted,
    second_pass_of_the_sides,
)
from evenwhen.runs import artifacts as run_artifacts
from evenwhen.runs import discovery
from evenwhen.runs.withheld import CustomerCopy, report_without_cost


@dataclass(frozen=True)
class ReportRequest:
    """A results page to write: of the run at ``run``, a run directory or a report beside a run;
    into ``out``; compared with the earlier version's run or runs at ``baseline``, None for no
    comparison; with the Markdown file ``interpretation`` shown under the summary, None for
    none; its flags read through the annotator ``kept_by`` whose labels are in ``tables``, in
    place of the second pass the run holds. With ``customer``, a customer's copy
    (:class:`~evenwhen.runs.withheld.CustomerCopy`): the page leaves out what the run's model
    calls cost and every command, and names each run and package as the copy says, and beside it
    go the report as ``report.json`` and ``report.md`` the same way, for a run that was judged."""

    run: str
    out: str
    observer: Observer
    baseline: str | None = None
    interpretation: str | None = None
    kept_by: str | None = None
    tables: Sequence[str] = ()
    customer: CustomerCopy | None = None


def write_report(request: ReportRequest) -> Mapping[str, Any]:
    """The results page of the run, read through the second pass the request names, or the one
    its directory holds, and against the baseline it names: its flags compared as the flags that
    are new are compared, both sides read through one annotator. What was written, as
    :func:`~evenwhen.evaluation.results.write_page` gives it, and of a customer's copy, where its
    report and rendering are."""
    refuse_readings_alone(request.kept_by, request.tables)
    kept_by, answers = request.kept_by, answers_of_kept_by(request.kept_by, request.tables)
    run, held, report = results_run.run_and_report(request.run)
    if Path(request.run).is_dir() and report is not None:
        read = discovery.latest_report(run)
        said = discovery.reports_said(run, read)
        if said is not None:
            request.observer.status(f"note: report {said}", quotes=False)
    baseline = None
    if request.baseline is not None:
        if report is None:
            raise RefusedValue(f"{run} hasn't been judged, so it has no flags to compare: judge "
                               "the run first")
        report_readers.refuse_partial(report, str(run))
        baseline, _ = pass_at(request.baseline, request.observer, judged_under(report, [run]))
        baseline_runs = list(dict.fromkeys(one for _, one, _ in baseline))
        scored_runs.distinct_runs([*baseline_runs, run])
        scored_runs.refuse_mixed_versions([*baseline, (str(held.get("run_id")), run, report)],
                                          second_pass=kept_by is None)
        if kept_by is None and not report.get("sample"):
            kept_by, answers = second_pass_of_the_sides(
                [(one, held) for _, one, held in baseline], [(run, report)])
    elif kept_by is None and report is not None and not report.get("sample"):
        kept_by, answers = second_pass_counted(None, request.tables, [run])
    written = results.write_page(run, held, report, request.out, kept_by=kept_by,
                                 answers=answers, baseline=baseline,
                                 baseline_at=str(request.baseline or ""),
                                 interpretation=request.interpretation,
                                 customer=request.customer)
    customer = request.customer
    if customer is None:
        return written
    out = Path(request.out)
    if report is not None:
        held_report, text, _ = customer_report(run, report, customer)
        write_json(out / run_artifacts.REPORT, held_report)
        (out / run_artifacts.REPORT_RENDERED).write_text(text, encoding="utf-8")
        written = {**written, "report": str(out / run_artifacts.REPORT),
                   "rendered": str(out / run_artifacts.REPORT_RENDERED)}
    return customer.named(written)


def customer_report(run: Path, report: Mapping[str, Any], customer: CustomerCopy | None = None
                    ) -> tuple[dict[str, Any], str, list[str]]:
    """The report a customer reads of the run at ``run``: ``report`` without what the run's model
    calls cost, as JSON and as ``report.md`` renders it, each naming no option of a command and
    each run and package as ``customer`` names them, None for a copy that names none, and the
    package otherwise by its own name; and the fields it left out
    (:data:`~evenwhen.runs.withheld.REPORT`). A report of a schema that names its fields otherwise
    is refused."""
    if report.get("schema") not in AS_THIS_SCHEMA:
        raise RefusedValue(f"a report of schema {report.get('schema')!r} names its fields "
                           "otherwise, so a customer's copy of it can't be made: judge the run "
                           "again")
    customer = customer or CustomerCopy()
    held, removed = report_without_cost(report)
    text = results.rendered(run, held, customer=customer)
    system = held.get("system_under_test")
    if isinstance(system, dict) and system.get("why") == NO_SPANS_EXPORTED:
        system["why"] = NO_SPANS_EXPORTED_TO_A_CUSTOMER
    named = customer.named(held)
    played = (report.get("package") or {}).get("path")
    if played:
        named["package"]["path"] = customer.called(str(played), str(report["package_name"]))
    return named, text, removed
