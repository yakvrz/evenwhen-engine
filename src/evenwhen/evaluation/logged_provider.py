"""A provider that logs every call it makes.

The runner logs the calls the agent's and the counterpart's turns make itself. The judge
is called directly by the evaluation of the checks, so nothing
between them and the provider would write a call log, and a call no log holds
is a call the cost report cannot price and the grant cannot decide. This
wrapper is that log: one line per call, in the same row every other call log
writes, under the id the cost report prices it as.

A run's judging asks no page once the run's deadline has passed
(:func:`refuse_past`), nor once a requirement's run has stopped the judging
(:func:`refuse_once_set`): its providers are held to both (:class:`Guarded`).
It asks none, either, that its spend and the calls in flight would carry past
what it may spend (:class:`SpendStop`), nor a rule's first page on a conversation
whose charge would take the run's price over its limit (:class:`Priced`).
"""
from __future__ import annotations

import hashlib
import json
import re
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

from evenwhen.core import model_rates
from evenwhen.core.call_log import CallRequest, call_record, call_record_error
from evenwhen.core.contracts import NO_REASONING, STATUS_ACCEPTED, STATUS_REJECTED
from evenwhen.core.json_contracts import canonical_json, sha256_text
from evenwhen.core.price_limit import PriceLimit, PriceLimitReached
from evenwhen.core.provider_errors import NotSent, UnreadableResponseError, network_attempts_of
from evenwhen.core.refusal import cli_text_of
from evenwhen.episodes.deadline import Cancelled, Deadline
from evenwhen.evaluation.judging_stopped import DeadlinePassed, SpendReached
from evenwhen.evaluation.page import is_asked_again, whole_of
from evenwhen.evaluation.trial import is_trial_page


class LoggedProvider:
    """``provider`` with every call logged to ``log`` (anything with
    ``record(CallRecord)``) under its stage, and the version of the
    prompt text it is asked in, ``template_version``. ``session`` is the
    routing session every call is sent under (``routing_session``): the
    pages of a judging pass share their beginnings, and a prompt cache
    belongs to the upstream that holds it, so the pass's calls are kept on
    one. Each row records it, on a route that is sent none too, so a call
    is told by its pass whatever route it took.

    Each call is numbered in its stage, ``judge_0001`` on, after the highest
    number the log at its ``path`` already holds: a judging pass appends to
    the log of the passes before it, and each call is a work item of its
    own."""

    def __init__(self, provider: Any, *, log: Any, stage: str,
                 template_version: str, session: str | None = None) -> None:
        self._provider = provider
        self._log = log
        self._stage = stage
        self._template_version = template_version
        self._session = session
        self._calls: int | None = None
        self._recording = threading.Lock()
        #: Every call this provider made, as its log's row holds it but for
        #: the page and the reply, with whether it asked a page again: the
        #: run's cost reads a pass's own calls as it reads the log.
        self.calls: list[dict[str, Any]] = []

    @property
    def model(self) -> str:
        return str(getattr(self._provider, "model", ""))

    @property
    def session(self) -> str | None:
        """The routing session its calls are sent under."""
        return self._session

    @property
    def reasoning_effort(self) -> str:
        return str(getattr(self._provider, "reasoning_effort", NO_REASONING))

    @property
    def route(self) -> str:
        """Where its calls are sent, as its provider names it; empty where it
        names none."""
        return str(getattr(self._provider, "route", "") or "")

    def complete_with_metadata(self, prompt: str, *, system: str, schema: Mapping[str, Any],
                               cached_prefix: int = 0, requirement: str | None = None,
                               prefix_sha256: str | None = None, heard: Any = None,
                               earlier_breakpoints: Sequence[int] = ()):
        """One call, logged: ``system`` its system message, ``prompt`` the
        user's, ``schema`` the JSON Schema its reply is held to,
        ``cached_prefix`` the prompt's beginning other prompts share, and
        ``earlier_breakpoints`` the lengths of shorter beginnings they share. Each
        row keeps the page whole as its prompt, so its ``prompt_sha256`` is
        the page's fingerprint (`evaluation/page.py`), and the schema's
        fingerprint beside it, the ``requirement`` the page asks, where it
        asks one of the package's, and ``prefix_sha256``, the fingerprint of
        the page's prefix; a call asking a page of the trial is marked
        ``trial`` (`evaluation/trial.py`). A call that fails is logged before its
        failure goes on to the caller: as rejected, with the usage it
        reported, where the provider returned a response with nothing to
        read, and as an error, with its network attempts, where it returned
        none. Calls may be made at once from several threads: each is
        numbered and recorded under a lock. A page sent with a recording,
        ``heard``, sends its audio beside it, and its row records the audio's
        seconds and its sha256. A call refused before it was sent is not logged."""
        page = whole_of({"system": system, "user": prompt, "schema": schema})
        asked = CallRequest(page, schema_sha256=sha256_text(canonical_json(schema)),
                            trial=is_trial_page(page), requirement=requirement,
                            prefix_sha256=prefix_sha256,
                            audio_seconds=heard.seconds if heard is not None else None,
                            audio_sha256=(hashlib.sha256(heard.audio).hexdigest()
                                          if heard is not None else None))
        try:
            completion = self._provider.complete_with_metadata(
                prompt, system=system, schema=schema, session=self._session,
                cached_prefix=cached_prefix,
                **({"earlier_breakpoints": tuple(earlier_breakpoints)}
                   if earlier_breakpoints else {}),
                **({"audio": heard.audio} if heard is not None else {}))
        except NotSent:
            raise
        except UnreadableResponseError as unread:
            if unread.completion is None:
                self._record_error(asked, unread)
            else:
                self._record(asked, unread.completion, STATUS_REJECTED, reason=str(unread))
            raise
        except Exception as failed:
            self._record_error(asked, failed)
            raise
        self._record(asked, completion, STATUS_ACCEPTED)
        return completion

    def _sent(self, asked: CallRequest) -> CallRequest:
        """What a call asked, ``asked``, with what this provider sends every call under: its
        template's version, the effort its model reasons at and its routing session."""
        return replace(asked, template_version=self._template_version,
                       reasoning_effort=self.reasoning_effort, routing_session=self._session)

    def _record(self, asked: CallRequest, completion: Any, status: str, *,
                reason: str | None = None) -> None:
        with self._recording:
            record = call_record(
                stage=self._stage, unit_id=self._next_unit(),
                attempt=1, max_attempts=1, status=status, request=self._sent(asked),
                completion=completion, reason=reason)
            self._log.record(record)
            self._keep(record, asked.prompt)

    def _record_error(self, asked: CallRequest, failed: Exception) -> None:
        attempts = network_attempts_of(failed)
        with self._recording:
            record = call_record_error(
                stage=self._stage, unit_id=self._next_unit(), attempt=1, max_attempts=1,
                model=self.model, request=self._sent(asked),
                reason=f"{type(failed).__name__}: {cli_text_of(failed)}", **attempts)
            self._log.record(record)
            self._keep(record, asked.prompt)

    def _keep(self, record: Any, prompt: str) -> None:
        """A call as :attr:`calls` keeps it."""
        kept = record.to_dict()
        kept.pop("prompt", None)
        kept.pop("output", None)
        self.calls.append({**kept, "asked_again": is_asked_again(prompt)})

    def _next_unit(self) -> str:
        """The next call's unit id, taken under the recording lock."""
        if self._calls is None:
            self._calls = _numbered(getattr(self._log, "path", None), self._stage)
        self._calls += 1
        return f"{self._stage}_{self._calls:04d}"

    def to_run_parameters(self) -> dict[str, Any]:
        inner = getattr(self._provider, "to_run_parameters", None)
        return dict(inner()) if callable(inner) else {"model": self.model}


def _numbered(path: Any, stage: str) -> int:
    """The highest number a call of ``stage`` carries in the log at
    ``path``, 0 where it holds none or there is no log."""
    if not isinstance(path, Path) or not path.is_file():
        return 0
    numbered = re.compile(rf"{re.escape(stage)}_(\d+)")
    highest = 0
    for line in path.read_text(encoding="utf-8", errors="replace").split("\n"):
        try:
            unit = json.loads(line).get("unit_id") if line.strip() else None
        except (ValueError, AttributeError):
            continue
        found = numbered.fullmatch(unit) if isinstance(unit, str) else None
        if found:
            highest = max(highest, int(found.group(1)))
    return highest


class Halted(BaseException):
    """A page not asked: another requirement's run stopped the judging.
    Carried as a ``BaseException``, so the requirement's code it passes
    through cannot take it for an error of its own."""


def refuse_past(deadline: Deadline) -> None:
    """Ask no page once ``deadline`` has passed, nor once its caller cancels the run, raising
    :class:`~evenwhen.episodes.deadline.Cancelled`."""
    if time.monotonic() >= deadline.at:
        raise DeadlinePassed()
    why = deadline.cancelled()
    if why is not None:
        raise Cancelled(why)


def refuse_once_set(stop: threading.Event) -> None:
    """Ask no page once ``stop`` is set."""
    if stop.is_set():
        raise Halted()


class Guarded:
    """A judging model's provider that runs ``before`` ahead of every page it
    asks, which stops the page by raising: :func:`refuse_past`,
    :func:`refuse_once_set`, or the pass's trial. Every other attribute is
    the provider's own."""

    def __init__(self, provider: Any, before: Callable[[], None]) -> None:
        self._provider = provider
        self._before = before

    def __getattr__(self, name: str) -> Any:
        return getattr(self._provider, name)

    def complete_with_metadata(self, *args: Any, **kwargs: Any) -> Any:
        self._before()
        return self._provider.complete_with_metadata(*args, **kwargs)


class SpendStop:
    """The hard stop on what a judging pass spends: no call starts where what
    the pass has billed, and a reserve for each call in flight and for this
    one, would pass ``limit_usd``. A provider reports what a call cost only
    once it answers, so the reserve stands for a call until then: the larger of
    what ``reserves`` holds for a call of its stage and what the pass's calls of
    that stage have billed on average, so a stage whose calls cost more than its
    estimate holds what they cost. What a pass bills past the limit is only what
    the calls in flight ledger past their reserves. The answers already given are
    kept, so the pass is resumed by judging again."""

    def __init__(self, limit_usd: float, reserves: Mapping[str, float]) -> None:
        self.limit_usd = limit_usd
        self._reserves = reserves
        self._held = threading.Lock()
        self._billed = 0.0
        #: What each stage's calls have billed, and how many there were.
        self._by_stage: dict[str, tuple[float, int]] = {}
        self._in_flight = 0.0

    def guarded(self, stage: str, provider: Any) -> _Spending:
        """``provider``, the model of ``stage``, held to this stop."""
        return _Spending(self, stage, self._reserves.get(stage, 0.0), provider)

    def start(self, stage: str, reserve: float) -> float:
        """What is held for a call of ``stage`` about to start, at least ``reserve``."""
        with self._held:
            billed, calls = self._by_stage.get(stage, (0.0, 0))
            held = max(reserve, billed / calls if calls else 0.0)
            if self._billed + self._in_flight + held > self.limit_usd:
                raise SpendReached()
            self._in_flight += held
            return held

    def finish(self, stage: str, held: float, calls: list[Mapping[str, Any]]) -> None:
        """The call of ``stage`` holding ``held`` is over, and these are the calls its
        provider logged since the last it counted."""
        with self._held:
            self._in_flight -= held
            for call in calls:
                billed = _billed(call, held)
                self._billed += billed
                spent, counted = self._by_stage.get(stage, (0.0, 0))
                self._by_stage[stage] = (spent + billed, counted + 1)


def _billed(call: Mapping[str, Any], otherwise: float) -> float:
    """What a logged call billed, or ``otherwise`` where no rate prices it."""
    try:
        rates = model_rates.rate_for_model(str(call.get("model") or ""))[1]
    except model_rates.UnpricedModelError:
        rates = None
    billed = model_rates.call_usd(call, rates)
    return otherwise if billed is None else billed


class _Spending:
    """A judging model's provider held to a :class:`SpendStop`. Every other
    attribute is the provider's own."""

    def __init__(self, stop: SpendStop, stage: str, reserve: float, provider: Any) -> None:
        self._stop = stop
        self._stage = stage
        self._reserve = reserve
        self._provider = provider
        self._counted = 0
        self._counting = threading.Lock()

    def __getattr__(self, name: str) -> Any:
        return getattr(self._provider, name)

    def complete_with_metadata(self, *args: Any, **kwargs: Any) -> Any:
        held = self._stop.start(self._stage, self._reserve)
        try:
            return self._provider.complete_with_metadata(*args, **kwargs)
        finally:
            with self._counting:
                logged = getattr(self._provider, "calls", ())
                calls, self._counted = list(logged[self._counted:]), len(logged)
            self._stop.finish(self._stage, held, calls)


class Priced:
    """A judging model's provider whose pages are charged to the run's price, held to ``limit``:
    a page that asks one of the package's rules, of no trial and not asked again, is charged
    the fee of a rule judged once, on its first answered call. Before such a call the fee is
    held, and where that would take the price over the limit no call is made and
    :class:`~evenwhen.core.price_limit.PriceLimitReached` is raised. ``answered`` holds the
    fingerprint of each page already charged, shared by the pass's providers. Every other
    attribute is the provider's own."""

    def __init__(self, provider: Any, limit: PriceLimit, answered: set[str]) -> None:
        self._provider = provider
        self._limit = limit
        self._answered = answered

    def __getattr__(self, name: str) -> Any:
        return getattr(self._provider, name)

    def complete_with_metadata(self, prompt: str, *, system: str, schema: Mapping[str, Any],
                               requirement: str | None = None, heard: Any = None,
                               **kwargs: Any) -> Any:
        page = whole_of({"system": system, "user": prompt, "schema": schema})
        fingerprint = sha256_text(page)
        rates = self._limit.rates
        charged = (requirement is not None and not is_trial_page(page)
                   and not is_asked_again(page) and fingerprint not in self._answered)
        held = rates.rule_judged if charged else 0.0
        if charged and not self._limit.hold(held):
            raise PriceLimitReached(self._limit.limit_usd)
        try:
            completion = self._provider.complete_with_metadata(
                prompt, system=system, schema=schema, requirement=requirement, heard=heard,
                **kwargs)
        except BaseException:
            self._limit.settle(held, 0.0)
            raise
        first = charged and fingerprint not in self._answered
        self._answered.add(fingerprint)
        self._limit.settle(held, rates.rule_judged if first else 0.0)
        return completion
