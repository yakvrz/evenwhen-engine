"""What a provider call returned — the one value both the caller and the log read.

What belongs here: the shape of a completed provider call, and nothing that
performs one or writes one down. `model_provider` makes the call, `call_log` writes
its row, `core/model_rates` prices it — each imports this and none imports
another for it.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ProviderCompletion:
    output: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    # DeepSeek (and compatible) report how many input tokens were served from the
    # prefix cache vs recomputed; capturing the split makes input cost exact
    # instead of an upper bound priced at the cache-miss rate.
    cache_hit_tokens: int | None = None
    cache_miss_tokens: int | None = None
    # The prompt tokens the provider reports writing to its cache, where it reports
    # them: a model that bills a cache write above its input rate bills these so.
    cache_write_tokens: int | None = None
    # The upstream a router says served the call, read off the response body where
    # it names one (OpenRouter's ``provider``). A cache belongs to the upstream
    # that holds it, so whether the calls sharing a prefix landed on one upstream
    # is what their cache hits are read against.
    served_by: str | None = None
    # The share of ``output_tokens`` the model spent reasoning before its reply,
    # where the provider reports it. Billed as output like the reply.
    reasoning_tokens: int | None = None
    finish_reason: str | None = None
    # The model the provider says answered, read off the response body — as opposed to
    # ``model``, which is what we asked for. Usually the same string; when the
    # provider serves a dated snapshot behind an unversioned alias, this is the only
    # place that difference is observable.
    #
    # Without it, a provider-side model swap behind an unversioned alias is
    # unfalsifiable from the artifacts alone: byte-identical prompts (same
    # prompt_sha256, temperature 0.0, same config sha) can yield diverging
    # answers with no way to tell whether the model changed.
    served_model: str | None = None
    network_attempts: int = 1
    # How many of the abandoned network attempts (network_attempts - 1) were timeouts
    # rather than retryable 5xx. A timeout means the request was sent and processed
    # server-side (billed) but the response discarded; a 5xx retry typically did not
    # ledger. Only timeouts are true billed-but-abandoned double-spend, so cost bills
    # exactly this count (not all abandoned attempts; ``runs.cost_report``).
    network_timeout_attempts: int = 0
    latency_ms: float | None = None
    # The model that produced this completion, so the call log records which model
    # ran each call and cost can be priced per model rather than one flat rate.
    model: str = ""
    # The routing session the call was sent under, where one was sent: the
    # calls that share it are kept on one upstream, which holds their cache.
    routing_session: str | None = None
    # What the provider charged for the call, in USD, where its response states
    # it: on OpenRouter, ``usage.cost``, and the upstream's cost beside it for a
    # call on the account's own upstream key. The ledger reads it before the rate
    # table.
    charge_usd: float | None = None
    # The parts of OpenRouter's usage the charge is made of, as it states them:
    # ``usage.cost``, ``usage.is_byok`` and
    # ``usage.cost_details.upstream_inference_cost``.
    cost_usd: float | None = None
    is_byok: bool | None = None
    upstream_cost_usd: float | None = None
