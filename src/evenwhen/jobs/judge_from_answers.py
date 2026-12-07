"""Judging a run from an answers file: the judge's replies taken from a file an answerer wrote,
calling no model and costing nothing (`evaluation/answered.py`), or the file checked against
the prompts it answers, writing nothing (`evaluation/answers_lint.py`)."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from evenwhen.core.contracts import NO_REASONING
from evenwhen.core.judge_protocol import PROTOCOL_VERSION
from evenwhen.core.observer import Observer
from evenwhen.core.refusal import as_refusal
from evenwhen.core.report_format import counted
from evenwhen.evaluation import report_readers, selections
from evenwhen.evaluation.answered import Answers, kept_pages, orphaned, read_answers
from evenwhen.evaluation.answers_lint import lint_answers
from evenwhen.evaluation.judge_in_process import InProcessJudge
from evenwhen.evaluation.judge_reply import LAYOUTS
from evenwhen.evaluation.judging import JudgingSettings, judge_run
from evenwhen.evaluation.run_records import RunRecords
from evenwhen.jobs.judge_again import (
    JudgeRequest,
    JudgeResult,
    JudgeSettings,
    answered_by,
    selection_named,
)
from evenwhen.jobs.judging_pass import judging_recorded, say_judged, say_what_was_set_aside
from evenwhen.jobs.run_files import reports_written
from evenwhen.jobs.run_price import charged_by, run_rates
from evenwhen.package.loaded import Package
from evenwhen.runs import artifacts as run_artifacts
from evenwhen.runs import lineage


def judged(request: JudgeRequest, package: Package, run_path: Path) -> JudgeResult:
    """The run at ``run_path`` judged from the request's answers file, or, where the request
    only checks the file, the file checked."""
    return (_linted if request.settings.lint else _judged)(request, package, run_path)


def _judged(request: JudgeRequest, package: Package, run_path: Path) -> JudgeResult:
    """Judge a run with the replies the answers file gives, calling no model. While a page is
    pending, write the pages still unanswered beside the run and a partial report, and say how
    many pages and where."""
    settings, observer = request.settings, request.observer
    if not Path(str(settings.answers)).exists():
        observer.status(f"note: {settings.answers} doesn't exist yet, so it answers no prompt",
                        quotes=False)
    try:
        with judging_recorded(run_path, answered_by(settings), NO_REASONING,
                              selection=settings.selection):
            answers, result = _answered(request, package, run_path)
    except ValueError as exc:
        raise as_refusal(exc) from exc
    ignored = answers.unmet()
    if ignored:
        observer.status(f"note: ignored {counted(ignored, 'answer')} in {settings.answers} to "
                        "prompts this pass didn't need", quotes=False)
    _say_where_answers_were_given_under_another_protocol(settings, run_path, answers, observer)
    lineage.record_artifacts(run_path, run_artifacts.run_files(run_path),
                             rewritten=run_artifacts.judging_files(
                                 run_path, answers.model, selection=settings.selection))
    written = result["artifacts"]
    if "prompts" in result:
        pages = run_path / result["prompts"]["file"]
        observer.status(
            f"{counted(result['prompts']['pending'], 'prompt')} pending, written to {pages}. "
            f"Answer each in {settings.answers} and judge again. The report is partial, with "
            f"{counted(report_readers.pending(result), 'result')} pending: "
            f"{run_path / written['report']}", quotes=False)
        say_what_was_set_aside(run_path, result, observer)
        observer.output(json.dumps({"run_dir": str(run_path),
                                    "pending": result["prompts"]["pending"],
                                    "prompts": str(pages), "artifacts": written}, sort_keys=True))
        return JudgeResult(run_dir=run_path, pending=True, charged_usd=charged_by(result),
                           reports=reports_written(run_path, result))
    say_judged(run_path, result, observer)
    return JudgeResult(run_dir=run_path, charged_usd=charged_by(result),
                       reports=reports_written(run_path, result))


def _linted(request: JudgeRequest, package: Package, run_path: Path) -> JudgeResult:
    """Each problem judging from the answers file would meet, and each answer it would ignore,
    writing nothing; failed where judging would refuse the file or leave a page unanswered."""
    settings, observer = request.settings, request.observer
    try:
        problems, ahead = lint_answers(
            package=package, run_dir=run_path, path=settings.answers,
            answered_by=answered_by(settings), only=settings.requirements,
            max_parallelism=settings.max_parallelism,
            drawn=(selections.drawn_in_run(selection, package, run_path)
                   if (selection := selection_named(request)) is not None else None))
    except ValueError as exc:
        raise as_refusal(exc) from exc
    for problem in problems:
        observer.output(str(problem))
    refusing = sum(one.refuses for one in problems)
    pages = run_path / run_artifacts.PAGES
    observer.status(
        f"{counted(refusing, 'error')} and {counted(len(problems) - refusing, 'note')} in "
        f"{settings.answers} against {pages if pages.is_file() else 'no prompts pending'}"
        + (f". Its answers cover {counted(ahead, 'prompt')} not pending yet, which the next pass "
           "writes" if ahead else ""), quotes=False)
    return JudgeResult(run_dir=run_path, failed=bool(refusing))


def _answered(request: JudgeRequest, package: Package,
              run_path: Path) -> tuple[Answers, dict[str, Any]]:
    """One judging pass from the answers file as it stands: the answers it
    gives, and the pass."""
    settings = request.settings
    answers = read_answers(settings.answers, answered_by(settings))
    return answers, judge_run(package=package, run_dir=run_path,
                              settings=JudgingSettings(
                                  InProcessJudge(answers, at_once=settings.max_parallelism,
                                                 records=RunRecords.beside(run_path)),
                                  rates=request.controls.rates or run_rates(run_path),
                                  records=request.records),
                              only=settings.requirements, selection=selection_named(request),
                              observer=request.observer)


def _say_where_answers_were_given_under_another_protocol(settings: JudgeSettings,
                                                         run_path: Path, answers: Answers,
                                                         observer: Observer) -> None:
    """Warn where the file answers pages kept beside the run that were written under another
    version of the judge's protocol, which this pass did not ask."""
    earlier = {fingerprint: kept for fingerprint, kept in kept_pages(run_path).items()
               if kept[0] != PROTOCOL_VERSION and kept[0] in LAYOUTS}
    pages = {fingerprint: page for fingerprint, (_protocol, page) in earlier.items()}
    lost = orphaned(answers, pages)
    if not lost:
        return
    protocols = ", ".join(sorted({earlier[fingerprint][0] for fingerprint in lost}))
    observer.status(
        f"warning: {counted(len(lost), 'answer')} in {settings.answers} answered prompts written "
        f"under {protocols}. This judge writes its prompts under {PROTOCOL_VERSION}, so it can't "
        "use them: an answer counts only for the prompt it was given on. Answer the prompts "
        "pending under this version", quotes=False)
