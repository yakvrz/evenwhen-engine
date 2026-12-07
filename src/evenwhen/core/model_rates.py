"""The one USD-per-token rate table, and the pure pricing arithmetic over it.

Lives in core (dependency-light) because both sides of the spend boundary need it downward:
the post-hoc rollup (``runs.cost_report`` — reads a real run's call logs and reports what
was actually spent) and a pre-spend projection (the CLI ``--estimate`` surfaces) both
price a model call with this exact table and this exact formula, so the two numbers can
never state the arithmetic differently or use a different rate for the same model. The
paid surfaces need the pre-spend side and ``runs`` needs the post-hoc side — core is the
only layer both can import from (the import-layering gate holds it)."""
from __future__ import annotations

from collections.abc import Callable, Collection, Iterable, Iterator, Mapping
from contextlib import contextmanager
from typing import Any

from evenwhen.core import endings
from evenwhen.core.logged_calls import count_of
from evenwhen.core.refusal import RefusedValue
from evenwhen.core.report_format import counted

# Known per-model rates, USD per 1M tokens: (cache-miss input, cache-hit input, output,
# cache write), and, for a model whose calls carry audio, USD per second of it. The cache
# write is optional: a rate without one bills the tokens a call writes to its provider's
# cache at the input rate. A rate without an audio figure bills a call's audio nothing.
# Extend / override at the call site via the model_rates argument, a profile's `[rates]`
# table, or `cost --rate model=in,hit,out[,write[,audio]]`. Add other models here as their
# pricing is confirmed. No fallback rate exists: an unpriced model is refused, never
# silently guessed at another model's rate — see ``UnpricedModelError`` below.
#
# A call's bill reads the provider's own charge where the call's log holds one; this table
# prices the calls that hold none and every estimate's projection, at the route a call is
# sent to. A model named as OpenRouter names it is priced at OpenRouter's headline price
# for it, the route it sends a call that names no provider to, below the long-context tier
# (https://openrouter.ai/api/v1/models); the charges recorded on this package's runs
# correct it where the calls took another route. A model named as its maker's API names
# it is priced at the maker's list price.
BUILTIN_MODEL_RATES: dict[str, tuple[float, ...]] = {
    # Anthropic's listed price: a cache read a twentieth of Opus's input rate
    # and a tenth of Sonnet's, and a write a quarter more than the input rate.
    # Each goes by its dotted name through OpenRouter and by its dashed name
    # through Anthropic's API.
    "anthropic/claude-opus-5.5": (4.00, 0.20, 20.00, 5.00),
    "claude-opus-5-5": (4.00, 0.20, 20.00, 5.00),
    "anthropic/claude-haiku-5.5": (0.10, 0.01, 0.50, 0.125),
    "anthropic/claude-sonnet-5.5": (2.00, 0.20, 10.00, 2.50),
    "claude-sonnet-5-5": (2.00, 0.20, 10.00, 2.50),
    "deepseek/deepseek-v4.1-flash": (0.03, 0.01, 0.50),
    # Google's list price, which is what OpenRouter charges a call of it. Gemini
    # caches the shared beginning a call marks (``breakpoint_mark``), and a read
    # bills a tenth of the input rate; a write is priced here at the input rate,
    # and a call's own charge corrects it where its log holds one.
    "google/gemini-3.8-flash": (0.75, 0.075, 3.75),
    "openai/gpt-6-luna": (0.10, 0.01, 0.50, 0.125),
    "openai/gpt-6.1-terra": (1.00, 0.05, 5.00, 1.25),
    "xiaomi/mimo-v2.6-flash": (0.14, 0.0028, 0.28),
    # The models of a spoken run's seats, each priced by its audio alone, USD a second of it.
    # The counterpart's live sessions through OpenAI's API, at the maker's list price of a
    # minute of session, billed by the second. The transcriber's models are those whose
    # replies carry each word's times, which the transcriber reads: through OpenAI's API,
    # whisper-1 at the maker's list price for a minute of audio; through OpenRouter,
    # mai-transcribe-2 at OpenRouter's posted price of an hour of audio, which is what its
    # replies charge, each call's audio rounded up to the whole second.
    "gpt-live-1": (0.0, 0.0, 0.0, 0.0, 0.05 / 60),
    "whisper-1": (0.0, 0.0, 0.0, 0.0, 0.006 / 60),
    "microsoft/mai-transcribe-2": (0.0, 0.0, 0.0, 0.0, 0.10 / 3600),
}

#: The highest rate any listed route and context tier of each model bills, from
#: OpenRouter's endpoints API (https://openrouter.ai/api/v1/models/<id>/endpoints).
#: It prices an estimate's ``usd_at_the_token_cap`` and nothing else, so the figure
#: an approver reads beside the projection survives a failover to the dearest route
#: and a prompt past the long-context threshold. The projection is priced at the
#: route a call is sent to (``BUILTIN_MODEL_RATES``).
HIGHEST_ROUTE_RATES: dict[str, tuple[float, ...]] = {
    # The dearest listed provider, with no cache discount assumed; through
    # Anthropic's API, its one route.
    "anthropic/claude-opus-5.5": (4.00, 4.00, 20.00, 5.00),
    "claude-opus-5-5": (4.00, 4.00, 20.00, 5.00),
    "claude-sonnet-5-5": (2.00, 2.00, 10.00, 2.50),
    "deepseek/deepseek-v4.1-flash": (0.375, 0.375, 1.50),
    "google/gemini-3.8-flash": (1.35, 1.35, 6.75),
    "openai/gpt-6-luna": (0.40, 0.40, 1.50, 0.50),
    "openai/gpt-6.1-terra": (2.00, 2.00, 10.00, 2.50),
    "xiaomi/mimo-v2.6-flash": (0.175, 0.175, 0.35),
}


def highest_rate(model: str, rates: tuple[float, ...]) -> tuple[float, ...]:
    """The most a token of each kind bills on any route of ``model``: its
    :data:`HIGHEST_ROUTE_RATES` rate where it lists the model, and never below
    ``rates``, the rate the model is priced at, which is all a model it does
    not list has."""
    listed = HIGHEST_ROUTE_RATES.get(model)
    if listed is None:
        return rates

    def whole(rate: tuple[float, ...]) -> tuple[float, ...]:
        return (*rate[:3], rate[3] if len(rate) > 3 else rate[0])

    return tuple(max(one, other) for one, other in zip(whole(rates), whole(listed), strict=True))


def resolve_model_rates(
    *, overrides: Mapping[str, tuple[float, ...]] | None = None,
) -> dict[str, tuple[float, ...]]:
    """Every rate, by precedence: an explicit override, then the operator's declared
    rate card, then the curated ``BUILTIN_MODEL_RATES`` table. A model in none of them
    is not in the returned table, and the caller refuses it (``UnpricedModelError``)."""
    return {**BUILTIN_MODEL_RATES, **declared_model_rates(), **(overrides or {})}


#: The setting that holds the operator's own rate card on the command line: ``MODEL=in,hit,out
#: [,write]`` entries joined by ``;``, USD per 1M tokens. A profile's ``[rates]`` table
#: materializes here, the same way its ``[models]`` pins the models, so every
#: stage that prices reads the same card without a per-command flag.
MODEL_RATES_ENV = "EVENWHEN_MODEL_RATES"


def no_declared_rates() -> dict[str, tuple[float, ...]]:
    """The rate card of an operator who declares none."""
    return {}


#: Where the operator's own rate card is read from, as each price is worked out
#: (:func:`declared_by`). The card is the operator's, so it holds for the whole process.
_declared_source: Callable[[], Mapping[str, tuple[float, ...]]] = no_declared_rates


@contextmanager
def declared_by(source: Callable[[], Mapping[str, tuple[float, ...]]]) -> Iterator[None]:
    """Read the operator's own rate card from ``source``, as each price is worked out, while
    the block runs; a malformed card is ``source``'s to refuse."""
    global _declared_source
    before, _declared_source = _declared_source, source
    try:
        yield
    finally:
        _declared_source = before

_RATE_GRAMMAR = ("a rate is MODEL=in,hit,out, MODEL=in,hit,out,write or "
                 "MODEL=in,hit,out,write,audio (USD per 1M tokens: cache-miss input, cache-hit "
                 "input, output, and optionally cache write; and USD per second of audio)")


def parse_rate_specs(specs: Iterable[str]) -> dict[str, tuple[float, ...]]:
    """``MODEL=in,hit,out[,write[,audio]]`` specs into a rate table; the one
    grammar the ``--rate`` flag, the profile and ``MODEL_RATES_ENV`` share.
    Raises ``ValueError`` naming the bad spec."""
    rates: dict[str, tuple[float, ...]] = {}
    for spec in specs:
        model, sep, numbers = spec.partition("=")
        parts = numbers.split(",")
        if not sep or not model.strip() or len(parts) not in (3, 4, 5):
            raise RefusedValue(f"{_RATE_GRAMMAR}; got {spec!r}")
        try:
            rates[model.strip()] = tuple(float(part) for part in parts)
        except ValueError as exc:
            raise RefusedValue(f"{_RATE_GRAMMAR}; got {spec!r}: {exc}") from exc
    return rates


def declared_model_rates() -> dict[str, tuple[float, ...]]:
    """The operator's declared rate card, read from where :func:`declared_by` says as it is
    asked; empty where nothing is declared."""
    return dict(_declared_source())


def price_call(
    rates: tuple[float, ...],
    cache_miss_tokens: float,
    cache_hit_tokens: float,
    output_tokens: float,
    cache_write_tokens: float = 0.0,
) -> float:
    """USD for one call given its (cache-miss input, cache-hit input, output[, cache
    write]) rates (USD per 1M tokens, ``resolve_model_rates``'s value shape) and token
    counts. ``cache_miss_tokens`` are the prompt tokens neither read from nor written to
    the cache; a rate without a cache write bills the written ones at the input rate.
    The one formula every caller — the post-hoc rollup and a pre-spend estimate alike —
    prices a call with."""
    r_in, r_hit, r_out = rates[:3]
    r_write = rates[3] if len(rates) > 3 else r_in
    return (
        cache_miss_tokens / 1e6 * r_in
        + cache_hit_tokens / 1e6 * r_hit
        + cache_write_tokens / 1e6 * r_write
        + output_tokens / 1e6 * r_out
    )


def logged_tokens(row: Mapping[str, Any]) -> tuple[int, int, int, int]:
    """A logged call's prompt tokens as the rate table prices them — cache miss,
    cache hit, cache write — and its output tokens. The written tokens are a
    share of the prompt the cache did not serve. The reasoning is counted once
    among the output tokens: a provider that counts it apart from them states
    a total that holds it beside them, and it is added."""
    prompt = int(row.get("input_tokens") or 0)
    hit = int(row.get("cache_hit_tokens") or 0)
    write = min(int(row.get("cache_write_tokens") or 0), max(0, prompt - hit))
    output = int(row.get("output_tokens") or 0)
    reasoning, total = row.get("reasoning_tokens"), row.get("total_tokens")
    if count_of(reasoning) and reasoning and count_of(total) \
            and total == prompt + output + reasoning:
        output += reasoning
    return max(0, prompt - hit - write), hit, write, output


def table_usd(row: Mapping[str, Any], rates: tuple[float, ...]) -> float:
    """What the rate table bills a logged call: its tokens, and its
    ``audio_seconds`` at the rate's audio figure, where it has one."""
    miss, hit, write, out = logged_tokens(row)
    audio = row.get("audio_seconds")
    heard = (float(audio) * rates[4] if len(rates) > 4 and isinstance(audio, (int, float))
             and not isinstance(audio, bool) else 0.0)
    return price_call(rates, miss, hit, out, write) + heard


#: Where a billed figure came from: the provider's own charge for the call, or
#: the call's tokens at the rate table's rate.
BILLED_FROM_CHARGE = "provider_charge"
BILLED_FROM_TABLE = "rate_table"


def stated_charge(row: Mapping[str, Any], rates: tuple[float, ...] | None) -> float | None:
    """The charge a logged call's provider stated for it, where it stands as
    the call's bill: a non-negative number. A charge of nothing for a call the
    rate table bills above nothing is no statement of what it cost, and the
    table bills it."""
    charge = row.get("charge_usd")
    if isinstance(charge, bool) or not isinstance(charge, (int, float)) or not charge >= 0:
        return None
    if charge == 0 and rates is not None and table_usd(row, rates) > 0:
        return None
    return float(charge)


def billed_usd(row: Mapping[str, Any], rates: tuple[float, ...] | None) -> tuple[float, str]:
    """What a logged call billed, and where the figure came from: the charge
    the provider stated for it where it stands (:func:`stated_charge`), and
    the rate table's figure otherwise. ``rates`` may be None only for a call
    whose charge stands."""
    charge = stated_charge(row, rates)
    if charge is not None:
        return charge, BILLED_FROM_CHARGE
    if rates is None:
        raise ValueError("a call without a provider charge is billed from the rate table")
    return table_usd(row, rates), BILLED_FROM_TABLE


def abandoned_usd(row: Mapping[str, Any], rates: tuple[float, ...]) -> float:
    """What a logged call's attempts abandoned on a timeout billed: each was
    sent, and billed server-side, with the whole prompt and its reply
    discarded, so each bills the prompt at the input rate. No charge covers
    them."""
    timeouts = row.get("network_timeout_attempts")
    if not isinstance(timeouts, int) or isinstance(timeouts, bool) or timeouts <= 0:
        return 0.0
    return timeouts * int(row.get("input_tokens") or 0) / 1e6 * rates[0]


#: The fields a call's row holds where its provider reported its usage. A
#: row's record drops every field it has no value for, so a row holding none
#: of them is a call whose usage nobody reported.
USAGE_FIELDS = ("input_tokens", "output_tokens", "total_tokens",
                 "cache_hit_tokens", "cache_miss_tokens", "audio_seconds")


def reports_usage(row: Mapping[str, Any]) -> bool:
    """Whether a logged call's row holds any of :data:`USAGE_FIELDS`: a row
    holding none is a call whose usage nobody reported, such as one that got
    no response."""
    return any(row.get(key) is not None for key in USAGE_FIELDS)


def call_usd(row: Mapping[str, Any], rates: tuple[float, ...] | None) -> float | None:
    """What a logged call billed in all, as ``cost`` bills it: its
    :func:`billed_usd` and its attempts abandoned on a timeout. A call that
    reported no usage billed the charge it states, and nothing where it
    states none: its abandoned attempts sent a prompt no count measures.
    None where a call that reported usage needs a rate and ``rates`` is
    None: it states no charge that stands, or it abandoned attempts."""
    charge = stated_charge(row, None)
    if not reports_usage(row):
        return charge if charge is not None else 0.0
    timed_out = row.get("network_timeout_attempts")
    if rates is None and (charge is None or (isinstance(timed_out, int) and timed_out > 0)):
        return None
    return billed_usd(row, rates)[0] + (abandoned_usd(row, rates) if rates is not None else 0.0)


class UnpricedModelError(RefusedValue):
    """A model appears in a call log or estimate with no rate in an override, the
    operator's declared rate card or ``BUILTIN_MODEL_RATES``. No fallback rate exists:
    pricing an unknown model at another model's rate would silently mis-price it, so
    the caller is refused and must price it explicitly (``--rate
    model=in,hit,out[,write]`` on ``cost``, or an ``overrides`` entry) rather than have
    a number invented for it."""


def unpriced(model: str) -> UnpricedModelError:
    """The refusal of a model no rate prices: what is missing, and the remedies that exist on
    the command line, in the order an operator reaches for them."""
    return UnpricedModelError(
        f"no rate for model {model!r}",
        f". Declare it in your profile's [rates] table (\"{model}\" = [in, hit, out] or [in, hit, "
        f"out, write], USD per 1M tokens), or set {MODEL_RATES_ENV}=\"{model}=in,hit,out\"")


#: What a client library such as LiteLLM puts before the name of a model it calls through
#: OpenRouter: ``openrouter/deepseek/deepseek-v4.1-flash`` is OpenRouter's
#: ``deepseek/deepseek-v4.1-flash``.
OPENROUTER_PREFIX = "openrouter/"


def rate_key(model: str, rates: Collection[str]) -> str:
    """The name ``rates`` prices ``model`` under: the name itself where a rate is listed under it,
    and otherwise, for a name with :data:`OPENROUTER_PREFIX`, OpenRouter's name for the model
    where a rate is listed under that. Any other name is returned as it is, and has no rate."""
    if model in rates or not model.startswith(OPENROUTER_PREFIX):
        return model
    routed = model.removeprefix(OPENROUTER_PREFIX)
    return routed if routed in rates else model


def rate_for_model(model: str) -> tuple[str, tuple[float, ...]]:
    """``(priced_from, rate)`` for a single model at ``resolve_model_rates``'s
    plain (no-override) precedence — the exact pair every post-hoc actual-cost
    reader prices a completion with — under the name the table lists it by
    (:func:`rate_key`). One home, never a private copy per caller:
    two copies is a promise to keep them byte-identical by hand, which is
    exactly the drift this module's own docstring exists to prevent (and what
    the duplicate-implementation gate catches).

    Raises ``UnpricedModelError`` when no rate prices ``model`` — see that class."""
    rates = resolve_model_rates()
    listed = rate_key(model, rates)
    if listed not in rates:
        raise unpriced(model)
    priced_from = "declared" if listed in declared_model_rates() else "builtin"
    return priced_from, rates[listed]


def agent_spend(turns: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """The agent's own model calls over ``turns``, as its spans record them
    (`episodes/traces.py`): how many, the models they name, the tokens they
    report, and, where every call names a model the rate table prices and
    reports its tokens, what they cost at that rate, ``usd``; null, with
    ``why``, otherwise. The operator pays for them on its own key: the figure is
    told beside Evenwhen's, and never reserved or billed on a grant. Where no
    span recorded a model call, the count is 0 and nothing else is said:
    nothing was reported."""
    calls = [call for turn in turns if turn.get("sender") == endings.AGENT
             for call in turn.get("model_calls") or ()]
    if not calls:
        return {"model_calls": 0}
    reported = [call for call in calls if call.get("input_tokens") is not None
                and call.get("output_tokens") is not None]
    figures: dict[str, Any] = {
        "model_calls": len(calls),
        "models": sorted({str(call["model"]) for call in calls if call.get("model")}),
        "input_tokens": sum(int(call["input_tokens"]) for call in reported),
        "output_tokens": sum(int(call["output_tokens"]) for call in reported)}
    if any(call.get("cache_hit_tokens") is not None for call in reported):
        figures["cache_hit_tokens"] = sum(int(call.get("cache_hit_tokens") or 0)
                                          for call in reported)
    if len(reported) < len(calls):
        figures["calls_without_tokens"] = len(calls) - len(reported)
    why: list[str] = []
    if len(reported) < len(calls):
        why.append(f"{counted(len(calls) - len(reported), 'model call')} without token counts")
    if any(not call.get("model") for call in calls):
        why.append(f"{counted(sum(1 for call in calls if not call.get('model')), 'model call')} "
                   "without a model name")
    rates: dict[str, tuple[float, ...] | None] = {}
    for model in figures["models"]:
        try:
            rates[model] = rate_for_model(model)[1]
        except UnpricedModelError:
            rates[model] = None
            why.append(f"no rate for {model}")
    if why:
        return {**figures, "usd": None, "why": "; ".join(why)}
    usd = sum(table_usd(call, rates[str(call["model"])]) for call in calls)
    return {**figures, "usd": round(usd, 6), "why": None}


def price_calls(
    calls: float,
    avg_tokens: tuple[float, ...],
    model: str,
    *,
    model_rates: Mapping[str, tuple[float, ...]] | None = None,
    charged: float = 1.0,
) -> dict[str, Any]:
    """The rate resolution and the pricing arithmetic ``price_stage_calls`` rests
    on: ``avg_tokens`` are a call's (cache miss, cache hit, output[, cache write])
    tokens, and ``charged`` scales the table's figure
    (:func:`~evenwhen.estimates.token_priors.charge_ratio`). Never guesses a rate: a model
    ``resolve_model_rates`` prices nowhere raises ``UnpricedModelError`` (no fallback default)
    rather than pricing the estimate at another model's rate."""
    avg_miss, avg_hit, avg_out = avg_tokens[:3]
    avg_write = avg_tokens[3] if len(avg_tokens) > 3 else 0.0
    resolved = resolve_model_rates(overrides=model_rates)
    if model_rates and model in model_rates:
        priced_from = "override"
    elif model in declared_model_rates():
        priced_from = "declared"
    elif model in BUILTIN_MODEL_RATES:
        priced_from = "builtin"
    else:
        raise unpriced(model)
    rates = resolved[model]
    usd = calls * price_call(rates, avg_miss, avg_hit, avg_out, avg_write) * charged
    return {
        "model": model,
        "priced_from": priced_from,
        "calls": round(calls, 1),
        "usd": round(usd, 4),
        "avg_tokens_per_call": {
            "cache_miss": round(avg_miss, 1), "cache_hit": round(avg_hit, 1),
            "cache_write": round(avg_write, 1), "output": avg_out,
        },
        "rate_usd_per_1m_tokens": rate_fields(rates),
    }


def rate_fields(rates: tuple[float, ...]) -> dict[str, float]:
    """A rate as the reports print it, the cache write where the rate has one."""
    return {"input": rates[0], "cache_hit": rates[1], "output": rates[2],
            **({"cache_write": rates[3]} if len(rates) > 3 else {}),
            **({"audio_second": rates[4]} if len(rates) > 4 else {})}
