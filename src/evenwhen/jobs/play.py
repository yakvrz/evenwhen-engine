"""Playing a package's scenarios between the agent and the simulated user, and judging them.

A run is estimated before its first model call, played under its budget where it has one, its
lineage written, and its budget settled against its call logs. A run that judges nothing is
estimated for the playing alone. One its caller cancels stops there.
"""
from __future__ import annotations

import contextlib
import dataclasses
import functools
import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from evenwhen.authoring.reply import variables_from
from evenwhen.core.command_line import command
from evenwhen.core.data import backup_path, occupied, out_dir_refusal, prepare_out_dir
from evenwhen.core.refusal import Refusal, as_refusal
from evenwhen.core.unfinished import BY_JUDGING, BY_RESUMING, Unfinished
from evenwhen.episodes.connection import closed_addresses
from evenwhen.episodes.earlier_passes import remaining
from evenwhen.episodes.planned import episodes as planned_episodes
from evenwhen.episodes.settings import Players, PlayingLimits, Spans
from evenwhen.episodes.stops import CANCELLED, JUDGING
from evenwhen.evaluation import readings
from evenwhen.evaluation.estimate_interface import (
    PricedJudges,
    PricedModel,
    RunToEstimate,
)
from evenwhen.evaluation.estimate_request import (
    conversations_put,
    judged_rows_of,
    judging_to_estimate,
    synthetic_conversations,
)
from evenwhen.evaluation.executor import Plan, run_scenarios
from evenwhen.evaluation.judge_interface import Judging
from evenwhen.evaluation.judging import JudgingSettings
from evenwhen.jobs.judge_again import judge
from evenwhen.jobs.judge_request import JudgeRequest, JudgeSettings
from evenwhen.jobs.judging_pass import (
    PassSetup,
    judging_recorded,
    say_the_deadline_stopped_the_judging,
    say_what_the_report_states,
    say_what_was_recorded,
    say_where_a_cited_passage_is_not_in_the_instructions,
    say_where_no_reasoning_was_reported,
    say_where_the_snapshots_do_not_fit,
    what_the_report_states,
)
from evenwhen.jobs.loading import load_package, the_mutant
from evenwhen.jobs.models import (
    AUDIO_JUDGE,
    BRIEF_CHECK,
    COUNTERPART,
    JUDGE,
    Judges,
    JudgingModels,
    judged_by,
    priced,
    priced_judges,
    priced_second_pass,
    refuse_a_judge_model,
    refuse_reasoning_effort,
    refused_judge_model,
    route_dialect_of,
    say_the_audio_judge_is_experimental,
    the_brief_check_model,
    the_hearing_model,
    the_second_pass_model,
)
from evenwhen.jobs.play_settings import NoAgentVersion, PlayRequest, PlayResult, PlaySettings
from evenwhen.jobs.play_stops import (
    recorded_episodes,
    say_it_was_cancelled,
    say_no_episode_was_played,
    say_no_span_reached_it,
    say_the_connection_check_failed,
    say_the_deadline_stopped_it,
    say_where_the_agent_failed,
)
from evenwhen.jobs.players import (
    agent_source,
    counterpart_model,
    is_spoken,
    refuse_an_unchosen_route,
    spoken_counterpart_defaults,
)
from evenwhen.jobs.resume import (
    refuse_another_package,
    refuse_other_addresses,
    resumed,
    with_the_played,
)
from evenwhen.jobs.run_files import holding_the_run, reports_written, say_where_the_run_is_kept
from evenwhen.jobs.second_pass import the_second_pass
from evenwhen.jobs.services import JudgeAsked
from evenwhen.package.loaded import Package
from evenwhen.runs import artifacts as run_artifacts
from evenwhen.runs import lineage, lineage_schema


def play(request: PlayRequest) -> PlayResult:
    """Play a run, or resume one, and judge it, holding the run's lock to the end, so that one
    pass at a time works on it: a run written afresh from when its directory is ready, under a
    grant once the grant admits it and before anything is reserved, and one resumed from the
    start. A run written afresh over another holds that run's lock too, from before it is moved
    aside. A reservation its grant opened is settled however the run ends. The variables the
    package names, its agent's address and its credentials, are looked up in the request's."""
    say_where_the_run_is_kept(request.run_dir, request.observer)
    with (variables_from(request.variables), request.grants.settling(request.observer),
          contextlib.ExitStack() as held):
        if request.settings.resume:
            if not request.run_dir.is_dir():
                raise Refusal(f"{request.run_dir} has no run to resume")
            held.enter_context(holding_the_run(request.run_dir))
        played = _played(request, held)
    if isinstance(played, PlaySettings):
        return _judged_once_played(request, played)
    return played


def _judged_once_played(request: PlayRequest, settings: PlaySettings) -> PlayResult:
    """A run resumed with every conversation played and none judged, judged under the judging
    models it recorded, ``settings`` as the resume read them back from it."""
    judges = {one.name: getattr(settings, one.name) for one in dataclasses.fields(Judges)}
    judged = judge(JudgeRequest(
        settings=JudgeSettings(package=str(settings.package),
                               max_parallelism=settings.judging_max_parallelism, **judges),
        run_dir=request.run_dir, into=None, records=request.records(str(settings.package)),
        recorded_runs=request.recorded_runs, grant=request.grant, clients=request.clients,
        observer=request.observer, deadline=request.deadline,
        estimate_only=request.estimate_only, loading=request.loading,
        services=request.services))
    return PlayResult(run_dir=request.run_dir, estimate=judged.estimate,
                      standing=judged.standing, failed=judged.failed, reports=judged.reports,
                      unfinished=judged.unfinished)


@dataclass(frozen=True)
class _Run:
    """What a run is played and judged under, once its settings, the package and, for a run
    resumed, the run's lineage are checked against each other: its settings as they come to
    be, the package, the lineage of the run resumed (``played``), the mutant the agent is
    declared, whether the run is spoken, the simulated user's model, each judging model, None
    where the run names none, and the limits it plays within."""

    settings: PlaySettings
    package: Package
    played: dict[str, Any] | None
    mutant: dict[str, Any] | None
    spoken: bool
    model: str
    judge_model: str | None
    brief_check_model: str | None
    hearing_model: str | None
    second_pass_model: str | None
    limits: PlayingLimits


def _the_run(request: PlayRequest) -> _Run:
    """What the run is played and judged under, each part refused where its settings, the
    package or the run resumed rule it out."""
    settings, observer = request.settings, request.observer
    played = None
    if settings.resume:
        played, settings = resumed(settings, request.run_dir, observer)
    if settings.package is None:
        raise Refusal("no package was given to play, and no run is resumed under the package "
                      "it played", "pass --package, or --resume to resume the run in --out-dir "
                      "under the package it played", cli_statement="")
    judge_model = brief_check_model = hearing_model = second_pass_model = None
    if settings.no_judge:
        refuse_a_judge_model(settings, "--no-judge", "a run played without a judge")
    else:
        judge_model = refused_judge_model(settings)
        settings, second_pass_model = the_second_pass_model(settings, judge_model)
    package = load_package(settings.package, observer, request.loading, origin=settings.origin,
                           plays=True)
    if played is not None:
        refuse_another_package(package, played)
        refuse_other_addresses(package, request.run_dir)
    mutant = the_mutant(package, settings.mutant_of, settings.breaks, settings.agent_version)
    spoken = is_spoken(settings, package)
    if spoken and played is None:
        settings = spoken_counterpart_defaults(settings)
    if not spoken:
        refuse_an_unchosen_route(settings)
    elif not (math.isfinite(settings.max_call_seconds) and settings.max_call_seconds > 0):
        raise Refusal("the limit on a call's length must be finite and positive",
                      cli_statement="--max-call-seconds must be finite and positive")
    if spoken and "max_turns" in settings.chosen:
        observer.status("note: a turn limit applies to a text conversation, and this run's calls "
                        f"are limited by their length, {settings.max_call_seconds:g} seconds",
                        quotes=False,
                        cli_statement="note: --max-turns limits a text conversation, and this "
                        f"run's calls are limited by --max-call-seconds, "
                        f"{settings.max_call_seconds:g}")
    model = counterpart_model(settings)
    if not spoken:
        refuse_reasoning_effort(settings, model, COUNTERPART)
    if judge_model is not None:
        brief_check_model = the_brief_check_model(settings, spoken)
        hearing_model = the_hearing_model(settings, package.requirements)
        say_the_audio_judge_is_experimental(hearing_model, package.requirements, observer)
        readings.read_table(request.records(settings.package).readings)
    return _Run(settings=settings, package=package, played=played, mutant=mutant, spoken=spoken,
                model=model, judge_model=judge_model,
                brief_check_model=brief_check_model, hearing_model=hearing_model,
                second_pass_model=second_pass_model,
                limits=PlayingLimits(max_turns=settings.max_turns,
                                     max_call_seconds=settings.max_call_seconds,
                                     max_parallelism=settings.max_parallelism,
                                     deadline=request.deadline,
                                     counterpart_attempts=settings.counterpart_attempts))


def _played(request: PlayRequest, held: contextlib.ExitStack) -> PlayResult | PlaySettings:
    """The run played and judged, its lock held; or, for a run resumed with nothing left to play
    and not judged that the request asks to finish, the settings to judge it under, once the
    lock is let go."""
    run = _the_run(request)
    settings, package, judge_model = run.settings, run.package, run.judge_model
    try:
        chosen = package.select_scenarios(settings.scenarios)
        playing = (remaining(request.run_dir) if settings.resume
                   else planned_episodes([scenario.name for scenario in chosen],
                                         settings.per_scenario))
    except ValueError as exc:
        raise as_refusal(exc) from exc
    if settings.resume and not playing:
        if (settings.finish and judge_model is not None
                and not (request.run_dir / run_artifacts.REPORT).is_file()
                and ((lineage_schema.load_lineage(request.run_dir) or {}).get("receipt")
                     or {}).get("played")):
            return settings
        return _nothing_is_left_to_play(request, settings)
    if not playing:
        raise Refusal(f"{settings.package} has no scenario to play")
    asked = {"per_scenario": settings.per_scenario,
             "requested": len(package.scenarios) * settings.per_scenario}
    estimate = _estimate(request, run, playing)
    what = "resuming this run" if settings.resume else "this run"
    if request.estimate_only:
        return PlayResult(run_dir=request.run_dir, estimate=estimate,
                          standing=request.grants.standing_of(request.grant, request.run_dir,
                                                              estimate, what=what,
                                                              afresh=not settings.resume))
    replaces, standing = _hold_the_run_it_replaces(request, settings, held)
    players = _players(request, run)
    judge = _judge(request, run)
    # A registration may say how long its agent's spans are waited for, and
    # the caller, where it chose a wait, says otherwise.
    if (package.registration is not None and package.registration.spans_wait is not None
            and "spans_wait_seconds" not in settings.chosen):
        settings = dataclasses.replace(settings,
                                       spans_wait_seconds=float(package.registration.spans_wait))
        run = dataclasses.replace(run, settings=settings)
    # The receiver binds its port before anything is reserved: a port named
    # in use refuses the run while nothing is committed against the grant.
    receiver = request.spans(settings.spans_wait_seconds)
    spans_endpoint = receiver.endpoint
    try:
        afresh = functools.partial(_ready_afresh, request, held, replaces)
        if not request.grant and not settings.resume:
            afresh()
        reservation = request.grants.gate(grant_path=request.grant, out_dir=request.run_dir,
                                          estimate_report=estimate, what=what,
                                          observer=request.observer,
                                          afresh=None if settings.resume else afresh,
                                          standing=standing)
        if not settings.resume:
            _record_the_run(request, run, players, asked, chosen, estimate)
        with (judging_recorded(request.run_dir, judge_model, settings.judge_reasoning_effort)
              if judge_model is not None else contextlib.nullcontext()):
            result = run_scenarios(
                package=package, out_dir=request.run_dir, players=players,
                plan=Plan(playing, asked, settings.scenarios, settings.resume),
                limits=run.limits,
                judging=(JudgingSettings(
                    judge, records=request.records(settings.package),
                    deadline=request.deadline)
                    if judge is not None else None),
                spans=Spans(receiver, stop_without=not settings.allow_no_spans),
                observer=request.observer, model_cost=request.services.model_cost)
    finally:
        if receiver is not None:
            receiver.stop()
    return _finish(request, run, result, estimate, reservation, spans_endpoint)


def _nothing_is_left_to_play(request: PlayRequest, settings: PlaySettings) -> PlayResult:
    """A run resumed with nothing left to play: brought onto its grant's ledger, under its lock,
    with nothing reserved, and said so; one that played nothing at all fails, unless only its
    price was asked."""
    observer, out_dir = request.observer, str(request.run_dir)
    judged = (request.run_dir / run_artifacts.REPORT).is_file()
    # Nothing to play: the run is still brought onto its grant's ledger,
    # under its lock, with nothing reserved; an estimate writes nothing.
    if not request.estimate_only:
        request.grants.bring_onto_the_bill(request.grant, request.run_dir)
    receipt = (lineage_schema.load_lineage(request.run_dir) or {}).get("receipt") or {}
    if not receipt.get("played"):
        nothing = f"there's nothing left to play in {out_dir}, and nothing was spent."
        observer.status(nothing, quotes=False, cli_statement=f"run: {nothing}")
        say_no_episode_was_played(out_dir, receipt, observer)
        # An estimate of nothing to play is nothing.
        return PlayResult(run_dir=request.run_dir, failed=not request.estimate_only)
    finished = f"every planned conversation in {out_dir} has finished"
    if judged:
        judged_too = (f"{finished}, so there's nothing left to play and the run is judged. "
                      "Nothing was spent.")
        observer.status(judged_too, quotes=False, cli_statement=f"run: {judged_too}")
    else:
        observer.status(
            f"{finished}, so there's nothing left to play, and nothing was spent. The run isn't "
            "judged", quotes=False,
            advice=f": `evenwhen judge --package {settings.package} --run {out_dir}` judges it. "
            "Nothing was spent.",
            cli_statement=f"run: {finished}, so there's nothing left to play. The run isn't "
            "judged")
    return PlayResult(run_dir=request.run_dir)


def _estimate(request: PlayRequest, run: _Run,
              playing: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """What playing ``playing`` and judging the run will cost; for a run resumed and judged, with
    the judging of the episodes it already holds."""
    settings, package = run.settings, run.package
    estimating = request.services.estimates(request.recorded_runs, request.run_dir)
    spoken = run.spoken and package.speaks is not None
    as_json = package.as_json()
    estimate = estimating.run(RunToEstimate(
        as_json, tuple(one["scenario"] for one in playing),
        PricedModel(run.model, route_dialect_of(settings, COUNTERPART),
                    settings.counterpart_reasoning_effort, settings.counterpart_max_tokens),
        PricedJudges(
            PricedModel(run.judge_model, route_dialect_of(settings, JUDGE),
                        settings.judge_reasoning_effort, settings.judge_max_tokens),
            brief_check=priced(settings, BRIEF_CHECK, run.brief_check_model),
            hearing=priced(settings, AUDIO_JUDGE, run.hearing_model),
            second_pass=priced_second_pass(settings, run.second_pass_model)),
        run.limits.max_turns, run.limits.max_call_seconds,
        synthetic_conversations(package, spoken=spoken, max_turns=run.limits.max_turns),
        transcriber=settings.transcriber_model if run.spoken else None))
    if not settings.resume:
        return estimate
    # What resuming adds: the conversations left, and judging those the run holds.
    rows = (judged_rows_of(package, request.run_dir)
            if (request.run_dir / run_artifacts.EPISODES).is_file() else [])
    held = judging_to_estimate(
        as_json, request.run_dir,
        conversations_put(package, rows,
                          package.requirements if run.judge_model is not None else ()),
        priced_judges(settings, JudgingModels(run.judge_model or "", run.brief_check_model,
                                              second_pass=run.second_pass_model)),
        at_once=settings.judging_max_parallelism,
        tried="judging" in estimate["estimate"] and bool(
            estimate["estimate"]["judging"]["calls"]))
    if run.judge_model is not None:
        # The run is judged whole in one pass once the rest are played: its
        # trial is priced once, with the episodes left.
        estimate = with_the_played(estimate, estimating.judging(held))
    return estimate


def _refuse_to_replace(request: PlayRequest) -> None:
    """Refuse a run written afresh into its directory where something stands there that it may
    not move aside."""
    refusal = out_dir_refusal(str(request.run_dir), force=request.settings.force)
    if refusal is not None:
        raise refusal


def _hold_the_run_it_replaces(request: PlayRequest, settings: PlaySettings,
                              held: contextlib.ExitStack) -> tuple[bool, str | None]:
    """Whether a run written afresh replaces another, and that run's id where it stands in the
    directory. A run written afresh over another is refused before anything is committed where
    it cannot be, and holds the other run's lock from here, so a pass working on it refuses this
    one."""
    replaces = not settings.resume and occupied(str(request.run_dir))
    standing = None
    if replaces:
        _refuse_to_replace(request)
        if request.run_dir.is_dir():
            held.enter_context(holding_the_run(request.run_dir))
            standing = (lineage_schema.load_lineage(request.run_dir) or {}).get("run_id")
    return replaces, standing


def _players(request: PlayRequest, run: _Run) -> Players:
    """The agent, and the simulated user or the simulated caller; refused where a model's key is
    missing, or where the package's agent or a hook isn't listening."""
    settings, clients, services = run.settings, request.clients, request.services
    if not settings.agent_version:
        raise NoAgentVersion()
    agent = agent_source(settings, run.package)
    if run.spoken:
        counterpart = services.simulated_caller(clients, settings)
    else:
        counterpart = services.simulated_user(clients, settings, run.model)
    closed = closed_addresses(run.package, spoken=run.spoken)
    if closed:
        raise Refusal(f"{'; '.join(closed)}. Start it or correct its address, then run this "
                      "again. No conversation was played and nothing was spent")
    return Players(agent, counterpart, spoken=run.spoken)


def _judge(request: PlayRequest, run: _Run) -> Judging | None:
    """The judge of the run, None where the run names none, refused where a model's key is
    missing."""
    if run.judge_model is None:
        return None
    return request.services.judge(JudgeAsked(
        request.clients, run.settings,
        JudgingModels(run.judge_model, run.brief_check_model, run.hearing_model),
        request.run_dir, run.settings.judging_max_parallelism))


def _ready_afresh(request: PlayRequest, held: contextlib.ExitStack, replaces: bool) -> None:
    """Make the run's directory ready for a run written afresh and hold its lock. The run's lock
    is held from when its directory is ready; under a grant, once it admits the run and before
    anything is reserved, so a run it refuses leaves the directory as it found it. What another
    job wrote there since this one looked is moved aside only under its lock, and only where no
    pass is working on it."""
    out_path = request.run_dir
    if not replaces and occupied(out_path):
        if out_path.is_dir():
            held.enter_context(holding_the_run(out_path))
        _refuse_to_replace(request)
    prepare_out_dir(out_path, force=request.settings.force, observer=request.observer)
    if backup_path(out_path).is_dir():
        lineage.forget_carried_out(backup_path(out_path))
    held.enter_context(holding_the_run(out_path))


def _record_the_run(request: PlayRequest, run: _Run, players: Players, asked: Mapping[str, Any],
                    chosen: Sequence[Any], estimate: Mapping[str, Any]) -> None:
    """Record what a run written afresh is played under, before anything is spent: a run whose
    playing or judging fails is resumed, or judged, under the settings it was played with."""
    settings = run.settings
    lineage.record_run(
        out_dir=str(request.run_dir), package=run.package.identity(),
        config={"agent": {**players.agent.describe(),
                          **({"mutant": run.mutant} if run.mutant is not None else {})},
                **({"counterpart": players.counterpart.describe()["counterpart"],
                    "transcriber": players.counterpart.describe()["transcriber"],
                    "max_call_seconds": settings.max_call_seconds}
                   if run.spoken else {"counterpart": players.counterpart.describe()}),
                **(judged_by(settings, run.judge_model, run.brief_check_model, run.hearing_model)
                   if run.judge_model is not None else {}),
                "max_turns": settings.max_turns, "per_scenario": asked["per_scenario"],
                "scenarios": [scenario.name for scenario in chosen],
                "estimate": estimate["estimate"]})


def _finish(request: PlayRequest, run: _Run, result: Mapping[str, Any],
            estimate: Mapping[str, Any],
            reservation: Any, spans_endpoint: str) -> PlayResult:
    """Record what a played run cost and holds, settle its grant, run its second pass, say its
    summary, and fail where it stopped short or measured nothing."""
    settings, package, judge_model, observer = (run.settings, run.package, run.judge_model,
                                                request.observer)
    out_path, out_dir = request.run_dir, str(request.run_dir)
    lineage.record_cost(out_dir, result["cost"])
    say_what_was_recorded(result, observer)
    summary = result["run_summary"]
    cut, unreachable, no_spans = (summary.get("deadline"), summary.get("unreachable"),
                                  summary.get("no_spans"))
    stopped = bool(cut or unreachable or no_spans
                   or (summary.get(CANCELLED) or {}).get("not_played"))
    lineage.record_artifacts(out_path, run_artifacts.run_files(out_path),
                             rewritten=run_artifacts.judging_files(
                                 out_path, judge_model, settings.judge_reasoning_effort)
                             if judge_model is not None and not stopped else ())
    if (not stopped and not result.get("stopped_judging") and summary["played"]
            and result.get("judgings")):
        request.services.estimates(request.recorded_runs, out_path).passed(
            str(result["run"]["run_id"]), result["judgings"][-1]["judged_at"], estimate)
    request.grants.close(reservation, observer)
    say_where_no_reasoning_was_reported(result["cost"], observer)
    if summary["played"]:
        say_where_the_snapshots_do_not_fit(out_path, package, observer)
        say_where_a_cited_passage_is_not_in_the_instructions(out_path, package, observer)
    if judge_model is None and not stopped:
        judging = command(["evenwhen", "judge", "--package", str(settings.package), "--run",
                           out_dir])
        observer.status("note: nothing was judged", quotes=False,
                        advice=f". `{judging}` judges the conversations, with a judge model or "
                        "from an answers file (--answers)")
    second_pass = (the_second_pass(PassSetup(settings, request.clients, observer,
                                             request.records(str(settings.package)),
                                             request.recorded_runs, request.grant,
                                             settings.judging_max_parallelism, request.deadline,
                                             services=request.services),
                                   package, out_path, result["artifacts"]["report"],
                                   request.deadline.seconds)
                   if run.second_pass_model is not None and "not_decided" in result
                   and not result.get("pending") else None)
    stated, left = what_the_report_states(out_path, result)
    document = {"run_dir": out_dir, "run_summary": summary, "cost": result["cost"],
                "artifacts": result["artifacts"], **stated,
                **({"second_pass": second_pass} if second_pass is not None else {})}
    observer.output(json.dumps(document, sort_keys=True))
    return PlayResult(run_dir=out_path, summary=document,
                      failed=_said_where_it_stopped(request, run, result, spans_endpoint, left),
                      reports=reports_written(out_path, result, second_pass),
                      unfinished=_unfinished(result))


def _unfinished(result: Mapping[str, Any]) -> Unfinished | None:
    """How a run that stopped short of its report is finished from its files: by resuming it,
    where it stopped while it played, or by judging it, where it stopped while it was judged;
    None where it didn't stop short."""
    summary = result["run_summary"]
    if summary.get("unreachable"):
        return Unfinished("unreachable", BY_RESUMING)
    if summary.get("no_spans"):
        return Unfinished("no_spans", BY_RESUMING, allow_no_spans=True)
    if summary.get("deadline"):
        return Unfinished("deadline", BY_RESUMING)
    if summary.get(CANCELLED):
        during = summary[CANCELLED]["during"]
        return Unfinished(CANCELLED, BY_JUDGING if during == JUDGING else BY_RESUMING)
    if result.get("stopped_judging"):
        return Unfinished("deadline", BY_JUDGING)
    return None


def _said_where_it_stopped(request: PlayRequest, run: _Run, result: Mapping[str, Any],
                           spans_endpoint: str, left: Any) -> bool:
    """Say where the run stopped short or measured nothing, and what the report states; whether
    it failed."""
    observer, out_dir, summary = request.observer, str(request.run_dir), result["run_summary"]
    judges = run.judge_model is not None
    if summary.get("unreachable"):
        say_the_connection_check_failed(out_dir, summary, judges=judges, observer=observer)
        return True
    if summary.get("no_spans"):
        say_no_span_reached_it(out_dir, run.package.name, spans_endpoint, summary, observer)
        return True
    if summary.get("deadline"):
        say_the_deadline_stopped_it(out_dir, summary, judges=judges, observer=observer)
        return True
    if summary.get(CANCELLED):
        say_it_was_cancelled(out_dir, summary, observer)
        return True
    if result.get("stopped_judging"):
        say_the_deadline_stopped_the_judging("run", request.deadline.seconds, out_dir,
                                             str(run.settings.package), observer)
        return True
    recorded = recorded_episodes(out_dir)
    if recorded:
        measured_nothing = say_where_the_agent_failed(out_dir, recorded, observer)
    else:
        say_no_episode_was_played(out_dir, summary, observer)
        measured_nothing = True
    if left is not None:
        say_what_the_report_states(request.run_dir / result["artifacts"]["rendered"], result,
                                   left, observer)
        return False
    return measured_nothing
