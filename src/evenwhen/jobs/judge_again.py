"""Judging a run already played, by a judge model or from an answers file.

A judging pays for the judge only. One from an answers file takes the judge's replies from a
file an answerer wrote, calls no model, and costs nothing; the caller supplies it
(:attr:`~evenwhen.jobs.services.Services.answers`).
"""
from __future__ import annotations

import dataclasses
import shlex
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from evenwhen.authoring.words import Requirement
from evenwhen.core import command_line
from evenwhen.core.contracts import NO_REASONING
from evenwhen.core.data import read_jsonl
from evenwhen.core.model_clients import ModelClients
from evenwhen.core.observer import Observer
from evenwhen.core.price_limit import PriceLimitReached
from evenwhen.core.refusal import Refusal, RefusedValue, as_refusal
from evenwhen.core.report_format import counted, dollars
from evenwhen.core.unfinished import BY_JUDGING, Unfinished
from evenwhen.episodes.deadline import Cancelled, Deadline
from evenwhen.episodes.stops import CANCELLED, PRICE_LIMIT, ServiceFailed
from evenwhen.evaluation import carried as recording
from evenwhen.evaluation import selections
from evenwhen.evaluation.estimate_request import (
    conversations_put,
    judged_rows_of,
    judging_to_estimate,
)
from evenwhen.evaluation.judge_names import ANSWERED_BY
from evenwhen.evaluation.judged_before import judged_in_full
from evenwhen.evaluation.judging import JUDGED_AT_ONCE
from evenwhen.evaluation.judging_stopped import DeadlinePassed, SpendReached
from evenwhen.evaluation.package_records import PackageRecords
from evenwhen.jobs.judged_with import as_the_run_was_judged
from evenwhen.jobs.judging_pass import (
    PassSetup,
    judging_pass,
    say_judged,
    say_the_deadline_stopped_the_judging,
    say_where_a_cited_passage_is_not_in_the_instructions,
    say_where_the_snapshots_do_not_fit,
)
from evenwhen.jobs.loading import load_package, say_what_the_load_said, the_mutant
from evenwhen.jobs.models import (
    NO_BRIEF_CHECK,
    NO_SECOND_PASS,
    Judges,
    JudgingModels,
    priced_judges,
    refuse_a_judge_model,
    refused_judge_model,
    say_the_audio_judge_is_experimental,
    the_brief_check_model,
    the_hearing_model,
    the_second_pass_model,
)
from evenwhen.jobs.play_settings import RunControls
from evenwhen.jobs.play_stops import what_it_needs
from evenwhen.jobs.run_files import (
    holding_the_run,
    reports_written,
    say_where_publishing_was_finished,
    say_where_the_run_is_kept,
)
from evenwhen.jobs.run_price import (
    charged_by,
    charged_by_the_second_pass,
    refuse_over_the_limit,
    run_rates,
)
from evenwhen.jobs.second_pass import the_second_pass
from evenwhen.jobs.services import Grants, Services
from evenwhen.package.call_record import measured_in
from evenwhen.package.loaded import Package
from evenwhen.package.loader import DEFAULT_LOADING, PackageLoading
from evenwhen.package.outcomes import CODE
from evenwhen.runs import artifacts as run_artifacts
from evenwhen.runs import lineage_schema, verification


@dataclass(frozen=True)
class JudgeSettings(Judges):
    """What a run is judged under: the package, by its directory; the rules it judges, None for
    every one, or the sample it asks, by its id; where a recorded run is carried to be judged,
    how many of its conversations, and the mutant its agent is declared to be; the answers file
    that answers in place of a model, whether it is only checked, and who answered it; and how
    many calls it makes at a time; and ``chosen``, the settings the caller chose, by name: a
    judging model left unnamed is taken from the run, with its effort where that isn't chosen
    (:func:`~evenwhen.jobs.judged_with.as_the_run_was_judged`)."""

    package: str = ""
    requirements: Sequence[str] | None = None
    selection: str | None = None
    episodes: int | None = None
    mutant_of: str | None = None
    breaks: Sequence[str] | None = None
    answers: str | None = None
    lint: bool = False
    answered_by: str | None = None
    max_parallelism: int = JUDGED_AT_ONCE
    chosen: frozenset[str] = frozenset()


@dataclass(frozen=True)
class JudgeRequest:
    """A run to judge: its settings; the run's directory; the directory it is carried into to be
    judged there, None to judge it where it is; where the package's records are kept, the table
    of readings its answers go to among them; the folder of recorded runs its estimate learns
    from, None for none; the grant it is judged under, None for none; the clients of every model
    it calls; where it says what it does; its deadline; whether it only says what it would
    cost; how the package is loaded (:class:`~evenwhen.package.loader.PackageLoading`); and
    what the caller holds it to, the price limit applying to what this judging is charged as its
    report states it; and what the caller supplies of Evenwhen's side
    (:class:`~evenwhen.jobs.services.Services`)."""

    settings: JudgeSettings
    run_dir: Path
    into: Path | None
    records: PackageRecords
    recorded_runs: Path | None
    grant: str | None
    clients: ModelClients
    observer: Observer
    deadline: Deadline
    estimate_only: bool = False
    loading: PackageLoading = DEFAULT_LOADING
    controls: RunControls = RunControls()
    services: Services = field(kw_only=True)

    @property
    def grants(self) -> Grants:
        """The grants it is held to (:meth:`~evenwhen.jobs.services.Services.grants_for`)."""
        return self.services.grants_for(self.grant)


@dataclass(frozen=True)
class JudgeResult:
    """What a judging came to: the run it judged; its estimate, and where its grant stands for
    it, where only that was asked; whether prompts of an answers file are pending; whether it
    stopped short or its answers file would be refused; and what this job is charged, in
    dollars, as its report and its second pass's state it under ``charged``
    (:func:`~evenwhen.core.pricing.charged_by_the_pass`), nothing where it wrote no report; and
    the report files it wrote, by their paths, its second pass's among them, none where it wrote
    none; and, where it stopped short of its report, what stopped it and that judging the run
    again finishes it, None where it didn't stop short. A reader of the run is shown its report
    as :func:`~evenwhen.runs.discovery.report_to_show` says."""

    run_dir: Path
    estimate: Mapping[str, Any] | None = None
    standing: tuple[Mapping[str, Any], str] | None = None
    pending: bool = False
    failed: bool = False
    charged_usd: float = 0.0
    reports: tuple[Path, ...] = ()
    unfinished: Unfinished | None = None


class NothingToJudge(Refusal):
    """A run with no conversations to judge."""

    def __init__(self, run: Path) -> None:
        super().__init__(f"{run} has no conversations to judge: no run there has been played",
                         ". Point --run at a run directory that's been played",
                         cli_statement=f"{run} has no conversations to judge")


def judge(request: JudgeRequest) -> JudgeResult:
    """Judge a run whose episodes are already on disk, paying for the judging only: the path a
    run takes when its judging died after its episodes were played, or was never asked to judge,
    and the path a changed requirement takes over episodes already paid for. From an answers
    file, the judge's replies are an answerer's, and nothing is paid. A reservation its grant
    opened is settled however it ends."""
    _refuse_what_does_not_go_together(request)
    with request.grants.settling(request.observer):
        return _judged(request)


def _refuse_what_does_not_go_together(request: JudgeRequest) -> None:
    settings = request.settings
    if settings.answers is not None:
        refuse_a_judge_model(settings, "--answers", "judging from an answers file")
        for flag, what, value in (("--estimate", "an estimate", request.estimate_only),
                                  ("--budget", "a budget", request.grant)):
            if value:
                raise Refusal(f"{what} prices a judge's calls, but judging from an answers file "
                              "calls no model", ": drop it",
                              cli_statement=f"{flag} prices a judge's calls, but --answers calls "
                              "no model")
        if (settings.answered_by or ANSWERED_BY).strip() in ("", CODE):
            raise Refusal(f"who answered can't be named {CODE!r} or left empty", ": pass a name",
                          cli_statement="--answered-by names who answered, which can't be "
                          f"{CODE!r} or empty")
    elif settings.answered_by is not None:
        raise Refusal("who answered is named, but no answers file is given", ": pass --answers",
                      cli_statement="--answered-by names who wrote an answers file")
    elif settings.lint:
        raise Refusal("checking an answers file needs an answers file", ": pass --answers",
                      cli_statement="--lint reads an answers file")
    if settings.selection is not None and settings.requirements is not None:
        raise RefusedValue("a sample names its pairs and a list of rules names whole rules, and "
                           "only one of them can be given", ": pass one of them",
                           cli_statement="--sample names its pairs and --requirements names "
                           "whole rules")
    if request.controls.price_limit_usd is not None and settings.answers is not None:
        raise Refusal("a price limit stops a judging before a prompt that would take its charge "
                      "over the limit, and an answers file sends no prompt: drop the limit")


def _judged(request: JudgeRequest) -> JudgeResult:
    settings, observer, run_path = request.settings, request.observer, request.run_dir
    if not run_path.is_dir():
        raise NothingToJudge(run_path)
    if request.into is None:
        if settings.episodes is not None:
            raise Refusal("the conversations named are copied from a recorded run into a new "
                          "run, and no new run is named", ": pass --into",
                          cli_statement="--conversations copies part of a recorded run")
        if settings.mutant_of or settings.breaks:
            raise Refusal("a fault is declared on a recorded run as it's copied into a new run, "
                          "and no new run is named", ": pass --into",
                          cli_statement="--mutant-of and --breaks declare a fault on a recorded "
                          "run as it's copied")
        say_where_the_run_is_kept(run_path, observer)
        with holding_the_run(run_path):
            return _checkpointed(request, _judge(request, run_path))
    source, run_path = run_path, request.into
    package = load_package(settings.package, observer, request.loading, quietly=True)
    _refuse_what_the_recording_lacks(settings, source, package)
    mutant = the_mutant(package, settings.mutant_of, settings.breaks,
                        recording.recorded_agent(source).get("agent_version"))
    say_where_the_run_is_kept(run_path, observer)
    run_path.mkdir(parents=True, exist_ok=True)
    with holding_the_run(run_path):
        if recording.carry(source, run_path, episodes=settings.episodes, mutant=mutant,
                           turn_silence=package.turn_silence):
            observer.status(f"copied {source} into {run_path}", quotes=False)
        return _checkpointed(request, _judge(request, run_path, package))


def _checkpointed(request: JudgeRequest, result: JudgeResult) -> JudgeResult:
    """``result``, the run's checkpoint called first where the request names one and the job
    wrote to the run."""
    if request.controls.checkpoint is not None and not request.estimate_only:
        request.controls.checkpoint(result.run_dir)
    return result


def _refuse_what_the_recording_lacks(settings: JudgeSettings, source: Path,
                                     package: Package) -> None:
    """Refuse, before anything is written, a recorded run that lacks what a
    page of the requirements in scope shows (:func:`~evenwhen.evaluation.carried.missing`), or
    what reading a spoken conversation's timing again needs
    (:func:`~evenwhen.evaluation.carried.unreadable`)."""
    try:
        chosen = package.select_requirements(settings.requirements)
    except ValueError as exc:
        raise as_refusal(exc) from exc
    rows = recording.recorded_rows(source, settings.episodes)
    lacking = recording.missing(rows, [one.name for one in chosen if one.instructions])
    if lacking is not None:
        raise Refusal(f"{source}: {lacking.statement}", lacking.advice,
                      cli_statement=f"{source}: {lacking.cli_statement}")
    unread = recording.unreadable(rows, package.turn_silence)
    if unread:
        raise Refusal(f"{source}: {unread}")
    for row in rows:
        if row.get("speech"):
            try:
                measured_in(source, row["speech"])
            except KeyError as field:
                raise Refusal(f"{source}: conversation {row['episode']}'s speech record has no "
                              f"{field}, which a report's call metrics need, and it was recorded "
                              f"as {row.get('schema')}") from None


def selection_named(request: JudgeRequest) -> dict[str, Any] | None:
    """The selection the sample names, recorded beside the table; refused where none of that id
    is. None where it names none."""
    sample = request.settings.selection
    if sample is None:
        return None
    held = selections.read_selections(request.records.readings).get(sample)
    if held is None:
        raise RefusedValue(f"no sample {sample!r} is recorded beside {request.records.readings}",
                           ": `evenwhen label` chooses and records one, and prints its ID")
    return held


def _judge(request: JudgeRequest, run_path: Path, package: Package | None = None) -> JudgeResult:
    """The judging, its run's lock held; ``package`` is the package where the job has loaded it
    already, and its load has said nothing yet."""
    observer = request.observer
    say_where_publishing_was_finished(run_path, observer, held=True)
    if not (run_path / run_artifacts.EPISODES).is_file():
        raise NothingToJudge(run_path)
    if request.settings.answers is None and request.settings.selection is None:
        request = dataclasses.replace(request, settings=as_the_run_was_judged(
            request.settings, run_path, request.settings.chosen, observer))
    settings, judge_model, brief_check_model, second_pass_model = _judging_models(request.settings,
                                                                                run_path)
    request = dataclasses.replace(request, settings=settings)
    _refuse_a_changed_run(run_path)
    if package is None:
        package = load_package(settings.package, observer, request.loading)
    else:
        say_what_the_load_said(package, observer)
    say_where_the_snapshots_do_not_fit(run_path, package, observer)
    say_where_a_cited_passage_is_not_in_the_instructions(run_path, package, observer)
    selection = selection_named(request)
    drawn = selections.drawn_in_run(selection, package, run_path) if selection is not None else None
    if drawn is not None:
        _refuse_a_sample_with(brief_check_model, second_pass_model)
    try:
        chosen = package.select_requirements(settings.requirements)
    except ValueError as exc:
        raise as_refusal(exc) from exc
    if _judged_in_full(request, package, run_path, judge_model, brief_check_model):
        chosen = package.select_requirements(None)
        if settings.lint:
            # The pass judges every rule, so its answers are read against every rule's prompts.
            request = dataclasses.replace(
                request, settings=dataclasses.replace(settings, requirements=None))
    if drawn is not None:
        chosen = tuple(one for one in chosen if any(one.name == name for _, name in drawn))
    if judge_model is None:
        _refuse_a_recording_to_answers(chosen)
        if request.services.answers is None:
            raise Refusal("this install judges from no answers file", ": drop --answers")
        return request.services.answers(request, package, run_path)
    return _judged_by_models(request, package, run_path, chosen, drawn, selection,
                             JudgingModels(judge_model, brief_check_model), second_pass_model)


def _judged_by_models(request: JudgeRequest, package: Package, run_path: Path,
                      chosen: Sequence[Requirement], drawn: Any, selection: Any,
                      models: JudgingModels, second_pass_model: str | None) -> JudgeResult:
    """The judging by models, estimated first, and its second pass."""
    settings, observer = request.settings, request.observer
    hearing_model = the_hearing_model(settings, chosen)
    say_the_audio_judge_is_experimental(hearing_model, chosen, observer)
    # The estimate and the pass share each conversation as recorded, with the pages and the
    # speech models' results kept on it, so the pass doesn't work them out again.
    judged_rows = judged_rows_of(package, run_path)
    rates = request.controls.rates or run_rates(run_path)
    # A price limit holds what this pass is charged: what the run's files hold that no report
    # has charged, nothing for a sample, and each page it sends.
    asked = judging_to_estimate(
        package.as_json(), run_path, conversations_put(package, judged_rows, chosen, drawn),
        priced_judges(settings, dataclasses.replace(models, second_pass=second_pass_model)),
        rates, at_once=settings.max_parallelism, held=drawn is None)
    estimating = request.services.estimates(request.recorded_runs, run_path)
    try:
        estimate = estimating.judging(asked)
        estimate["estimate"]["price"] = estimating.price(asked)
    except ServiceFailed as failed:
        return _said_it_stopped(failed, run_path, observer)
    if request.estimate_only:
        return JudgeResult(run_dir=run_path, estimate=estimate,
                           standing=request.grants.standing_of(request.grant, run_path,
                                                               estimate, what="this judging",
                                                               afresh=False))
    refuse_over_the_limit(estimate, request.controls.price_limit_usd, "this judging")
    setup = PassSetup(settings, request.clients, observer, request.records,
                      request.recorded_runs, request.grant,
                      settings.max_parallelism, request.deadline, settings.requirements,
                      settings.selection, rates, request.controls.price_limit_usd,
                      services=request.services)
    try:
        result = judging_pass(setup, package, run_path,
                              dataclasses.replace(models, hearing=hearing_model),
                              estimate, selection, what="this judging", judged_rows=judged_rows)
    except DeadlinePassed:
        say_the_deadline_stopped_the_judging("judge", request.deadline.seconds, run_path,
                                             settings.package, observer)
        return _stopped(run_path, "deadline")
    except SpendReached as reached:
        _say_the_budget_stopped_the_judging(reached.args[0], run_path, observer)
        return _stopped(run_path, "budget")
    except Cancelled as cancelled:
        return _said_it_stopped(cancelled, run_path, observer)
    except PriceLimitReached as reached:
        over = "the next prompt would have taken what this run is charged over its"
        rest = (f"limit{what_it_needs(reached)}, so no more prompts were sent and no report was "
                f"written. The answers so far are kept beside {run_path} in "
                f"{run_artifacts.ANSWERS}. Judging again with a higher limit pays only for "
                "prompts not answered yet.")
        observer.status(f"{over} {dollars(reached.limit_usd)} {rest}", quotes=False,
                        cli_statement=f"judge: {over} ${reached.limit_usd:.2f} {rest}")
        return _stopped(run_path, PRICE_LIMIT)
    second_pass = (the_second_pass(setup, package, run_path, result["artifacts"]["report"],
                                   request.deadline.seconds)
                   if second_pass_model is not None and not result.get("pending") else None)
    say_judged(run_path, result, observer, second_pass)
    _say_what_was_left_out(settings, run_path, result, observer)
    return JudgeResult(run_dir=run_path,
                       charged_usd=charged_by(result) + charged_by_the_second_pass(second_pass),
                       reports=reports_written(run_path, result, second_pass))


def _said_it_stopped(cancelled: Cancelled, run_path: Path, observer: Observer) -> JudgeResult:
    """Say that the judging stopped where its caller cancelled it or Evenwhen's service failed,
    and how to finish it; the judging, stopped short of its report."""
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


def _judging_models(settings: JudgeSettings, run_path: Path
                    ) -> tuple[JudgeSettings, str | None, str | None, str | None]:
    """The settings as they come to be, and the judge's, the brief check's and the second pass's
    models, None for each where the pass judges from an answers file; a sample re-reads nothing
    unless a second pass is named. Refused where a brief check is named with an answers file."""
    judge_model = brief_check_model = second_pass_model = None
    if settings.selection is not None and settings.second_pass_model is None:
        # A sample asks a model the pairs it draws, which aren't the judge's flags to re-read.
        settings = dataclasses.replace(settings, second_pass_model=NO_SECOND_PASS)
    if settings.answers is None:
        judge_model = refused_judge_model(settings)
        # A sample asks a model the pairs it draws, so it reads no brief unless one is named.
        brief_check_model = the_brief_check_model(settings, settings.selection is None and any(
            row.get("speech") for row in read_jsonl(run_path / run_artifacts.EPISODES)))
        settings, second_pass_model = the_second_pass_model(settings, judge_model)
    elif settings.brief_check_model not in (None, NO_BRIEF_CHECK):
        raise Refusal("a brief check is named, and judging from an answers file calls no model",
                      ": drop one of them",
                      cli_statement="--brief-check-model names a brief check, and --answers "
                      "judges from a file, calling no model")
    return settings, judge_model, brief_check_model, second_pass_model


def _refuse_a_changed_run(run_path: Path) -> None:
    """Refuse a run whose files no longer match what its lineage records."""
    recorded = lineage_schema.load_lineage(run_path)
    if recorded is not None:
        try:
            verification.refuse_changed(recorded, run=run_path)
        except ValueError as exc:
            raise as_refusal(exc) from exc


def _refuse_a_sample_with(brief_check_model: str | None, second_pass_model: str | None) -> None:
    """Refuse a sample with a brief check or a second pass, which read more than its pairs."""
    if brief_check_model is not None:
        brief = "a brief check reads every conversation's brief"
        none = command_line.spelled(["--brief-check-model", NO_BRIEF_CHECK])
        named = command_line.spelled(["--brief-check-model", brief_check_model])
        raise RefusedValue(f"a sample only asks about its own pairs, and {brief}, so a sample is "
                           "judged with no brief check",
                           f": pass {shlex.join(none)}" if none
                           else f": drop {shlex.join(named)}" if named else "",
                           cli_statement=f"--sample only asks about its own pairs, and {brief}")
    if second_pass_model is not None:
        raise RefusedValue("a sample only asks about its own pairs, and a second pass re-reads "
                           "the flags of the run's judge, so only one of them can be asked for",
                           ": pass one of them",
                           cli_statement="--sample only asks about its own pairs, and "
                           "--second-pass-model re-reads the flags of the run's judge")


def _refuse_a_recording_to_answers(chosen: Sequence[Requirement]) -> None:
    """Refuse an answers file for a rule given RECORDING, which only the audio judge hears."""
    heard = [one.name for one in chosen if one.recording]
    if heard:
        given = (f"{', '.join(heard)} {'is' if len(heard) == 1 else 'are'} given RECORDING, "
                 "which goes to the audio judge, and an answers file has no audio")
        raise Refusal(f"{given}: judge with an audio judge, or judge only the other rules",
                      ": judge with --audio-judge-model, or name the other requirements with "
                      "--requirements", cli_statement=given)


def _say_the_budget_stopped_the_judging(left_usd: float, run_path: Path,
                                        observer: Observer) -> None:
    """Why a judging stopped at its budget, what it kept and how to finish it."""
    stopped = (f"the next prompt would take this judging past the ${left_usd:.4f} its budget has "
               "left, allowing for calls in progress, so no more prompts were sent and no report "
               f"was written. The answers so far are kept beside {run_path} in "
               f"{run_artifacts.ANSWERS}. Judging again with a larger budget pays only for "
               "prompts not answered yet.")
    observer.status(stopped, quotes=False, cli_statement=f"judge: {stopped}")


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
    taken = [what for what, option in (("model", ["--judge-model", "<model>"]),
                                       ("budget", ["--budget", "<path>"]))
             if command_line.spelled(option)]
    flags = f" with the same {' and '.join(taken)} flags" if taken else ""
    holds = (f"note: this report holds only the {counted(held, 'rule')} judged again, of the "
             f"package's {held + left}, so its figures say nothing about the other {left}")
    reuses = ("it reuses the answers kept beside the run, so it costs nothing where nothing "
              "changed")
    observer.status(
        f"{holds}. Judging all {held + left} under this package version, with the same models, "
        f"{reuses.removeprefix('it ')}", quotes=False,
        advice=f". The same command without --requirements, {command}{flags}, judges all "
        f"{held + left} under this package version: {reuses}",
        cli_statement=holds)


def _judged_in_full(request: JudgeRequest, package: Package, run_path: Path,
                    judge_model: str | None, brief_check_model: str | None) -> bool:
    """Whether a pass limited to some rules judges every rule in full, since the report it
    would replace their rows in wasn't judged under this version of Evenwhen with these models
    (:func:`~evenwhen.evaluation.judged_before.judged_in_full`), saying so. The pass is priced
    and judged in full, and the earlier report is kept."""
    settings = request.settings
    if settings.requirements is None:
        return False
    judge = ((judge_model, settings.judge_reasoning_effort) if judge_model is not None
             else (answered_by(settings), NO_REASONING))
    found = judged_in_full(
        package, run_path, judge=judge,
        brief_check=((brief_check_model, settings.brief_check_reasoning_effort)
                     if brief_check_model is not None else None),
        audio_judge=((settings.audio_judge_model, settings.audio_judge_reasoning_effort)
                     if settings.audio_judge_model is not None else None))
    if found is None:
        return False
    name, why = found
    replaces = ("replaces rows only in a report judged under this version of Evenwhen, and "
                f"{run_path / name} wasn't, because {why}. Every rule is judged in full, and the "
                "earlier report is kept")
    request.observer.status(f"note: judging some of the rules {replaces}", quotes=False,
                            cli_statement=f"note: --requirements {replaces}")
    return True


def answered_by(settings: JudgeSettings) -> str:
    """Who answers the pages of a pass from the answers file."""
    return settings.answered_by or ANSWERED_BY
