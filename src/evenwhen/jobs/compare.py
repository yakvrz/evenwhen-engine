"""Comparing two runs, or two versions of an agent: side by side, paired conversation by
conversation, as two passes over the same inputs, or as the flags the new version has that the
baseline does not."""
from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from evenwhen.core.contracts import READABLE_REPORT_SCHEMAS
from evenwhen.core.observer import Observer
from evenwhen.core.refusal import RefusedValue
from evenwhen.evaluation import (
    calibration_text,
    reliability,
    reliability_text,
    run_conversations,
    scored_runs,
    versions,
)
from evenwhen.evaluation.comparison_files import write_comparison
from evenwhen.evaluation.comparison_stats import DEFAULT_ALPHA, DEFAULT_CONFIDENCE, PairedTest
from evenwhen.evaluation.comparison_text import render_comparison
from evenwhen.evaluation.judge_setup import judges
from evenwhen.evaluation.judgings_compared import judgings_compared
from evenwhen.evaluation.judgings_compared_text import render_judgings_compared
from evenwhen.evaluation.new_flags import new_flags
from evenwhen.evaluation.new_flags_text import regression_said, render_new_flags
from evenwhen.evaluation.paired_comparison import (
    ComparedRun,
    experimental_flags,
    paired_comparison,
    second_pass_came_to,
    through_second_pass,
)
from evenwhen.evaluation.paired_text import render_paired
from evenwhen.evaluation.pairing import first_states, require_one_play, scenarios_compared
from evenwhen.evaluation.report_comparison import compare_runs
from evenwhen.jobs.judged_under import judged_under, pass_at, run_and_report
from evenwhen.jobs.second_pass_labels import (
    answers_of_kept_by,
    refuse_readings_alone,
    second_pass_of_the_sides,
)
from evenwhen.runs import artifacts as run_artifacts
from evenwhen.runs import discovery, lineage_schema
from evenwhen.runs.withheld import CustomerCopy


@dataclass(frozen=True)
class CompareRequest:
    """Two runs to compare: the baseline and the new version, each a run directory, a report
    beside a run or, for some comparisons, a directory holding a pass's runs; the new version
    None where only how far one pass agrees with itself is asked. Paired, as two passes over the
    same inputs (``reliability``), or for the flags that are new (``new``); otherwise side by
    side. ``kept_by`` names the annotator whose labels in ``tables`` say which flags count, in
    place of the second pass the runs hold. The significance level, the confidence and the
    tolerance the tests use; the directory the comparison is written to, None for none;
    ``command``, the command that asked, as a comparison of passes shows it; and the customer's
    copy it gives and writes, None for the operator's own
    (:class:`~evenwhen.runs.withheld.CustomerCopy`)."""

    left: str
    right: str | None
    observer: Observer
    paired: bool = False
    reliability: bool = False
    new: bool = False
    kept_by: str | None = None
    tables: Sequence[str] = ()
    alpha: float = DEFAULT_ALPHA
    confidence: float = DEFAULT_CONFIDENCE
    tolerance: float | None = None
    out_dir: str | None = None
    fail_on_regression: bool = False
    command: str = "evenwhen compare"
    customer: CustomerCopy | None = None


@dataclass(frozen=True)
class CompareResult:
    """A comparison, as data and as text, and, of the flags that are new, each regression
    against the baseline it holds."""

    comparison: Mapping[str, Any]
    rendered: str
    regressions: Sequence[str] = ()


def compare(request: CompareRequest) -> CompareResult:
    """Two runs side by side, matched episode by episode, as two passes over the same inputs
    (:func:`_reliability`), or as what the second flags that the first does not
    (:func:`_new_flags`). Each side of the first two is a run directory, read through its own
    report, or a report of a run, such as one judged beside it under another package or judge.
    Flags count the way a run's own report counts them: a flag from the LLM judge that the
    second pass rejected doesn't, the second pass being the one the request names, or the one the
    run directories hold (:func:`second_pass_of_the_sides`). A report of a sample is the judge's
    own reading of it, and isn't read through a second pass, nor is a report of a schema the
    comparison refuses."""
    if (request.kept_by is not None or request.tables) and request.reliability:
        raise RefusedValue("a second pass and label tables say which flags count, and a "
                           "reliability comparison counts no flags: it compares answers",
                           cli_statement="--second-pass and --labels say which flags count, and "
                           "--reliability counts no flags: it compares answers")
    if request.fail_on_regression and not request.new:
        raise RefusedValue("failing on a regression reads the new flags a comparison finds, and "
                           "no comparison of new flags is asked for", ": pass --new",
                           cli_statement="--fail-on-regression exits non-zero on what --new "
                           "finds")
    if request.reliability:
        return _reliability(request)
    if request.right is None:
        raise RefusedValue("a comparison needs two runs: the baseline and the new version. Only "
                           "a reliability comparison reads one",
                           cli_statement="compare needs two runs: the baseline and the new "
                           "version. Only --reliability reads one")
    if request.new:
        return _new_flags(request, request.right)
    return _side_by_side(request, request.right)


def _lineage_of(run_dir: str | Path) -> dict[str, Any]:
    """A run's lineage, including its episodes and scenarios."""
    held = lineage_schema.load_lineage(run_dir)
    if held is None:
        raise RefusedValue(f"{run_dir} has no {run_artifacts.LINEAGE}, so what it played is "
                           "unknown. A paired comparison needs both runs' lineage")
    return held


def _package_played(run_dir: Path) -> dict[str, Any] | None:
    """The package as a run played it, where the run holds its snapshot."""
    path = run_dir / run_artifacts.PACKAGE_SNAPSHOT
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def _reliability(request: CompareRequest) -> CompareResult:
    """How far two passes over the same inputs agree, each side a judged run or a directory
    beneath which a pass's runs are found, scoring neither: the share of verdicts that changed
    and Cohen's kappa, over the pairs a model answered on both, and each rule's answers across
    plays of one scenario, which is all a single pass shows. Refused where two hold no pair in
    common under one judge configuration: there is nothing to compare. Reads what the reports
    hold, and writes the comparison where the request says."""
    observer = request.observer
    if request.paired or request.new:
        raise RefusedValue("a reliability comparison says how far two passes agree, so it can't "
                           "also pair the runs or list new flags",
                           cli_statement="--reliability says how far two passes agree, so it "
                           "can't be combined with --paired or --new")
    first = run_conversations.runs_at([request.left])
    second = run_conversations.runs_at([request.right]) if request.right is not None else {}
    runs = scored_runs.distinct_runs([*first, *second])
    every, notes = scored_runs.whole_reports(runs)
    for note in notes:
        observer.status(f"note: {note}", quotes=False)
    left = scored_runs.not_scored(runs, every)
    for one in left["runs"]:
        observer.status(
            f"note: {calibration_text.not_scored_said(one, 'compared', customer=True)}",
            quotes=True, advice=f": {one['fix']}")
    scored_runs.refuse_mixed_versions(every, second_pass=False)
    entries = reliability.reliability([one for one in every if one[1] in first],
                                      [one for one in every if one[1] in second])
    if request.right is not None and not any(one["judged_twice"] for one in entries):
        raise RefusedValue(f"{request.left} and {request.right} have no conversation and rule in "
                           "common under one judge configuration, so there is nothing to compare")
    return _written(request, {"reliability": entries, "not_compared": left},
                    reliability_text.render_reliability(entries, left, command=request.command,
                                                        customer=request.customer is not None))


def _written(request: CompareRequest, comparison: Mapping[str, Any], rendered: str,
             regressions: Sequence[str] = ()) -> CompareResult:
    """The comparison as the request asks for it, the operator's or the customer's copy, written
    where it says."""
    if request.customer is not None:
        comparison = request.customer.given(comparison)
        rendered = request.customer.named(rendered)
        regressions = request.customer.named(list(regressions))
    if request.out_dir:
        write_comparison(comparison, rendered, request.out_dir)
    return CompareResult(comparison, rendered, regressions)


def _new_flags(request: CompareRequest, right: str) -> CompareResult:
    """What the candidate flags that the baseline does not (:func:`new_flags`), calling no
    model, written where the request says, with each regression against the baseline it holds:
    a new flag from a code check or a rule whose flag rate rose (:func:`regression_said`). A flag
    decided by a model counts as the answers of the reader the request names in the tables it
    names say, or, with none named, as those of the second pass the sides' run directories hold
    say (:func:`second_pass_of_the_sides`)."""
    observer = request.observer
    if request.paired:
        new = "lists the flags on this version that the baseline doesn't have"
        raise RefusedValue(f"a comparison of new flags {new}, so it can't also pair the runs",
                           cli_statement=f"--new {new}, so it can't be combined with --paired")
    refuse_readings_alone(request.kept_by, request.tables)
    kept_by, answers = request.kept_by, answers_of_kept_by(request.kept_by, request.tables)
    candidate, candidate_left = pass_at(right, observer)
    candidate_runs = list(dict.fromkeys(run for _, run, _ in candidate))
    baseline, baseline_left = pass_at(request.left, observer,
                                      judged_under(candidate[0][2], candidate_runs))
    baseline_runs = list(dict.fromkeys(run for _, run, _ in baseline))
    scored_runs.distinct_runs([*baseline_runs, *candidate_runs])
    scored_runs.refuse_mixed_versions([*baseline, *candidate], second_pass=kept_by is None)
    if kept_by is None:
        kept_by, answers = second_pass_of_the_sides(
            [(run, report) for _, run, report in baseline],
            [(run, report) for _, run, report in candidate])
    comparison = {**new_flags(baseline, candidate, baseline_at=str(request.left),
                              candidate_at=str(right), kept_by=kept_by,
                              answers=answers, alpha=request.alpha),
                  "not_compared": {"baseline": baseline_left, "candidate": candidate_left}}
    return _written(request, comparison,
                    render_new_flags(comparison, customer=request.customer is not None),
                    regression_said(comparison))


def _the_two_sides(request: CompareRequest, right_given: str
                   ) -> tuple[Path, dict[str, Any], Path, dict[str, Any]]:
    """Each side's run and report, the left's first: paired, each read through its report
    judged under the other's package version and judge, and refused unless each scenario was
    played once on each; refused where the two were played or judged by different versions of
    Evenwhen."""
    observer, paired, left_given = request.observer, request.paired, request.left
    if paired and Path(left_given).is_file() and Path(right_given).is_dir():
        # The baseline is the report named, so the new version's run is read through its
        # report judged under the baseline's package version and judge.
        left_run, left = run_and_report(left_given, observer)
        right_run, right = run_and_report(right_given, observer, judged_under(left, [left_run]))
    else:
        right_run, right = run_and_report(right_given, observer)
        left_run, left = None, None
    if paired and Path(left_given).exists():
        left_at = Path(left_given) if Path(left_given).is_dir() else Path(left_given).parent
        require_one_play(_lineage_of(left_at), _lineage_of(right_run), _package_played(left_at),
                         _package_played(right_run))
    if left is None:
        left_run, left = run_and_report(
            left_given, observer, judged_under(right, [right_run]) if paired else None)
    if (left.get("run") or {}).get("run_id") != (right.get("run") or {}).get("run_id"):
        versions.refuse_mixed([
            versions.judged(run, report, name=versions.report_named(
                run, Path(given) if Path(given).is_file() else None),
                second_pass=request.kept_by is None)
            for given, run, report in ((left_given, left_run, left),
                                       (right_given, right_run, right))])
    return left_run, left, right_run, right


def _run_of(given: str) -> Path:
    """The run directory a side of a comparison names: itself, or the run a report sits in."""
    path = Path(given)
    return (path if path.is_dir() else path.parent).resolve()


def _judged_apart(request: CompareRequest, right_given: str
                  ) -> tuple[Mapping[str, Any], Mapping[str, Any]] | None:
    """The two reports a paired comparison names, each a report or a run's directory read
    through its own report, where they are of one run and were judged by different judges or
    under different prompt versions; None otherwise."""
    if not request.paired or _run_of(request.left) != _run_of(right_given):
        return None
    left, right = (run_and_report(given, request.observer)[1]
                   for given in (request.left, right_given))
    if (judges(left), left.get("prompt_version")) == (judges(right), right.get("prompt_version")):
        return None
    return left, right


def _side_by_side(request: CompareRequest, right_given: str) -> CompareResult:
    """The two runs side by side, matched conversation by conversation where paired, written
    where the request says; two reports of one run judged apart, paired, compared as two
    judgings of it (:func:`~evenwhen.evaluation.judgings_compared.judgings_compared`)."""
    apart = _judged_apart(request, right_given)
    if apart is not None:
        named = tuple(Path(given).name if Path(given).is_file()
                      else discovery.latest_report(given).name
                      for given in (request.left, right_given))
        comparison = judgings_compared(*apart, (named[0], named[1]))
        return _written(request, comparison, render_judgings_compared(comparison))
    left_run, left, right_run, right = _the_two_sides(request, right_given)
    refuse_readings_alone(request.kept_by, request.tables)
    kept_by, answers = request.kept_by, answers_of_kept_by(request.kept_by, request.tables)
    if kept_by is None:
        kept_by, answers = second_pass_of_the_sides([(left_run, left)], [(right_run, right)])
    if any(report.get("sample") or report.get("schema") not in READABLE_REPORT_SCHEMAS
           for report in (left, right)):
        kept_by, answers = None, None
    compared = (scenarios_compared(_lineage_of(left_run), _lineage_of(right_run))
                if request.paired else None)
    second_pass = None if answers is None else {
        "annotator": kept_by,
        **{side: second_pass_came_to(run, report, answers, compared)
           for side, run, report in (("left", left_run, left), ("right", right_run, right))}}
    experimental = {"left": experimental_flags(left), "right": experimental_flags(right)}
    left, right = (through_second_pass(left_run, left, answers),
                   through_second_pass(right_run, right, answers))
    if request.paired:
        comparison = paired_comparison(
            ComparedRun(left, _lineage_of(left_run), _package_played(left_run),
                        first_states(left_run)),
            ComparedRun(right, _lineage_of(right_run), _package_played(right_run),
                        first_states(right_run)),
            test=PairedTest(request.alpha, request.confidence, request.tolerance),
            second_pass=second_pass, experimental=experimental)
        rendered = render_paired(comparison)
    else:
        comparison = compare_runs(left, right, second_pass=second_pass, experimental=experimental)
        rendered = render_comparison(comparison)
    return _written(request, comparison, rendered)
