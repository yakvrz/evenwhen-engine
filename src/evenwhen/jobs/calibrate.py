"""Judged runs measured against what was built, injected faults and the unmodified agent, and
against each annotator's labels.

Only the reports judged under the package named are measured, and they are refused
unless one version of Evenwhen played and judged them all
(:func:`~evenwhen.evaluation.scored_runs.refuse_mixed_versions`). The package is the one the
operator names, never one a run recorded a directory for: a recorded directory may since hold
another package or none, and the reports' fingerprints say which of them were judged under the
one named.

The report's figures are read through the second reading the request names or, with none
named, the one the runs' directories hold; a comparison, which measures two judge configurations
on the same pairs, reads through none. What the package's judging was measured at, written beside
the package where each report judged after reads it, and the version's validation report count
every flag, since they say what the judging came to, and a second reading does not change that.
"""
from __future__ import annotations

import os
import shlex
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from evenwhen.core import contracts
from evenwhen.core.contracts import READABLE_REPORT_SCHEMAS, REPORT_SCHEMA
from evenwhen.core.observer import Observer
from evenwhen.core.refusal import RefusedValue
from evenwhen.core.report_format import counted
from evenwhen.core.stats import DEFAULT_RESAMPLES
from evenwhen.evaluation import (
    agreement,
    calibration_text,
    causes_page,
    disagreement_cases,
    judge_setup,
    judging_error,
    readings,
    run_conversations,
    scored_runs,
    untested,
    validation,
    validation_text,
)
from evenwhen.evaluation.causes import CAUSES_FILE, read_causes, record_cause
from evenwhen.evaluation.fault_pairs import triggered_rows
from evenwhen.evaluation.fault_score import mutation_score
from evenwhen.evaluation.fault_triggers import read_firing, write_triggered
from evenwhen.evaluation.judge_setup import setup_key, setup_of
from evenwhen.evaluation.package_records import PackageRecords
from evenwhen.jobs.judged_under import run_and_report
from evenwhen.jobs.loading import load_package
from evenwhen.jobs.second_pass_labels import second_pass_counted
from evenwhen.package.loaded import Package
from evenwhen.package.loader import DEFAULT_LOADING, PackageLoading
from evenwhen.runs.withheld import CustomerCopy


@dataclass(frozen=True)
class CalibrateRequest:
    """Judged runs to measure: the runs, each a run or a directory beneath which runs are
    found; the package as it is now, by its directory; the label tables named; where the
    package's records are kept, its table of readings the one read where no table is named,
    and its causes and its judging error read and written there; the annotator
    whose second pass counts, None for the one the runs hold; the annotators agreement is
    reported with, none for every one but each run's own judge; the file that says whether each
    fault triggered, and the one each pair of a fault's rule is written to, None for none; the
    runs figures are also given without; the bootstrap's resamples and seed; the two reports
    whose judge configurations are compared, None for none; the causes page to write, None for
    none; the cause recorded of a disagreement, why, and the version that fixes it, None for
    none; where it says what it does; ``command``, the command that asked, as the report
    shows it; how the package is loaded (:class:`~evenwhen.package.loader.PackageLoading`); and
    the customer's copy it gives and writes, None for the operator's own
    (:class:`~evenwhen.runs.withheld.CustomerCopy`); and what states what judging each setup's
    reports took, None where the caller states none
    (:attr:`~evenwhen.jobs.services.Services.judging_cost`)."""

    runs: Sequence[str]
    package: str
    tables: Sequence[str]
    records: PackageRecords
    observer: Observer
    kept_by: str | None = None
    references: Sequence[str] = ()
    firing: str | None = None
    write_triggered: str | None = None
    set_aside: Sequence[str] = ()
    resamples: int = DEFAULT_RESAMPLES
    seed: str = "0"
    compare: Sequence[str] | None = None
    causes_page: str | None = None
    cause_of: str | None = None
    cause: str | None = None
    why: str | None = None
    fixed_in: str | None = None
    command: str = "evenwhen calibrate"
    loading: PackageLoading = DEFAULT_LOADING
    customer: CustomerCopy | None = None
    judging_cost: Callable[[Sequence[tuple[Path, Mapping[str, Any]]]],
                           Mapping[str, Any] | None] | None = None


@dataclass(frozen=True)
class CalibrateResult:
    """What the runs measured: the measurement, the judging error figures written beside the
    package, None for none, the package version's validation report, what was not tested or
    detected, and the report and the validation report as text."""

    measured: Mapping[str, Any]
    figures: Mapping[str, Any] | None
    validated: Mapping[str, Any]
    untested: Mapping[str, Any]
    rendered: str
    validation: str


def _setup_named_by(given: str, observer: Observer) -> dict[str, Any]:
    """The judge configuration a report was judged under, the report a run's own
    or one beside it, as a comparison names it."""
    report = run_and_report(given, observer)[1]
    if report.get("schema") not in READABLE_REPORT_SCHEMAS:
        raise RefusedValue(f"{given} isn't a report of {REPORT_SCHEMA}, so it names "
                           "no judge configuration to compare")
    return judge_setup.setup_of(report)


def _set_aside(given: Sequence[str], runs: Mapping[Path, str]) -> set[str]:
    """The ids of the runs ``--set-aside`` names, each a run or a directory beneath
    which runs are found. One no ``--run`` holds is refused: it would change
    nothing, and say it did."""
    known = {run.resolve(): run_id for run, run_id in runs.items()}
    named: set[str] = set()
    for one in run_conversations.runs_at(given):
        at = Path(one).resolve()
        if at not in known:
            raise RefusedValue(f"{one} is set aside, and it isn't among the runs measured",
                               cli_statement=f"--set-aside names {one}, which isn't among the runs "
                               "--run names")
        named.add(known[at])
    return named


def _loaded(request: CalibrateRequest) -> Package:
    """The package as it is now, loaded without its dry run, its code where the request says."""
    return load_package(request.package, request.observer, request.loading, dry_run=False)


def calibrate(request: CalibrateRequest) -> CalibrateResult:
    """Score every whole report of the runs on what was built, planted faults and the clean
    desk, whether a fault triggered as ``--triggered`` and the mutant's marks give it, with and
    without the runs ``--set-aside`` names, and its agreement with each reader ``--reference``
    names, or with none named every reader but each scored run's own judge, by digest. Where
    ``--write-triggered`` names a file, write there each pair of a fault's rule for those to be
    filled in (`evaluation/fault_triggers.py`). The report form, then the package version's
    validation report. Nothing is written until everything is measured, but the cause
    ``--cause-of`` records, before the report is given."""
    observer = request.observer
    _refuse_a_cause_half_given(request)
    runs = scored_runs.distinct_runs(run_conversations.runs_at(request.runs))
    package = _loaded(request)
    identity = package.identity()
    requirements = [one.name for one in package.requirements]
    _refuse_a_second_pass_with_compare(request)
    kept_by, answers = ((None, None) if request.compare
                        else second_pass_counted(request.kept_by, request.tables, list(runs)))
    tables = [Path(one) for one in request.tables] or [request.records.readings]
    reads = readings.Readings(tables, request.references)
    resamples, seed = request.resamples, request.seed
    every, left = _whole_reports(runs, identity, request.package, observer)
    by_id = {run_id: run for run, run_id in runs.items()}
    folders = {run_id: os.path.relpath(run.resolve(), Path(identity["path"]).resolve())
               for run, run_id in runs.items()}
    at_version = [one for one in every
                  if (one[2].get("package") or {}).get("sha256") == identity["sha256"]]
    scored_runs.refuse_mixed_versions(at_version, package=request.package,
                                      second_pass=request.kept_by is None and not request.compare)
    standing = validation.readings_on(reads, at_version)
    firing = read_firing(request.firing) if request.firing is not None else None
    set_aside = _set_aside(request.set_aside, runs)
    scores = mutation_score(at_version, requirements, firing, set_aside, resamples, seed)
    shown = scores if answers is None else mutation_score(
        at_version, requirements, firing, set_aside, resamples, seed, kept_by, answers)
    to_settle = _pairs_to_settle(request, at_version, firing)
    judged = [(run_id, report) for run_id, _, report in at_version]
    entries = judging_error.judging_error(at_version, scores, requirements, reads, resamples, seed)
    records = request.records
    figures = (judging_error.judging_error_document(records.judging_error, identity, entries)
               if entries else None)
    validated = validation.validation(identity, requirements, judged, entries, folders,
                                      standing, records)
    if request.cause_of is not None:
        written = record_cause(records.causes, validated, request.cause_of, request.cause,
                               request.why, request.fixed_in)
        observer.status(f"recorded the cause of {request.cause_of} in "
                        f"{records.causes}: {written['cause']}, "
                        f"\"{written['why']}\"", quotes=True)
        validated = validation.validation(identity, requirements, judged, entries, folders,
                                          standing, records)
    causes = read_causes(records.causes)
    compared = _compared(request)
    measured = agreement.measure(at_version, reads, shown, causes, left, compared, resamples,
                                   seed, kept_by, answers)
    _say_what_judging_took(request, measured, at_version)
    _say_what_the_figures_count(request, kept_by if answers is not None else None, validated,
                                scores)
    if request.causes_page is not None:
        _write_the_causes_page(request, validated, judged, by_id, causes)
    figures_path = None
    if figures:
        judging_error.write_judging_error(records.judging_error, figures)
        figures_path = records.judging_error.resolve()
    if to_settle is not None:
        _say_triggered_written(request.write_triggered, write_triggered(request.write_triggered,
                                                                     to_settle), observer)
    left_untested = _untested(request, at_version, shown, package)
    return _as_given(customer := request.customer, CalibrateResult(
        measured=measured, figures=figures, validated=validated,
        untested=left_untested.as_json(),
        rendered=calibration_text.render(measured, command=request.command, tables=tables,
                                         package=identity["sha256"],
                                         untested=left_untested.markdown(),
                                         customer=customer is not None),
        validation=validation_text.render_validation(
            validated, figures_path, len(figures["entries"]) - len(entries) if figures else 0,
            customer=customer is not None)))


def _compared(request: CalibrateRequest) -> list:
    """The judge configurations of the two reports the request compares, none where it compares
    none; refused where both are of one."""
    compared = [_setup_named_by(path, request.observer) for path in request.compare or ()]
    if compared and compared[0] == compared[1]:
        raise RefusedValue("comparing judge configurations needs two reports judged under "
                           "different ones",
                           cli_statement="--compare needs two reports judged under different "
                           "judge configurations")
    return compared


def _untested(request: CalibrateRequest, at_version: list, shown: Any,
              package: Package) -> untested.Untested:
    """What the runs did not test or detect (`evaluation/untested.py`), naming no form of a
    command in a customer's copy."""
    left = untested.untested(
        [(str(run), report) for _, run, report in at_version], shown, request.package,
        {one.name: list(one.covers) for one in package.scenarios}, measured_together=True)
    return left if request.customer is None else left.without_commands()


def _as_given(customer: CustomerCopy | None, result: CalibrateResult) -> CalibrateResult:
    """``result``, the customer's copy of it where there is one
    (:class:`~evenwhen.runs.withheld.CustomerCopy`)."""
    if customer is None:
        return result
    return CalibrateResult(
        measured=customer.given(result.measured), figures=customer.named(result.figures),
        validated=customer.named(result.validated), untested=customer.named(result.untested),
        rendered=customer.named(result.rendered), validation=customer.named(result.validation))


def _refuse_a_second_pass_with_compare(request: CalibrateRequest) -> None:
    """Refuse ``--second-pass`` with ``--compare``."""
    if request.kept_by is not None and request.compare:
        raise RefusedValue("comparing two judge configurations measures them on the same pairs, "
                           "and a second pass would remove a flag from one with no match in the "
                           "other, so the two are measured separately", ": run them separately",
                           cli_statement="--compare measures two judge configurations on the "
                           "same pairs, and --second-pass would remove a flag from one with no "
                           "match in the other")


def _whole_reports(runs: Mapping[Path, str], identity: Mapping[str, Any], package: str,
                   observer: Observer) -> tuple[list, dict[str, Any]]:
    """The whole reports of ``runs`` and those of them not scored under the package, each note
    on them said."""
    every, notes = scored_runs.whole_reports(runs)
    for note in notes:
        observer.status(f"note: {note}", quotes=False)
    left = scored_runs.not_scored(runs, every, identity["sha256"], package=package)
    for one in left["runs"]:
        observer.status(f"note: {calibration_text.not_scored_said(one, customer=True)}",
                        quotes=True, advice=f": {one['fix']}")
    return every, left


def _pairs_to_settle(request: CalibrateRequest, at_version: list,
                     firing: Any) -> list | None:
    """The pairs of a fault's rule ``--write-triggered`` writes, None without it; refused where
    there is none."""
    to_settle = (triggered_rows(at_version, firing) if request.write_triggered is not None
                 else None)
    if to_settle == []:
        raise RefusedValue("no run here was played as a fault and judged under this package "
                           "version, so there's no pair of a fault's rule to write",
                           cli_statement="--write-triggered: no run here was played with "
                           "--mutant-of and judged under this package version, so there's no "
                           "pair to write")
    return to_settle


def _say_what_judging_took(request: CalibrateRequest, measured: Mapping[str, Any],
                           at_version: Sequence[tuple[Any, Path, Mapping[str, Any]]]) -> None:
    """Give each judge configuration of ``measured`` what judging its reports took, as the
    request's caller states it, None where it states none."""
    for entry in measured["setups"]:
        entry["cost"] = (request.judging_cost(
            [(run, report) for _, run, report in at_version
             if setup_key(setup_of(report)) == setup_key(entry)])
            if request.judging_cost is not None else None)


def _say_what_the_figures_count(request: CalibrateRequest, kept_by: str | None,
                                validated: Mapping[str, Any],
                                scores: Sequence[Mapping[str, Any]]) -> None:
    """Say whose labels the report's figures use, where ``kept_by`` names a second
    pass, what has no cause recorded, the ambiguous items, and the rows of ``--triggered`` that
    match no pair."""
    observer = request.observer
    if kept_by is not None:
        observer.status(f"note: the report's figures use the labels from {kept_by}. "
                        f"{contracts.JUDGING_ERROR_FILE} and the validation report count every "
                        "flag", quotes=False)
    if validated["without_cause"]:
        observer.status(f"note: {counted(validated['without_cause'], 'item')} (disagreements, "
                        "flags labelled no flag and injected faults not detected) have no cause "
                        f"in {request.records.causes}. Each is listed under "
                        "Disagreements and their causes", quotes=False)
    for line in validation_text.ambiguous_notes(validated["ambiguous"]):
        observer.status(line, quotes=True)
    for score in scores:
        if score["trigger_rows_unmatched"]:
            observer.status(f"note: {request.firing} has "
                            f"{counted(score['trigger_rows_unmatched'], 'row')} matching no pair "
                            "of a fault's rule in the reports judged under this package",
                            quotes=False)


def _write_the_causes_page(request: CalibrateRequest, validated: Mapping[str, Any],
                           judged: list, by_id: Mapping[str, Path],
                           causes: Mapping[str, Any]) -> None:
    """Write the causes page at ``--causes-page`` and say how its saved file reaches the
    package."""
    write = run_conversations.episode_shown(by_id)
    destination = request.records.causes
    page = causes_page.causes_page(
        validated, disagreement_cases.disagreement_cases(validated, judged, write),
        list(causes.values()), causes_go_to=str(destination),
        customer=request.customer is not None)
    path = Path(request.causes_page)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(page if request.customer is None else request.customer.named(page),
                    encoding="utf-8")
    request.observer.status(
        f"causes page: {request.causes_page}. Opened from disk, its Save button downloads "
        f"{CAUSES_FILE} to your downloads folder. Move it beside the package, "
        "replacing the one there", quotes=False,
        advice=f": mv ~/Downloads/{CAUSES_FILE} {shlex.quote(str(destination))}. Without a "
        "browser, record each cause with --cause-of <disagreement> --cause <cause> --why "
        "<sentence>")


def _refuse_a_cause_half_given(request: CalibrateRequest) -> None:
    """Refuse ``--cause``, ``--why`` or ``--fixed-in`` without ``--cause-of``, and ``--cause-of``
    without both ``--cause`` and ``--why``."""
    if request.cause_of is None:
        given = [(flag, what) for flag, what, value in (
            ("--cause", "a cause", request.cause), ("--why", "why", request.why),
            ("--fixed-in", "the version it was fixed in", request.fixed_in)) if value is not None]
        if given:
            raise RefusedValue(f"{' and '.join(what for _, what in given)} go with the "
                               "disagreement the cause is of, and none is named",
                               cli_statement=f"{' and '.join(flag for flag, _ in given)} go with "
                               "--cause-of, which names the disagreement the cause is of")
    elif request.cause is None or not (request.why or "").strip():
        raise RefusedValue("recording the cause of a disagreement needs the cause, and why in a "
                           "sentence",
                           cli_statement="--cause-of needs --cause and --why: the cause, and why "
                           "in a sentence")


def _say_triggered_written(path: str, written: Mapping[str, int], observer: Observer) -> None:
    """Where ``--write-triggered`` wrote its rows, how many are filled in, and how to fill in
    the rest."""
    left = written["rows"] - written["filled"]
    kept = f", keeping {written['kept']} already filled in" if written["kept"] else ""
    wrote = (f"wrote {counted(written['rows'], 'row')} to {path}{kept}: {written['filled']} "
             f"filled in and {left} null")
    passed = f"pass the file to --triggered: --triggered {shlex.quote(path)}"
    observer.status(
        wrote + (". For each null row, read the conversation, set triggered to true or false and "
                 "read_from to what showed it, then give the file as where the fault triggered"
                 if left else ". Give the file as where the fault triggered"), quotes=False,
        advice=(". For each null row, read the conversation with `evenwhen show <run> "
                "--conversation <conversation_id>`, set triggered to true or false and read_from "
                f"to what showed it, then {passed}" if left else f". {passed[0].upper()}"
                f"{passed[1:]}"), cli_statement=wrote)
