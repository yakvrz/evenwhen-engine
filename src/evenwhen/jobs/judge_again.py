"""Judging a run already played. A judging pays for the judge only; what it is asked and what it
comes to are in `jobs/judge_request.py`."""
from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from evenwhen.core import command_line
from evenwhen.core.data import read_jsonl
from evenwhen.core.observer import Observer
from evenwhen.core.refusal import Refusal, as_refusal
from evenwhen.core.report_format import counted
from evenwhen.core.unfinished import BY_JUDGING, Unfinished
from evenwhen.episodes.deadline import Cancelled
from evenwhen.episodes.stops import CANCELLED
from evenwhen.evaluation import carried as recording
from evenwhen.evaluation.estimate_request import (
    conversations_put,
    judged_rows_of,
    judging_to_estimate,
)
from evenwhen.evaluation.judged_before import judged_in_full
from evenwhen.evaluation.judging_stopped import DeadlinePassed
from evenwhen.jobs.judge_request import JudgeRequest, JudgeResult, JudgeSettings
from evenwhen.jobs.judged_with import as_the_run_was_judged
from evenwhen.jobs.judging_pass import (
    PassSetup,
    judging_pass,
    say_judged,
    say_the_deadline_stopped_the_judging,
    say_where_a_cited_passage_is_not_in_the_instructions,
    say_where_the_snapshots_do_not_fit,
)
from evenwhen.jobs.loading import load_package, say_what_the_load_said
from evenwhen.jobs.models import (
    JudgingModels,
    priced_judges,
    refused_judge_model,
    the_brief_check_model,
    the_second_pass_model,
)
from evenwhen.jobs.run_files import (
    holding_the_run,
    reports_written,
    say_where_publishing_was_finished,
    say_where_the_run_is_kept,
)
from evenwhen.jobs.second_pass import the_second_pass
from evenwhen.package.loaded import Package
from evenwhen.runs import artifacts as run_artifacts
from evenwhen.runs import lineage_schema, verification
from evenwhen.runs.spending import Spending, refuse_over_the_limit


class NothingToJudge(Refusal):
    """A run with no conversations to judge."""

    def __init__(self, run: Path) -> None:
        super().__init__(f"{run} has no conversations to judge: no run there has been played",
                         ". Point --run at a run directory that's been played",
                         cli_statement=f"{run} has no conversations to judge")


def judge(request: JudgeRequest) -> JudgeResult:
    """Judge a run whose episodes are already on disk, paying for the judging only: the path a
    run takes when its judging died after its episodes were played, or was never asked to judge,
    and the path a changed requirement takes over episodes already paid for."""
    settings, observer, run_path = request.settings, request.observer, request.run_dir
    if not run_path.is_dir():
        raise NothingToJudge(run_path)
    if request.into is None:
        say_where_the_run_is_kept(run_path, observer)
        with holding_the_run(run_path):
            return _judge(request, run_path)
    source, run_path = run_path, request.into
    package = load_package(settings.package, observer, request.loading, quietly=True)
    _refuse_what_the_recording_lacks(settings, source, package)
    say_where_the_run_is_kept(run_path, observer)
    run_path.mkdir(parents=True, exist_ok=True)
    with holding_the_run(run_path):
        if recording.carry(source, run_path):
            observer.status(f"copied {source} into {run_path}", quotes=False)
        return _judge(request, run_path, package)


def _refuse_what_the_recording_lacks(settings: JudgeSettings, source: Path,
                                     package: Package) -> None:
    """Refuse, before anything is written, a recorded run that lacks what a
    page of the requirements in scope shows (:func:`~evenwhen.evaluation.carried.missing`)."""
    try:
        chosen = package.select_requirements(settings.requirements)
    except ValueError as exc:
        raise as_refusal(exc) from exc
    rows = recording.recorded_rows(source)
    lacking = recording.missing(rows, [one.name for one in chosen if one.instructions])
    if lacking is not None:
        raise Refusal(f"{source}: {lacking.statement}", lacking.advice,
                      cli_statement=f"{source}: {lacking.cli_statement}")


def _judge(request: JudgeRequest, run_path: Path, package: Package | None = None) -> JudgeResult:
    """The judging, its run's lock held; ``package`` is the package where the job has loaded it
    already, and its load has said nothing yet."""
    observer = request.observer
    say_where_publishing_was_finished(run_path, observer, held=True)
    if not (run_path / run_artifacts.EPISODES).is_file():
        raise NothingToJudge(run_path)
    settings = as_the_run_was_judged(request.settings, run_path, request.settings.chosen,
                                     observer)
    judge_model = refused_judge_model(settings)
    brief_check_model = the_brief_check_model(settings, any(
        row.get("speech") for row in read_jsonl(run_path / run_artifacts.EPISODES)))
    settings, second_pass_model = the_second_pass_model(settings, judge_model)
    request = dataclasses.replace(request, settings=settings)
    _refuse_a_changed_run(run_path)
    if package is None:
        package = load_package(settings.package, observer, request.loading)
    else:
        say_what_the_load_said(package, observer)
    say_where_the_snapshots_do_not_fit(run_path, package, observer)
    say_where_a_cited_passage_is_not_in_the_instructions(run_path, package, observer)
    try:
        chosen = package.select_requirements(settings.requirements)
    except ValueError as exc:
        raise as_refusal(exc) from exc
    if _judged_in_full(request, package, run_path, judge_model, brief_check_model):
        chosen = package.select_requirements(None)
    models = JudgingModels(judge_model, brief_check_model, second_pass_model)
    # The estimate and the pass share each conversation as recorded, with the pages and the
    # speech models' results kept on it, so the pass doesn't work them out again.
    judged_rows = judged_rows_of(package, run_path)
    asked = judging_to_estimate(
        package.as_json(), run_path, conversations_put(package, judged_rows, chosen, None),
        priced_judges(settings, models), at_once=settings.max_parallelism)
    estimate = request.services.estimates(request.recorded_runs, run_path).judging(asked)
    if request.estimate_only:
        return JudgeResult(run_dir=run_path, estimate=estimate)
    assert request.max_cost is not None
    refuse_over_the_limit(estimate, request.max_cost, "judge")
    deadline = request.deadline._replace(
        cancel=Spending(run_path, request.max_cost).after(request.deadline.cancel))
    setup = PassSetup(settings, request.clients, observer, request.recorded_runs,
                      settings.max_parallelism, deadline, settings.requirements,
                      services=request.services)
    try:
        result = judging_pass(setup, package, run_path, models, estimate,
                              judged_rows=judged_rows)
    except DeadlinePassed:
        say_the_deadline_stopped_the_judging("judge", request.deadline.seconds, run_path,
                                             settings.package, observer)
        return _stopped(run_path, "deadline")
    except Cancelled as cancelled:
        return _said_it_stopped(cancelled, run_path, observer)
    second_pass = (the_second_pass(setup, package, run_path, result["artifacts"]["report"],
                                   request.deadline.seconds)
                   if second_pass_model is not None else None)
    say_judged(run_path, result, observer, second_pass)
    _say_what_was_left_out(settings, run_path, result, observer)
    return JudgeResult(run_dir=run_path,
                       reports=reports_written(run_path, result, second_pass))


def _said_it_stopped(cancelled: Cancelled, run_path: Path, observer: Observer) -> JudgeResult:
    """Say that the judging stopped where its caller cancelled it, and how to finish it; the
    judging, stopped short of its report."""
    stopped = (f"the judging stopped ({cancelled.reason}), so no more prompts were sent and no "
               f"report was written. The answers so far are kept beside {run_path} in "
               f"{run_artifacts.ANSWERS}. Judging again pays only for prompts not answered yet.")
    observer.status(stopped, quotes=False, cli_statement=f"judge: {stopped}")
    return _stopped(run_path, CANCELLED)


def _stopped(run_path: Path, stopped_by: str) -> JudgeResult:
    """A judging of the run at ``run_path`` that ``stopped_by`` stopped short of its report,
    which judging the run again finishes."""
    return JudgeResult(run_dir=run_path, failed=True,
                       unfinished=Unfinished(stopped_by, BY_JUDGING))


def _refuse_a_changed_run(run_path: Path) -> None:
    """Refuse a run whose files no longer match what its lineage records."""
    recorded = lineage_schema.load_lineage(run_path)
    if recorded is not None:
        try:
            verification.refuse_changed(recorded, run=run_path)
        except ValueError as exc:
            raise as_refusal(exc) from exc


def _say_what_was_left_out(settings: JudgeSettings, run_path: Path, result: Mapping[str, Any],
                           observer: Observer) -> None:
    """Where a judging of part of the run wrote a report holding only the rules it judged, how
    many of the package's that is, and the command that judges them all."""
    left = len(result.get("rules_not_judged") or ())
    if not left:
        return
    held = len(result["requirements"])
    command = command_line.command(["evenwhen", "judge", "--package", str(settings.package),
                                    "--run", str(run_path)])
    holds = (f"note: this report holds only the {counted(held, 'rule')} judged again, of the "
             f"package's {held + left}, so its figures say nothing about the other {left}")
    reuses = ("it reuses the answers kept beside the run, so it costs nothing where nothing "
              "changed")
    observer.status(
        f"{holds}. Judging all {held + left} under this package version, with the same models, "
        f"{reuses.removeprefix('it ')}", quotes=False,
        advice=f". The same command without --requirements, {command} with the same models and "
        f"--max-cost, judges all {held + left} under this package version: {reuses}",
        cli_statement=holds)


def _judged_in_full(request: JudgeRequest, package: Package, run_path: Path,
                    judge_model: str, brief_check_model: str | None) -> bool:
    """Whether a pass limited to some rules judges every rule in full, since the report it
    would replace their rows in wasn't judged under this version of Evenwhen with these models
    (:func:`~evenwhen.evaluation.judged_before.judged_in_full`), saying so. The pass is priced
    and judged in full, and the earlier report is kept."""
    settings = request.settings
    if settings.requirements is None:
        return False
    found = judged_in_full(
        package, run_path, judge=(judge_model, settings.judge_reasoning_effort),
        brief_check=((brief_check_model, settings.brief_check_reasoning_effort)
                     if brief_check_model is not None else None))
    if found is None:
        return False
    name, why = found
    replaces = ("replaces rows only in a report judged under this version of Evenwhen, and "
                f"{run_path / name} wasn't, because {why}. Every rule is judged in full, and the "
                "earlier report is kept")
    request.observer.status(f"note: judging some of the rules {replaces}", quotes=False,
                            cli_statement=f"note: --requirements {replaces}")
    return True
