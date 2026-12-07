"""One call-log row per attempt, for the stages that make LLM calls.

Every calling stage drives a fixed work list of *work items* (the
counterpart's turn, the agent's turn, a judge call) and retries
each item up to a validation cap. A work item is identified by ``unit_id``
and ``prompt_sha256`` together: one work item may legitimately issue more than
one independent prompt, while a validation retry repeats the same prompt. This
module captures one structured row per *attempt* — the universal signal
envelope the provider surfaces (``network_attempts``, ``finish_reason``,
token counts, ``latency_ms``) joined with the stage's validation ``status``.

Every row carries the prompt text and the output text beside their
sizes and the prompt's hash: a run that stored only a hash could not be
replayed or audited, and would lose a rejected attempt's output entirely. The
downstream health analyzer reads ``<run>/call_logs/<stage>.jsonl`` for output
instability, retry pressure and anomalies off the generic signals alone, so
it holds for a package it was never built against.
"""

from __future__ import annotations

import json
import threading
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

from evenwhen.core.completion import ProviderCompletion
from evenwhen.core.contracts import (
    CALL_RECORD_SCHEMA,
    NO_AUDIO_CALL_RECORD_SCHEMA,
    STATUS_ACCEPTED,
    STATUS_ERROR,
    STATUS_REJECTED,
    UNPREFIXED_CALL_RECORD_SCHEMA,
)
from evenwhen.core.json_contracts import sha256_text

#: The records the estimate learns from: those that mark a call of the trial.
MEASURED_CALL_RECORD_SCHEMAS = (CALL_RECORD_SCHEMA, NO_AUDIO_CALL_RECORD_SCHEMA,
                                UNPREFIXED_CALL_RECORD_SCHEMA)


def now_iso() -> str:
    """Evenwhen's clock, as every row it writes stamps it — the call log's
    rows and the state rows alike."""
    return datetime.now(UTC).isoformat(timespec="milliseconds")

_STATUSES = frozenset({STATUS_ACCEPTED, STATUS_REJECTED, STATUS_ERROR})


@dataclass(frozen=True)
class CallRecord:
    """One LLM call attempt within a stage, with its provider envelope and how it
    ended, its ``status``."""

    stage: str
    unit_id: str
    attempt: int
    max_attempts: int
    status: str
    # Wall-clock time the attempt was recorded (UTC ISO, millisecond resolution). It does
    # not participate in retry/instability analysis (call_health.py) — it lets a call log be
    # replayed into a timeline (calls per N-second window) after the fact, without having
    # watched the run live.
    recorded_at: str | None = None
    model: str | None = None
    # The model the provider reported as answering, versus `model` (what was requested). The
    # two differ when an unversioned alias is served by a dated snapshot — the only
    # evidence of whether the model behind a run changed between runs.
    served_model: str | None = None
    network_attempts: int | None = None
    # How many of the abandoned network attempts were timeouts (billed server-side, response
    # discarded) rather than retryable 5xx. Cost bills only these as double-spend.
    network_timeout_attempts: int | None = None
    finish_reason: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    cache_hit_tokens: int | None = None
    cache_miss_tokens: int | None = None
    cache_write_tokens: int | None = None
    # The upstream a router reported serving the call, which holds the cache the
    # call's hits came from.
    served_by: str | None = None
    # The share of `output_tokens` spent reasoning, where the provider reports it,
    # and the effort the model was asked to reason at, where the caller set one.
    reasoning_tokens: int | None = None
    reasoning_effort: str | None = None
    # The routing session the call was sent under, or, on a route that is sent
    # none, the one its run of calls goes under; and what the provider charged
    # for it, in USD, where its response stated it.
    routing_session: str | None = None
    charge_usd: float | None = None
    # What the charge is made of, where OpenRouter's usage states it: its
    # ``cost``, whether the call ran on the account's own upstream key
    # (``is_byok``), and the upstream's cost, which the charge adds only then.
    cost_usd: float | None = None
    is_byok: bool | None = None
    upstream_cost_usd: float | None = None
    latency_ms: float | None = None
    output_chars: int | None = None
    prompt_sha256: str | None = None
    # The fingerprint of the JSON Schema the call's reply was held to, where
    # the call sent one: its canonical JSON, hashed.
    schema_sha256: str | None = None
    # The texts themselves. `prompt` is what the model was shown; `output` is
    # what it returned, on every status that returned one (accepted and
    # rejected) — a rejected attempt's text is the evidence of why.
    prompt: str | None = None
    output: str | None = None
    # Which version of the prompt template produced `prompt` — the caller's own
    # template identifier (e.g. ``model_prompt.MODEL_PROMPT_VERSION``), not the
    # prompt text itself. None for a call with no template at all (a turn of
    # the agent's: no Evenwhen-authored prompt to version).
    # Lets a call log answer "which template version produced
    # this row" without re-hashing prompt_sha256 against a table of known templates.
    template_version: str | None = None
    reason: str | None = None
    # True for a call asking one of the trial's pages, which the engine
    # ships and no package wrote (`evaluation/trial.py`): billed as any
    # other, and measuring nothing of a package's calls.
    trial: bool | None = None
    # The name of the requirement the page asks, on a call asking a page of
    # the package's; and, on every call of a judging model, the fingerprint
    # of the beginning every page of the package with the same references
    # shares, which a provider's cache can serve across episodes
    # (`evaluation/page.py`).
    requirement: str | None = None
    prefix_sha256: str | None = None
    # The seconds of audio a call of the transcriber was sent, or a live
    # session of the counterpart's was open: what the rate table prices it by
    # where its provider states no charge; and, for a call of a model that
    # hears, the fingerprint of the audio file it was sent.
    audio_seconds: float | None = None
    audio_sha256: str | None = None

    def __post_init__(self) -> None:
        if self.status not in _STATUSES:
            raise ValueError(
                f"call record status must be one of {sorted(_STATUSES)}, got {self.status!r}"
            )
        if self.attempt < 1:
            raise ValueError("call record attempt must be >= 1")
        if self.max_attempts < self.attempt:
            raise ValueError("call record max_attempts must be >= attempt")

    def to_dict(self) -> dict[str, object]:
        row: dict[str, object] = {"schema": CALL_RECORD_SCHEMA}
        row.update({key: value for key, value in asdict(self).items() if value is not None})
        return row


@dataclass(frozen=True)
class CallRequest:
    """What a call asked of its model, as its record names it: the ``prompt``; the version
    of the template that wrote it, the effort the model was asked to reason at and the
    fingerprint of the reply schema it sent, where the caller gives them; whether it asks
    a page of the trial, ``trial``, the ``requirement`` its page asks and the fingerprint
    of the beginning the package's pages share, ``prefix_sha256``; the routing session the
    caller's run of calls goes under; and ``audio_seconds``, the audio a call of the
    transcriber or of an audio judge was sent, or the seconds a live session of the
    counterpart's was billed for, with ``audio_sha256``, the fingerprint of the audio file
    an audio judge was sent."""

    prompt: str
    template_version: str | None = None
    reasoning_effort: str | None = None
    schema_sha256: str | None = None
    trial: bool = False
    requirement: str | None = None
    prefix_sha256: str | None = None
    routing_session: str | None = None
    audio_seconds: float | None = None
    audio_sha256: str | None = None


def call_record(*, stage: str, unit_id: str, attempt: int, max_attempts: int, status: str,
                request: CallRequest, completion: ProviderCompletion,
                reason: str | None = None) -> CallRecord:
    """Build a ``CallRecord`` from a completed provider call, what it asked, ``request``,
    and its validation status.

    Both accepted and rejected attempts pass a real ``completion`` here: a
    rejected attempt still received provider text (validation of it failed), so
    its envelope — tokens, ``finish_reason``, ``network_attempts``, latency — is
    just as informative for instability analysis as an accepted one.
    ``recorded_at`` is the wall-clock time it was recorded. The request's routing
    session is recorded where the completion carries none, as on a route that is sent
    none.
    """
    prompt = request.prompt
    return CallRecord(
        stage=stage,
        unit_id=unit_id,
        attempt=attempt,
        max_attempts=max_attempts,
        status=status,
        recorded_at=now_iso(),
        model=completion.model or None,
        served_model=getattr(completion, "served_model", None) or None,
        network_attempts=completion.network_attempts,
        network_timeout_attempts=completion.network_timeout_attempts,
        finish_reason=completion.finish_reason,
        input_tokens=completion.input_tokens,
        output_tokens=completion.output_tokens,
        total_tokens=completion.total_tokens,
        cache_hit_tokens=completion.cache_hit_tokens,
        cache_miss_tokens=completion.cache_miss_tokens,
        cache_write_tokens=completion.cache_write_tokens,
        served_by=completion.served_by,
        reasoning_tokens=completion.reasoning_tokens,
        reasoning_effort=request.reasoning_effort,
        routing_session=completion.routing_session or request.routing_session,
        charge_usd=completion.charge_usd,
        cost_usd=completion.cost_usd,
        is_byok=completion.is_byok,
        upstream_cost_usd=completion.upstream_cost_usd,
        latency_ms=completion.latency_ms,
        output_chars=len(completion.output),
        prompt_sha256=sha256_text(prompt),
        schema_sha256=request.schema_sha256,
        prompt=prompt,
        output=completion.output,
        template_version=request.template_version,
        reason=reason,
        trial=request.trial or None,
        requirement=request.requirement,
        prefix_sha256=request.prefix_sha256,
        audio_seconds=request.audio_seconds,
        audio_sha256=request.audio_sha256,
    )


def call_record_error(*, stage: str, unit_id: str, attempt: int, max_attempts: int, model: str,
                      request: CallRequest, reason: str, network_attempts: int | None = None,
                      network_timeout_attempts: int | None = None) -> CallRecord:
    """Build a ``CallRecord`` for a provider call that returned no completion: what it
    asked, ``request``, and the network attempts it made and how many of them timed out,
    where the failure says."""
    if not model:
        raise ValueError("error call records require the configured model")
    prompt = request.prompt
    return CallRecord(
        stage=stage,
        unit_id=unit_id,
        attempt=attempt,
        max_attempts=max_attempts,
        status=STATUS_ERROR,
        recorded_at=now_iso(),
        model=model,
        network_attempts=network_attempts,
        network_timeout_attempts=network_timeout_attempts,
        reasoning_effort=request.reasoning_effort,
        routing_session=request.routing_session,
        prompt_sha256=sha256_text(prompt),
        schema_sha256=request.schema_sha256,
        prompt=prompt,
        template_version=request.template_version,
        reason=reason,
        trial=request.trial or None,
        requirement=request.requirement,
        prefix_sha256=request.prefix_sha256,
        audio_seconds=request.audio_seconds,
        audio_sha256=request.audio_sha256,
    )


class CallLog:
    """Thread-safe append-only writer for one stage's call log.

    Stages fan their work list out across a ``ThreadPoolExecutor``; ``record`` is
    called from worker threads. Each row is appended as one JSONL line under a
    lock, so a crashed run still leaves a valid (if partial) log. Appending keeps
    the writer O(1) per call; a full-file rewrite on every append is O(n^2) over
    a stage's thousands of calls.

    ``truncate`` (default True) empties the file on construction so a re-run does
    not append to a stale log — right for a stage, whose out_dir is prepared fresh
    for each attempt, so the log and the attempt share one lifetime. A writer whose
    calls legitimately accumulate across several invocations against one path (the
    judge's log in a run directory, written again on every judging pass) must pass
    ``truncate=False``: those are real billed calls, and truncating destroys the
    earlier ones' only billing evidence.

    A log that is closed takes no more rows: a run stopped by its deadline
    closes its logs before it records their sha256, so a call still in flight
    that returns after it cannot change a file the run has recorded.
    """

    def __init__(self, path: str | Path, *, truncate: bool = True) -> None:
        self._path = Path(path)
        self._lock = threading.Lock()
        self._closed = False
        self._path.parent.mkdir(parents=True, exist_ok=True)
        if truncate or not self._path.exists():
            self._path.write_text("", encoding="utf-8")

    @property
    def path(self) -> Path:
        return self._path

    def record(self, record: CallRecord) -> None:
        # Serialize outside the lock to keep the critical section to the write.
        line = json.dumps(record.to_dict(), ensure_ascii=False, sort_keys=True)
        with self._lock:
            if self._closed:
                return
            with self._path.open("a", encoding="utf-8") as handle:
                handle.write(line + "\n")

    def close(self) -> None:
        """Take no more rows. A row being written finishes first."""
        with self._lock:
            self._closed = True


class LazyCallLog:
    """A ``CallLog`` that materializes on the first row — constructing one
    touches no disk at all.

    A judged run can legitimately ledger zero calls (everything served from
    cached rows), and eagerly creating the file then destroys the only billing
    evidence the run already on disk has. Its rows are appended to what the
    file holds.
    """

    def __init__(self, path: str | Path) -> None:
        self._path = Path(path)
        self._log: CallLog | None = None
        self._materialize_lock = threading.Lock()

    @property
    def path(self) -> Path:
        return self._path

    def record(self, record: CallRecord) -> None:
        if self._log is None:
            with self._materialize_lock:
                if self._log is None:
                    self._log = CallLog(self._path, truncate=False)
        self._log.record(record)
