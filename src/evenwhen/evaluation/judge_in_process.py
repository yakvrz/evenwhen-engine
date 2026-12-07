"""The judge in the engine's process: the judging models' providers, called from here, with the
prompts written, asked and read here (:class:`~evenwhen.evaluation.judge_interface.Judging`).

It keeps its record of each run where its run records say (`evaluation/run_records.py`): every
call each model makes, logged with its prompt, and the replies each model gives, under the page
each answers, the stage it answered in, the model that gave it and the protocol it was asked
under (`evaluation/kept_replies.py`), so judging the run again with the same models pays only for
the pages nobody has answered. A pass whose judge is an answers file (`evaluation/answered.py`)
reads none of the replies kept, since the file is the one authority on what its answerer said,
and keeps those it read there; where it leaves a page unanswered, the pass writes the pages
still unanswered in the record.
"""
from __future__ import annotations

import threading
import time
from collections.abc import Callable, Generator, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from evenwhen.core.call_log import LazyCallLog
from evenwhen.core.contracts import (
    BRIEF_CHECK_STAGE,
    HEARING_STAGE,
    JUDGE_STAGE,
    NO_REASONING,
    STATUS_ACCEPTED,
)
from evenwhen.core.data import read_jsonl
from evenwhen.core.json_contracts import sha256_text
from evenwhen.core.price_limit import PriceLimit
from evenwhen.core.provider_routing import routing_session
from evenwhen.episodes.deadline import Cancelled, Deadline
from evenwhen.evaluation.answered import Answers, write_pages
from evenwhen.evaluation.asked_conversations import Asked, Model, asked
from evenwhen.evaluation.judge_interface import (
    ConversationJudged,
    ConversationToJudge,
    JudgingFinished,
    JudgingModel,
    JudgingRequest,
    PackageFacts,
    PageRead,
    PriceCeiling,
    TakenRun,
)
from evenwhen.evaluation.judge_names import judge_name
from evenwhen.evaluation.judge_reply import protocol_of
from evenwhen.evaluation.judging_stopped import DeadlinePassed
from evenwhen.evaluation.kept_replies import Kept
from evenwhen.evaluation.logged_provider import (
    Guarded,
    LoggedProvider,
    Priced,
    SpendStop,
    refuse_past,
)
from evenwhen.evaluation.page import SYSTEM
from evenwhen.evaluation.price_so_far import not_charged_yet
from evenwhen.evaluation.run_cost import cost as run_cost
from evenwhen.evaluation.run_cost import pages_held
from evenwhen.evaluation.run_records import RunRecords
from evenwhen.evaluation.taken_rules import opened
from evenwhen.evaluation.trial import Refusing
from evenwhen.package.host import Succeeded
from evenwhen.package.recorded import Recorded, as_recorded
from evenwhen.package.recording_readings import RecordingReadings
from evenwhen.runs import artifacts as run_artifacts

#: The digest of the text a reader reads under, the page's system message, which
#: a reading records.
SYSTEM_SHA256 = sha256_text(SYSTEM)


def pass_session(stage: str, run: str, asked_in: str) -> str:
    """The routing session the calls of ``stage`` of the pass over the run of identifier
    ``run`` begun at ``asked_in`` are sent under: the pages of a pass share their beginnings,
    and a prompt cache belongs to the upstream that holds it, so the pass's calls are kept on
    one."""
    return routing_session(stage, run, asked_in)


class _Stopped:
    """What stopped a pass by a message: its deadline passing, or its caller cancelling it,
    for a reason."""

    def __init__(self) -> None:
        self.deadline = False
        self.cancelled: str | None = None

    def refuse(self, deadline: Deadline | None) -> None:
        """Ask no page once the pass is stopped, or once ``deadline`` has passed."""
        if self.deadline:
            raise DeadlinePassed()
        if self.cancelled is not None:
            raise Cancelled(self.cancelled)
        if deadline is not None:
            refuse_past(deadline)


#: What holds a pass to its request's price ceiling: from the ceiling and what the run holds
#: beyond what its reports charged, the price limit each page's charge is held against.
PriceLimitOf = Callable[[PriceCeiling, float], PriceLimit]


def price_limit(ceiling: PriceCeiling, spent: float) -> PriceLimit:
    """The price limit of a pass in this process alone: the ceiling, with what the run holds
    beyond what its reports charged spent already."""
    return PriceLimit(ceiling.limit_usd, ceiling.rates, spent)


class InProcessJudge:
    """The judge whose models are ``judge``, and the brief check and the audio judge where they
    are given, each a provider, its record of each run kept where ``records`` says; asking up to
    ``at_once`` calls at once. A pass with a price ceiling holds each page's charge against the
    limit ``limit_of`` gives, by default one in this process alone (:func:`price_limit`)."""

    def __init__(self, judge: Any, *, at_once: int, records: RunRecords, brief_check: Any = None,
                 hearing: Any = None, limit_of: PriceLimitOf = price_limit) -> None:
        self.providers = {stage: provider for stage, provider in (
            (JUDGE_STAGE, judge), (BRIEF_CHECK_STAGE, brief_check), (HEARING_STAGE, hearing))
            if provider is not None}
        self.at_once, self.records, self.limit_of = at_once, records, limit_of
        self._logged: dict[str, dict[str, Any]] = {}
        self._stopped: dict[tuple[str, str], _Stopped] = {}
        self._stopping = threading.Lock()

    @property
    def models(self) -> tuple[JudgingModel, ...]:
        return tuple(JudgingModel(stage, str(getattr(provider, "model", "") or ""),
                                  str(getattr(provider, "reasoning_effort", NO_REASONING)))
                     for stage, provider in self.providers.items())

    @property
    def from_answers_file(self) -> bool:
        return isinstance(self.providers[JUDGE_STAGE], Answers)

    @property
    def version(self) -> str:
        return SYSTEM_SHA256

    def cost(self, run: str, *, whole_run: bool) -> Mapping[str, Any]:
        logged = self._logged.get(run, {})
        billed = [(one.stage, _Billed(one.model, one.reasoning_effort,
                                      list(getattr(logged.get(one.stage), "calls", ()))))
                  for one in self.models]
        record = self.records.of(run)
        spent = run_cost(record, billed, with_models=whole_run)
        held = pages_held(run_artifacts.call_log(record, JUDGE_STAGE))
        return {**spent, "judge_prompts": held} if held is not None else spent

    def stop(self, run: str, asked_in: str, cancelled: str | None = None) -> None:
        with self._stopping:
            stopped = self._stopped.setdefault((run, asked_in), _Stopped())
        if cancelled is None:
            stopped.deadline = True
        else:
            stopped.cancelled = cancelled

    def judged(self, request: JudgingRequest
               ) -> Iterator[ConversationJudged | JudgingFinished]:
        """Each conversation of ``request`` judged as soon as it is, every call logged and the
        replies given kept in the record of the run however the judging ends; then, the pages
        an answers file left unanswered written in the record, or the file of them removed
        where none is left."""
        record = self.records.of(request.run)
        answered = self.from_answers_file
        names = {one.stage: judge_name(one.model, one.reasoning_effort) for one in self.models}
        kept = Kept(record / run_artifacts.ANSWERS, names, read=not answered,
                    asked_in=request.asked_in)
        logged = self._logged[request.run] = self._logged_in(record, request, answered)
        deadline = (Deadline(time.monotonic(), request.deadline.seconds, request.deadline.grace)
                    if request.deadline is not None else None)
        providers = self._guarded(request, record, logged, deadline, answered)
        models = [Model(stage, names[stage], provider, kept.answers[stage])
                  for stage, provider in providers.items()]
        first = _FirstCalls(record, logged)
        unanswered: list[str] = []
        conversations, ran = asked_of(request, self.records.calls_of(request.run))
        try:
            yield from with_taken(asked(conversations, request.facts, models, self.at_once,
                                        unanswered, read_of=lambda stage, page: PageRead(
                                            page, kept.asked_in_of(stage, page),
                                            first.tokens(page)),
                                        deadline=deadline), ran)
        except Refusing as refusing:
            raise refusing.refusal from None
        finally:
            # What this pass paid for stays bought, whether or not the judging finished: a
            # failure part way must not cost the run the answers already paid for. A pass
            # from an answers file keeps what it read while pages are pending too, so each
            # answered page is known, with the protocol it was written under, after the
            # protocol changes.
            kept.write()
            with self._stopping:
                self._stopped.pop((request.run, request.asked_in), None)
        pages = record / run_artifacts.PAGES
        if not unanswered:
            pages.unlink(missing_ok=True)
            yield JudgingFinished(0)
            return
        yield JudgingFinished(write_pages(pages, unanswered))

    def _logged_in(self, record: Path, request: JudgingRequest,
                   answered: bool) -> dict[str, Any]:
        """Each model's provider with every call it makes logged in ``record``, in its stage,
        under the routing session of its stage of the pass; an answers file's as it is, since
        it calls no model."""
        if answered:
            return dict(self.providers)
        return {stage: LoggedProvider(
            provider, log=LazyCallLog(run_artifacts.call_log(record, stage)), stage=stage,
            template_version=protocol_of(stage),
            session=pass_session(stage, request.run, request.asked_in))
            for stage, provider in self.providers.items()}

    def _guarded(self, request: JudgingRequest, record: Path, logged: Mapping[str, Any],
                 deadline: Deadline | None, answered: bool) -> dict[str, Any]:
        """Each model's provider, stopped before a page that would carry the pass past what its
        calls may bill, after its deadline and once a message stops it, where the replies are
        not an answers file's; and the judge and the audio judge before a page whose charge
        would take what the run is charged over the request's price ceiling, where there is
        one."""
        guarded = dict(logged)
        if answered:
            return guarded
        ceiling = request.ceiling
        if ceiling is not None:
            spent = (0.0 if ceiling.so_far is None
                     else not_charged_yet(record, ceiling.rates, ceiling.so_far))
            limit = self.limit_of(ceiling, spent)
            answered_pages: set[str] = set()
            for stage in (JUDGE_STAGE, HEARING_STAGE):
                if stage in guarded:
                    guarded[stage] = Priced(guarded[stage], limit, answered_pages)
        if request.spend is not None:
            spend = SpendStop(request.spend.limit_usd, request.spend.reserves)
            guarded = {stage: spend.guarded(stage, provider)
                       for stage, provider in guarded.items()}
        with self._stopping:
            stopped = self._stopped.setdefault((request.run, request.asked_in), _Stopped())
        return {stage: Guarded(provider, lambda: stopped.refuse(deadline))
                for stage, provider in guarded.items()}


@dataclass(frozen=True)
class _Billed:
    """A judging model as a run's cost reads it: its model, the effort it reasons at and the
    calls it made in this process, each without its prompt and reply."""

    model: str
    reasoning_effort: str
    calls: Sequence[Mapping[str, Any]]


class _FirstCalls:
    """The input tokens of the first call that answered each prompt of the judge and the audio
    judge, by the prompt's fingerprint: those the record of the run's calls held when the pass
    began, and then those the pass's own calls add, in the order they were made."""

    def __init__(self, record: Path, providers: Mapping[str, Any]) -> None:
        self._tokens: dict[str, int] = {}
        self._calls = [getattr(providers[stage], "calls", [])
                       for stage in (JUDGE_STAGE, HEARING_STAGE) if stage in providers]
        self._read = [0] * len(self._calls)
        self._lock = threading.Lock()
        for stage in (JUDGE_STAGE, HEARING_STAGE):
            log = run_artifacts.call_log(record, stage)
            self._take(read_jsonl(log) if log.exists() else ())

    def _take(self, calls: Any) -> None:
        for call in calls:
            if (call.get("status", call.get("outcome")) == STATUS_ACCEPTED
                    and call.get("prompt_sha256")):
                self._tokens.setdefault(str(call["prompt_sha256"]),
                                        int(call.get("input_tokens") or 0))

    def tokens(self, page: str) -> int | None:
        """The input tokens of the first call that answered the prompt of fingerprint
        ``page``; None where no call has."""
        with self._lock:
            if page not in self._tokens:
                for at, calls in enumerate(self._calls):
                    held = list(calls[self._read[at]:])
                    self._read[at] += len(held)
                    self._take(held)
            return self._tokens.get(page)


def asked_of(request: JudgingRequest, record: Path
             ) -> tuple[list[Asked], dict[str, tuple[TakenRun, ...]]]:
    """Each conversation of ``request`` as the judge asks of it, read by the package's
    declarations the request gives, its recording's tracks found in ``record``, the folder of the
    record of the run's calls, whether each call succeeded as the request says: built as recorded
    when first needed, or at once where a rule taken by name is put on it, whose code runs here
    first (:func:`~evenwhen.evaluation.taken_rules.opened`); and what that code met, by the
    conversation's ID."""
    facts, recordings = request.facts, record
    taken = {one.name: one for one in facts.taken}
    conversations: list[Asked] = []
    ran: dict[str, tuple[TakenRun, ...]] = {}
    for one in request.conversations:
        if not any(rule.taken for rule in one.rules):
            conversations.append(Asked(one, _building(one, facts, recordings)))
            continue
        recorded = recorded_of(one, facts, recordings)
        rules, ran[one.conversation] = opened(one.rules, recorded, taken)
        conversations.append(Asked(replace(one, rules=rules), _built(recorded)))
    return conversations, ran


def with_taken(given: Generator[ConversationJudged, None, None],
               ran: Mapping[str, tuple[TakenRun, ...]]) -> Iterator[ConversationJudged]:
    """Each conversation of ``given`` with what the code of each rule taken by name met on it,
    ``ran``, beside the judge's results."""
    try:
        for one in given:
            yield replace(one, taken=ran.get(one.conversation, ()))
    finally:
        given.close()


def _building(conversation: ConversationToJudge, facts: PackageFacts,
              recordings: Path) -> Callable[[], Recorded]:
    return lambda: recorded_of(conversation, facts, recordings)


def _built(recorded: Recorded) -> Callable[[], Recorded]:
    return lambda: recorded


def recorded_of(conversation: ConversationToJudge, facts: PackageFacts,
                recordings: Path) -> Recorded:
    """``conversation`` as recorded, read by the package's declarations ``facts`` give, its
    recording's tracks found under ``recordings`` and read there, whether each call succeeded as
    it says."""
    recorded = as_recorded(conversation.row, conversation.snapshots, facts.tools,
                           facts.records, run=recordings, turn_silence=facts.turn_silence)
    recorded.reads = Succeeded(conversation.succeeded)
    recorded.readings = RecordingReadings(recorded)
    return recorded
