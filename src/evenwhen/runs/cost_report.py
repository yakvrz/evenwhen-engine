"""Token-usage and estimated-USD cost rollup for a scored run.

Reads the per-call envelopes every stage's call log already holds
(``<run>/call_logs/<stage>.jsonl``: ``stage`` / ``model`` / ``input_tokens`` /
``output_tokens`` and, when the provider reports them, ``cache_hit_tokens`` /
``cache_miss_tokens`` / ``cache_write_tokens`` and ``charge_usd``). A call's USD
figure is the provider's own charge where its log holds one, and its tokens x
rate otherwise; every figure says which (``billed_from``), and each model's
charged calls are set against what the rate table bills the same calls
(``charge_vs_rate_table``), so a wrong rate shows.

A run mixes models across stages (e.g. a cheap model playing the counterpart
and a stronger judge), so each call is priced by its own model's rate, read from the ``model`` field
the provider stamps on every call. Rate precedence: an explicit ``model_rates``
override, then the operator's declared rate card, beats the curated
``BUILTIN_MODEL_RATES`` table. The default models (``google/gemini-3.8-flash``
and ``openai/gpt-6-luna``) always clear the curated tier, so an ordinary run's
internal cost check (:mod:`evenwhen.jobs.grant_gate`) never needs a rate stated. A call log that
carries a model no rate prices, billed from the rate table,
raises ``UnpricedModelError`` naming it, rather than pricing it at another
model's rate or at a guess. Every published rate names where it came from
(``model_rate_provenance``) so the figure is never silently wrong.

Some providers serve repeated prompt prefixes from a cache at a steep discount,
and some bill the prompt tokens they write to it above the input rate, so when a
call log carries the cache split, input is priced as cache-miss + cache-hit +
cache-write. This stage makes no model calls.

The figures and what they mean are in ``runs/cost_figures.py``.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from evenwhen.core import contracts
from evenwhen.core.contracts import NO_REASONING, STATUS_ERROR, UNITEMIZED_CALL_RECORD_SCHEMA
from evenwhen.core.data import read_jsonl

# The rate table and pricing arithmetic live in core: the pre-spend estimate and this
# rollup both price with them.
from evenwhen.core.model_rates import (
    BILLED_FROM_CHARGE,
    USAGE_FIELDS,
    UnpricedModelError,
    abandoned_usd,
    agent_spend,
    billed_usd,
    declared_model_rates,
    rate_fields,
    reports_usage,
    resolve_model_rates,
    stated_charge,
    table_usd,
)
from evenwhen.runs import artifacts as run_artifacts
from evenwhen.runs.call_health import (
    discover_call_records,
    discover_replaced_records,
)
from evenwhen.runs.cost_figures import (
    AGENT_SIDE_STAGES,
    METERING_MEASURED,
    METERING_UNMETERED,
    REPLACED_PASS_SUFFIX,
    CostReport,
    StageCost,
)
from evenwhen.runs.evidence import status_of

_live_stage_name = contracts.live_stage_name

# Where each model's rate came from, for every model seen — never only the
# exceptions, so a run priced entirely from the curated table still names the origin
# of its rates. Mirrors ``core.model_rates.resolve_model_rates``' precedence.
RATE_OVERRIDE = "override"
RATE_BUILTIN = "builtin"


def _needs_rate(row: Mapping[str, Any]) -> bool:
    """Whether a call-log row is billed, in whole or part, from the rate table:
    it reported usage and holds no charge of the provider's, or it carries
    abandoned attempts, which no charge covers."""
    if not reports_usage(row):
        return False
    timeouts = row.get("network_timeout_attempts")
    return stated_charge(row, None) is None or (isinstance(timeouts, int) and timeouts > 0)


def _require_pricing_usage(row: Mapping[str, Any]) -> None:
    """Reported usage must carry the split the rate card prices.

    A total alone cannot distinguish differently priced input and output.
    Validate each row, since a metered sibling cannot supply its missing
    counts. No usage at all stays explicitly unmetered, and a row that
    reports the seconds of audio it carried and no tokens, a call of the
    transcriber or a live session of the counterpart's, is priced by its
    seconds.
    """
    if not any(row.get(key) is not None for key in USAGE_FIELDS if key != "audio_seconds"):
        return
    has_cache = any(row.get(key) is not None for key in ("cache_hit_tokens", "cache_miss_tokens"))
    required = (("cache_hit_tokens", "cache_miss_tokens", "output_tokens") if has_cache
                else ("input_tokens", "output_tokens"))
    missing = [key for key in required if row.get(key) is None]
    if missing:
        raise ValueError(
            f"can't price reported usage for stage {row.get('stage')!r}, unit "
            f"{row.get('unit_id')!r}: missing {', '.join(missing)} "
            f"(total_tokens={row.get('total_tokens')!r}). Keep the provider's input/output and "
            "cache split in the call log: unknown counts aren't zero"
        )



# A high-cost stage whose prompt cache-hit fraction sits below this is leaving money on
# the table: stable prompt content is outside the cached prefix (e.g. trailing format text
# stranded after the variable episode text). The recoverable estimate prices closing that gap.
_CACHE_EFFICIENCY_TARGET = 0.9


def _effective_rate(usd_component: float, tokens: int) -> float:
    """The stage's own token-weighted average rate for one token class (miss or hit),
    derived from what was actually billed rather than looked up by ``stage.model`` — the
    only way to get a correct rate for a stage whose calls used more than one model
    (``stage.model`` then reads ``"mixed"``, and a rate-table lookup on it would price
    the recoverable estimate at the wrong model's rate). Nothing billed, none."""
    return usd_component / tokens * 1e6 if tokens else 0.0


def _optimization(stages: tuple[StageCost, ...],
                  per_id_usd: dict[str, dict[str, float]]) -> dict[str, Any]:
    """The raw per-stage numbers made into a decision: where the money goes, which stages
    have low prompt-cache efficiency, and an upper-bound estimate of the USD recoverable by
    raising each stage's cache-hit fraction to the target (realizable only for stable
    content currently outside the cached prefix — a reorder, not a free lunch).
    An unmetered stage has no tokens and no cache to raise, and its USD reads
    ``UNKNOWN`` everywhere else; a row for it here would print the $0.0000 the
    report refuses to print, so it is left out."""
    stages = tuple(s for s in stages if s.metering != METERING_UNMETERED
                   and not s.stage.endswith(REPLACED_PASS_SUFFIX))
    total = sum(s.usd for s in stages) or 1.0
    by_stage: list[dict[str, Any]] = []
    recoverable_total = 0.0
    for s in sorted(stages, key=lambda x: -x.usd):
        r_in = _effective_rate(s.miss_usd, s.cache_miss_tokens)
        r_hit = _effective_rate(s.hit_usd, s.cache_hit_tokens)
        recoverable = 0.0
        if s.cache_hit_fraction < _CACHE_EFFICIENCY_TARGET and s.input_tokens:
            extra_hit_tokens = (_CACHE_EFFICIENCY_TARGET - s.cache_hit_fraction) * s.input_tokens
            recoverable = extra_hit_tokens / 1e6 * (r_in - r_hit)
        recoverable_total += recoverable
        by_stage.append({
            "stage": s.stage,
            "usd": round(s.usd, 4),
            "cost_share": round(s.usd / total, 4),
            "cache_hit_fraction": round(s.cache_hit_fraction, 4),
            "recoverable_usd_at_target_cache": round(recoverable, 4),
            # The lever fires on a stage that is both expensive and cache-inefficient.
            "low_cache_efficiency": bool(
                s.cache_hit_fraction < _CACHE_EFFICIENCY_TARGET and s.usd / total >= 0.1
            ),
        })
    dominant = by_stage[0]["stage"] if by_stage else None
    top_ids: list[dict[str, Any]] = []
    if dominant and per_id_usd.get(dominant):
        top_ids = [
            {"id": leading, "usd": round(u, 4)}
            for leading, u in sorted(per_id_usd[dominant].items(), key=lambda kv: -kv[1])[:8]
        ]
    return {
        "dominant_stage": dominant,
        "target_cache_hit_fraction": _CACHE_EFFICIENCY_TARGET,
        "recoverable_usd_estimate": round(recoverable_total, 4),
        "by_stage": by_stage,
        # The most expensive call-log ids in the dominant stage, by the leading
        # segment of each row's unit id.
        "top_ids_in_dominant_stage": top_ids,
    }


def _rate_provenance(
    rate_table: Mapping[str, Any],
    overrides: Mapping[str, Any] | None,
) -> dict[str, str]:
    """Where each published rate came from, by ``resolve_model_rates``' own
    precedence. Every model, never only the exceptions: a run priced entirely
    from the curated table would publish an empty list of exceptions, which reads
    as "nothing to report" and means "nothing was reported".

    Keyed over the rate table the report publishes — the same set the
    per-model rate line prints — so no rate is shown without its provenance and
    no provenance is asserted for a rate nobody shows. A model seen only in
    calls billed at their provider's charge has no rate, and no provenance.
    """
    return {model: RATE_OVERRIDE if model in (overrides or {}) else RATE_BUILTIN
            for model in sorted(m for m in rate_table if m)}


def _has_lineage(run_dir: Path) -> bool:
    """Whether this directory carries a run's lineage, which is what makes
    the call logs under it one run's rather than whatever is there."""
    return (run_dir / run_artifacts.LINEAGE).is_file()

#: The rate of a row that names no priced model: every row the rate table
#: bills names a priced model, and any other is billed at its provider's
#: charge or not at all.
_NO_RATE = (0.0, 0.0, 0.0)


def _call_records(run_dir: str | Path, replaced: bool
                  ) -> tuple[dict[str, list[dict[str, Any]]], dict[str, list[dict[str, Any]]]]:
    """The call-log rows under ``run_dir`` by stage, with ``replaced`` the passes a
    forced run replaced beside them, and the stages among them that are priced, each
    of whose rows carries the usage split the rate card prices."""
    grouped = discover_call_records(run_dir)
    # A replaced pass's calls were billed too: priced beside the live stages
    # under a name that says what they are, so a run directory's spend is all
    # it was billed, every pass a forced run replaced included.
    for stage, rows in (discover_replaced_records(run_dir) if replaced else {}).items():
        grouped.setdefault(f"{stage}{REPLACED_PASS_SUFFIX}", []).extend(rows)
    priced = {stage: rows for stage, rows in grouped.items()
              if _live_stage_name(stage) not in AGENT_SIDE_STAGES}
    for rows in priced.values():
        for row in rows:
            _require_pricing_usage(row)
    return grouped, priced


def _rate_table(priced: Mapping[str, list[dict[str, Any]]],
                model_rates: dict[str, tuple[float, ...]] | None
                ) -> tuple[dict[str, tuple[float, ...]], dict[str, tuple[float, ...]]]:
    """The overrides and the whole rate table the priced rows are billed at.
    Raises ``UnpricedModelError`` where a row billed from the rate table names
    a model no rate prices, or names none."""
    # A model needs a rate only where a call of it is billed from the rate
    # table: one that reported usage and holds no charge of the provider's, or
    # whose abandoned attempts are billed. A row carrying no usage field is
    # unmetered, and there is nothing to price on it — so a label such a row
    # carries is never demanded a rate, and never stops a cost report or a
    # grant reconciliation. The agent's turns are never priced.
    tabled_models = {
        row["model"] for rows in priced.values() for row in rows
        if row.get("model") and _needs_rate(row)
    }
    # Rate precedence: explicit overrides > the curated builtin table. The
    # overrides are the operator's declared rate card and, over it, the rates the
    # caller passes.
    overrides = {**declared_model_rates(), **(model_rates or {})}
    rate_table = resolve_model_rates(overrides=model_rates)
    # A model billed from the rate table that no rate prices, or a row so
    # billed that names no model, refuses: nothing is priced at another
    # model's rate. A run priced entirely by the provider's charges and the
    # curated table never demands a rate.
    unpriced_models = tabled_models - set(rate_table)
    has_modelless_row = any(
        not row.get("model") and _needs_rate(row) for rows in priced.values() for row in rows
    )
    if unpriced_models or has_modelless_row:
        named = ", ".join(
            sorted(unpriced_models) + (["<missing model field>"] if has_modelless_row else [])
        )
        raise UnpricedModelError(
            f"no rate for {named}",
            ": pass cost --rate MODEL=in,hit,out for it, or declare it in the profile's [rates]")
    return overrides, rate_table


@dataclass
class _RunTally:
    """What the stages' calls add up to across the run, beside each stage's own figures."""
    has_cache_split: bool = False
    # Per model: calls holding the provider's charge, the charge, and the rate
    # table's figure for the same calls.
    charge_check: dict[str, list[float]] = field(default_factory=dict)
    # USD within a stage per leading segment of the unit_id — a judge call's id, or a
    # episode's — so the cost of each is attributable.
    per_id_usd: dict[str, dict[str, float]] = field(default_factory=dict)
    # per-pricing-class token intensity, the self-updating projection
    # prior's raw material — [miss, hit, out, calls] sums, averaged at emit.
    intensity_sums: dict[str, list[float]] = field(default_factory=dict)
    # The versions of the prompt text each class's calls were asked in, so a
    # prior can tell a reply measured under the text it prices from one
    # measured under another.
    asked_in: dict[str, set[str]] = field(default_factory=dict)
    # The efforts each class's calls were asked to reason at, so a prior can tell
    # a reply that carries reasoning from one that does not. A call that names
    # no effort was made without reasoning.
    reasoned_at: dict[str, set[str]] = field(default_factory=dict)


@dataclass
class _StageTally:
    """One stage's figures as its rows are added up."""
    calls: int = 0
    hit: int = 0
    miss: int = 0
    out: int = 0
    abandoned: int = 0
    errored: int = 0
    charged_calls: int = 0
    tabled_calls: int = 0
    unitemized_calls: int = 0
    charged_usd: float = 0.0
    tabled_usd: float = 0.0
    unitemized_usd: float = 0.0
    reasoning: int | None = None
    usd: float = 0.0
    miss_usd: float = 0.0
    hit_usd: float = 0.0
    abandoned_usd: float = 0.0
    latency_ms: float = 0.0
    models: set[str] = field(default_factory=set)
    any_usage_seen: bool = False


def _stage_cost(stage: str, rows: Iterable[dict[str, Any]], client_side: bool,
                rate_table: Mapping[str, tuple[float, ...]], run: _RunTally) -> StageCost:
    """What one stage's rows billed; a client-side stage's rows are counted, never priced."""
    tally = _StageTally()
    for row in rows:
        tally.calls += 1
        if status_of(row) == STATUS_ERROR:
            tally.errored += 1
        lat = row.get("latency_ms")
        if isinstance(lat, (int, float)):
            tally.latency_ms += lat
        model = row.get("model") or None
        if model:
            tally.models.add(model)
        if client_side:
            continue
        _bill_row(tally, run, stage, row, model, rate_table)
    models = tally.models
    stage_model = (
        next(iter(models)) if len(models) == 1 else ("mixed" if len(models) > 1 else None)
    )
    # ``unmetered``: at least one non-errored call, and not one call (errored or not)
    # ever reported a usage field. All-errored stages stay ``measured`` (calls ==
    # errored) — that $0.00 is already named and explained via error_calls.
    metering = (METERING_UNMETERED
                if client_side or (tally.calls > tally.errored and not tally.any_usage_seen)
                else METERING_MEASURED)
    return StageCost(
        stage=stage,
        model=stage_model,
        calls=tally.calls,
        input_tokens=tally.hit + tally.miss,
        cache_hit_tokens=tally.hit,
        cache_miss_tokens=tally.miss,
        output_tokens=tally.out,
        usd=tally.usd,
        compute_seconds=tally.latency_ms / 1000.0,
        evenwhen_side=not client_side,
        abandoned_input_tokens=tally.abandoned,
        abandoned_usd=tally.abandoned_usd,
        error_calls=tally.errored,
        miss_usd=tally.miss_usd,
        hit_usd=tally.hit_usd,
        metering=metering,
        reasoning_tokens=tally.reasoning,
        charged_calls=tally.charged_calls,
        charged_usd=tally.charged_usd,
        tabled_calls=tally.tabled_calls,
        tabled_usd=tally.tabled_usd,
        unitemized_calls=tally.unitemized_calls,
        unitemized_usd=tally.unitemized_usd,
    )


def _bill_row(tally: _StageTally, run: _RunTally, stage: str, row: dict[str, Any],
              model: str | None, rate_table: Mapping[str, tuple[float, ...]]) -> None:
    """Add one priced row to its stage's figures and the run's."""
    # A row stating its provider's charge reported what it cost, with
    # or without its tokens, and is billed at the charge.
    billed = reports_usage(row) or stated_charge(row, None) is not None
    if billed:
        tally.any_usage_seen = True
    rate = rate_table.get(model, _NO_RATE) if model else _NO_RATE
    r_in, r_hit = rate[:2]
    row_out = row.get("output_tokens") or 0
    row_hit, row_miss = row.get("cache_hit_tokens"), row.get("cache_miss_tokens")
    if row_hit is not None or row_miss is not None:
        run.has_cache_split = True
        this_hit, this_miss = row_hit or 0, row_miss or 0
    else:
        this_hit, this_miss = 0, row.get("input_tokens") or 0
    tally.hit += this_hit
    tally.miss += this_miss
    tally.out += row_out
    this_miss_usd = this_miss / 1e6 * r_in
    this_hit_usd = this_hit / 1e6 * r_hit
    as_logged = {**row, "input_tokens": this_hit + this_miss,
                 "cache_hit_tokens": this_hit}
    row_usd = 0.0
    if billed:
        row_usd, source = billed_usd(as_logged, rate)
        if source == BILLED_FROM_CHARGE:
            this_miss_usd, this_hit_usd = _count_charge(
                tally, run, row, as_logged, model, rate, rate_table, row_usd,
                (this_miss_usd, this_hit_usd))
        else:
            tally.tabled_calls += 1
            tally.tabled_usd += row_usd
    tally.miss_usd += this_miss_usd
    tally.hit_usd += this_hit_usd
    # Timed-out attempts are billed: a call whose earlier attempts timed out re-sent
    # its whole prompt each time — a timed-out request is billed server-side even
    # though its response was discarded; a 408 or 504 is a timeout. Retries caused
    # by any other retryable 5xx (500/502/503) are not billed: such a 5xx usually
    # means the server rejected the request before doing the work. Only the
    # timeout-abandoned attempts are the true double-spend, so
    # ``network_timeout_attempts`` are billed (not ``network_attempts - 1``), each
    # the full prompt, all miss, no output, from the rate table: no charge covers
    # them.
    abandoned_here = abandoned_usd(as_logged, rate)
    if abandoned_here:
        abandoned_tokens = row["network_timeout_attempts"] * (this_hit + this_miss)
        tally.abandoned += abandoned_tokens
        tally.miss += abandoned_tokens
        tally.miss_usd += abandoned_here
        tally.abandoned_usd += abandoned_here
        tally.tabled_usd += abandoned_here
        row_usd += abandoned_here
    tally.usd += row_usd
    _count_intensity(run, stage, row, this_miss, this_hit, row_out)
    if isinstance(row.get("reasoning_tokens"), int):
        tally.reasoning = (tally.reasoning or 0) + row["reasoning_tokens"]
    _attribute(run, stage, row.get("unit_id"), row_usd)


def _count_charge(tally: _StageTally, run: _RunTally, row: dict[str, Any],
                  as_logged: dict[str, Any], model: str | None, rate: tuple[float, ...],
                  rate_table: Mapping[str, tuple[float, ...]], row_usd: float,
                  shares: tuple[float, float]) -> tuple[float, float]:
    """Count a row billed at its provider's charge, and return its input's miss and hit
    USD as parts of that charge."""
    this_miss_usd, this_hit_usd = shares
    tally.charged_calls += 1
    tally.charged_usd += row_usd
    unitemized = row.get("schema") == UNITEMIZED_CALL_RECORD_SCHEMA
    if unitemized:
        tally.unitemized_calls += 1
        tally.unitemized_usd += row_usd
    # The input's share of the bill, at the share of the table's
    # figure the provider charged, so the parts stay parts of it.
    tabled = table_usd(as_logged, rate)
    this_miss_usd, this_hit_usd = (
        (this_miss_usd * row_usd / tabled, this_hit_usd * row_usd / tabled)
        if tabled else (0.0, 0.0))
    # A unitemized charge says nothing of the rate: it may
    # hold the upstream's cost twice.
    if model in rate_table and not unitemized and reports_usage(row):
        check = run.charge_check.setdefault(model, [0, 0.0, 0.0])
        check[0] += 1
        check[1] += row_usd
        check[2] += table_usd(as_logged, rate_table[model])
    return this_miss_usd, this_hit_usd


def _count_intensity(run: _RunTally, stage: str, row: dict[str, Any],
                     this_miss: int, this_hit: int, row_out: int) -> None:
    """Add a row's tokens to its pricing class's intensity. A replaced pass's tokens
    are a fair prior for the live stage's calls — the same stage over the same
    package. A call that got no response reported no tokens, and says nothing of what
    a call spends."""
    if status_of(row) == STATUS_ERROR:
        return
    acc = run.intensity_sums.setdefault(_live_stage_name(stage), [0.0, 0.0, 0.0, 0.0])
    acc[0] += this_miss
    acc[1] += this_hit
    acc[2] += row_out
    acc[3] += 1
    if row.get("template_version"):
        run.asked_in.setdefault(_live_stage_name(stage), set()).add(
            str(row["template_version"]))
    run.reasoned_at.setdefault(_live_stage_name(stage), set()).add(
        str(row.get("reasoning_effort") or NO_REASONING))


def _attribute(run: _RunTally, stage: str, unit_id: Any, row_usd: float) -> None:
    """Add a row's USD to the leading segment of its unit id."""
    if isinstance(unit_id, str) and ":" in unit_id:
        # discover_call_records prefixes "{path}:"; the row's own id follows the
        # ".jsonl:" path boundary, and its first segment is what the cost is
        # attributed to (the raw id's, when there is no prefix).
        tail = unit_id.split(".jsonl:", 1)[-1]
        leading = tail.split(":", 1)[0]
        run.per_id_usd.setdefault(stage, {})[leading] = (
            run.per_id_usd.setdefault(stage, {}).get(leading, 0.0) + row_usd
        )


def _token_intensity(run: _RunTally) -> dict[str, Any]:
    """Each pricing class's calls and mean tokens a call, as the builtin survey reads them."""
    return {
        cls: {
            "calls": int(acc[3]),
            "avg_tokens_per_call": {
                "cache_miss": round(acc[0] / acc[3], 1),
                "cache_hit": round(acc[1] / acc[3], 1),
                "output": round(acc[2] / acc[3], 1),
            },
            "template_versions": sorted(run.asked_in.get(cls, ())),
            "reasoning_efforts": sorted(run.reasoned_at.get(cls, ())),
        }
        for cls, acc in sorted(run.intensity_sums.items())
        if acc[3] > 0
    }


def analyze_cost(
    run_dir: str | Path,
    *,
    model_rates: dict[str, tuple[float, ...]] | None = None,
    replaced: bool = True,
) -> CostReport:
    """What the call logs under ``run_dir`` billed, stage by stage; with
    ``replaced``, the passes a forced run replaced beside them."""
    grouped, priced = _call_records(run_dir, replaced)
    overrides, rate_table = _rate_table(priced, model_rates)
    run = _RunTally()
    stages_tuple = tuple(_stage_cost(stage, grouped[stage], stage not in priced, rate_table, run)
                         for stage in sorted(grouped))
    played = Path(run_dir) / run_artifacts.EPISODES
    spent = agent_spend(turn for row in (read_jsonl(played) if played.is_file() else ())
                        for turn in row.get("turns") or ())
    return CostReport(
        stages=stages_tuple,
        token_intensity=_token_intensity(run),
        model_rates={m: rate_fields(v) for m, v in sorted(rate_table.items())},
        has_cache_split=run.has_cache_split,
        optimization=_optimization(stages_tuple, run.per_id_usd),
        rate_provenance=_rate_provenance(rate_table, overrides),
        has_lineage=_has_lineage(Path(run_dir)),
        charge_vs_rate_table={
            model: {"calls": int(calls), "charged_usd": round(charged, 6),
                    "rate_table_usd": round(tabled, 6),
                    "ratio": round(charged / tabled, 4) if tabled else None}
            for model, (calls, charged, tabled) in sorted(run.charge_check.items())},
        agent_model_calls=spent,
    )
