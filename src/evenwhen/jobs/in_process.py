"""Evenwhen's side built in the engine's process, as the lab runs it: the simulated user played
by a model, the simulated caller of a spoken run on a live session, the judge whose models are
reached through the job's clients, the estimate measured by the runs recorded beside the package,
what a run's model calls cost, the grants a run is held to, judging from an answers file, the
pages a reader labels on, the library of standards and the record of a run's calls
(:class:`~evenwhen.jobs.services.Services`). Each keeps its record of a run in the run's own
folder."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from evenwhen.core.contracts import COUNTERPART_STAGE
from evenwhen.core.model_clients import SECOND_PASS_STAGE, ModelClients, TextModel
from evenwhen.core.provider_errors import NotSent
from evenwhen.episodes.call_in_process import InProcessCaller
from evenwhen.episodes.model_simulated_user import ModelSimulatedUser
from evenwhen.estimates.in_process import InProcessEstimates
from evenwhen.evaluation import judging_cost, run_cost
from evenwhen.evaluation.agent_turns import with_agent_turns
from evenwhen.evaluation.call_record_in_process import call_record
from evenwhen.evaluation.estimate_interface import Estimating
from evenwhen.evaluation.judge_in_process import InProcessJudge
from evenwhen.evaluation.library_in_process import InProcessLibrary
from evenwhen.evaluation.logged_provider import Guarded
from evenwhen.evaluation.run_records import RunRecords
from evenwhen.jobs import grant_gate, judge_from_answers, reading_pages
from evenwhen.jobs.calling_clients import CallingClients
from evenwhen.jobs.models import (
    AUDIO_JUDGE,
    BRIEF_CHECK,
    COUNTERPART,
    DEFAULT_COUNTERPART_TEMPERATURE,
    JUDGE,
    STAGE_OF,
    Judges,
    key_missing_refusal,
    refuse_without_its_key,
    route_dialect_of,
    text_model,
)
from evenwhen.jobs.players import live_caller, transcriber_of
from evenwhen.jobs.services import JudgeAsked, Services


def counterpart_source(clients: ModelClients, settings: Any, model: str) -> ModelSimulatedUser:
    """The model that plays the simulated user, reached as ``settings`` say, refused where its
    key is missing. Where they name no temperature, it is
    :data:`~evenwhen.jobs.models.DEFAULT_COUNTERPART_TEMPERATURE`, sent only where the model
    does not reason."""
    temperature = settings.counterpart_temperature
    provider = clients.text(COUNTERPART_STAGE, TextModel(
        model=model, base_url=settings.counterpart_api_base_url,
        route_dialect=route_dialect_of(settings, COUNTERPART),
        key_env=settings.counterpart_api_key_env,
        temperature=DEFAULT_COUNTERPART_TEMPERATURE if temperature is None else temperature,
        max_tokens=settings.counterpart_max_tokens,
        timeout_seconds=settings.counterpart_timeout_seconds,
        reasoning_effort=settings.counterpart_reasoning_effort))
    refuse_without_its_key(clients, provider, COUNTERPART)
    return ModelSimulatedUser(provider, attempts=settings.counterpart_attempts)


def simulated_caller(clients: ModelClients, settings: Any) -> InProcessCaller:
    """The simulated caller of a spoken run, on a live session of its own for each call, its
    recordings heard by the run's transcriber, refused where either's key is missing."""
    live = live_caller(clients, settings)
    refuse_without_its_key(clients, live, COUNTERPART)
    transcriber = transcriber_of(clients, settings)
    refuse_without_its_key(clients, transcriber, "transcriber")
    return InProcessCaller(live, transcriber)


def judging(clients: ModelClients, settings: Judges, model: str, role: str, *,
            key_at_once: bool = True, second_pass: bool = False) -> Guarded:
    """The judge (``role`` ``judge``), the brief check (``brief-check``) or the audio judge
    (``audio-judge``); the second pass's model where ``second_pass``, in the judge's seat. The
    judge that asks it logs its calls. Where its key cannot be had, it is refused before
    anything is spent, or, without ``key_at_once``, as its first call is about to be sent, which
    is then not sent: a pass the answers kept for its run answer whole sends no call, and needs
    no key."""
    stage = STAGE_OF[role]
    provider = clients.text(SECOND_PASS_STAGE if second_pass else stage,
                            text_model(settings, model, role))
    if key_at_once:
        refuse_without_its_key(clients, provider, role)

    def refuse_a_call_without_its_key() -> None:
        refusal = key_missing_refusal(clients, provider, role)
        if refusal is not None:
            raise NotSent(refusal.statement, cli_statement=refusal.cli_statement)

    return Guarded(provider, refuse_a_call_without_its_key)


def judge(asked: JudgeAsked) -> InProcessJudge:
    """The judge of one pass, each of its models reached through the job's clients, its record
    of the run kept in the run's folder."""
    clients, settings, models = asked.clients, asked.settings, asked.models

    def model_of(name: str, role: str) -> Guarded:
        return judging(clients, settings, name, role, key_at_once=asked.key_at_once,
                       second_pass=asked.second_pass and role == JUDGE)

    return InProcessJudge(
        model_of(models.judge, JUDGE),
        brief_check=(model_of(models.brief_check, BRIEF_CHECK)
                     if models.brief_check is not None else None),
        hearing=model_of(models.hearing, AUDIO_JUDGE) if models.hearing is not None else None,
        at_once=asked.at_once, records=RunRecords.beside(asked.run))


def estimates(runs_root: Path | None, run: Path) -> Estimating:
    """The estimate of the run at ``run``, measured by the package's runs recorded beneath
    ``runs_root``, None for none, and by the record of the run kept in its own folder."""
    return InProcessEstimates(runs_root, RunRecords.beside(run))


def model_cost(run: Path) -> dict[str, Any]:
    """What the model calls of the run at ``run`` cost Evenwhen, every call of its simulated
    user and of each judging, as a report states it under ``cost``."""
    return with_agent_turns(run_cost.cost(run), run)


def judging_took(reports: Sequence[tuple[Path, Mapping[str, Any]]]) -> dict[str, Any] | None:
    """What judging ``reports``, each ``(its run's directory, the report)``, took: dollars per
    hundred conversations, tokens per pair, the latency of a call and the share of the prompt
    read from the cache; None where they hold no model's cost."""
    return judging_cost.cost(reports)


def services() -> Services:
    """Every service a job asks of Evenwhen's side, built in the engine's process."""
    return Services(simulated_user=counterpart_source, judge=judge, estimates=estimates,
                    model_cost=model_cost, simulated_caller=simulated_caller,
                    judging_cost=judging_took, grants=grant_gate,
                    answers=judge_from_answers.judged, reading_pages=reading_pages.written,
                    library=InProcessLibrary(), call_record=call_record,
                    clients=CallingClients)
