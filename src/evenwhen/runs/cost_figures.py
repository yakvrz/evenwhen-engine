"""A run's cost figures: each stage's and the run's, as ``costs.json`` stores them.

What the report says beyond the figures, because each of these changes what a
figure means without changing the figure.

* ``payer`` splits Evenwhen's own calls from the agent's. Evenwhen's are metered:
  counted tokens at the rate the provider bills. The agent's turns run on the
  operator's infrastructure and their log reports no usage: they are counted
  and unmetered. The agent's own model calls, as its spans record them on the
  run's conversations, are priced at the rate table in ``agent_model_calls``
  (:func:`~evenwhen.core.model_rates.agent_spend`), and ``run_usd`` is the run's
  whole model cost, ours and the agent's, where both are known.
* ``error_calls``, per stage and in the total. Attempts that returned no usable
  envelope carry no token fields, so they price at $0.00; folded into ``calls``
  they vanish. Zero is what the logs support, not a claim that the call was free.
* ``abandoned_usd`` beside ``abandoned_input_tokens``, and both rendered —
  timeout-abandoned prompts are summed into the stage and run totals, so the
  markdown names them.
* ``unitemized_charge`` beside ``billed_from``: the provider's charge on
  calls whose records state it unitemized (``UNITEMIZED_CALL_RECORD_SCHEMA``),
  counted as recorded, at most twice what those calls billed, and set against
  no rate in ``charge_vs_rate_table``.
* ``model_rate_provenance`` over every model, never two lists naming only the
  exceptions: those are empty on a well-priced run and so say nothing
  about where any of its rates came from.
* ``metering`` (``measured``/``unmetered``) on every ``StageCost``, with ``usd``
  rendering ``null`` rather than ``0.0`` wherever it reads ``unmetered`` — in
  each stage row, in ``total``/``payer``, and in the top-level
  ``unmetered_stages`` list naming which of ours they are. A call whose
  provider never reported usage is indistinguishable from a genuine zero once
  both read ``$0.0000``. A genuine zero (the token fields present, valued 0)
  still renders ``0.0``.
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from evenwhen.core import contracts
from evenwhen.core.model_rates import BILLED_FROM_CHARGE, BILLED_FROM_TABLE
from evenwhen.runs import artifacts as run_artifacts

COST_REPORT_SCHEMA = contracts.COST_REPORT_SCHEMA
COST_JSON_FILENAME = run_artifacts.COSTS
COST_MARKDOWN_FILENAME = run_artifacts.COSTS_RENDERED

# The payer boundary. The agent runs on the operator's own infrastructure, so
# its turns are the operator's spend — reported for transparency, never ours.
# Every other stage (the counterpart's model, the judge, and any stage added
# later) is evenwhen-side by default: the boundary declares the agent's side,
# not our side, because a new stage silently attributed to the operator would hide real
# spend of ours — over-attribution to ourselves is the honest failure mode. This
# module only measures.
AGENT_SIDE_STAGES = frozenset({contracts.AGENT_STAGE})
#: A priced stage from a replaced pass (one that paid and was then replaced,
#: its call logs carried out beside the run) carries this suffix on its stage
#: name: the money is real and counted on the run's side, the calls are not the
#: scored run's and enter no health, completeness or cache-recovery figure.
REPLACED_PASS_SUFFIX = contracts.REPLACED_PASS_SUFFIX

# How each payer side's figure stands: ours is tokens we counted at the rate we are
# billed, our own bill recomputed; the agent's side is counted and never priced.
BASIS_METERED = "metered"

# Whether a stage's token usage was ever captured at all — an axis ``BASIS_*`` does not
# speak to (``BASIS_*`` says who a metered dollar figure is a bill for; this says
# whether there is a dollar figure to trust in the first place). A call-log row
# carries no token fields when its provider never reported usage, which renders
# indistinguishably from a call that genuinely used zero tokens once both read
# "$0.0000".
# ``unmetered`` is a stage that made at least one non-errored call and got no usage field
# back on any of them; a genuine zero (the field present, valued 0) stays ``measured``.
METERING_MEASURED = "measured"
METERING_UNMETERED = "unmetered"


@dataclass(frozen=True)
class StageCost:
    stage: str
    calls: int
    input_tokens: int
    cache_hit_tokens: int
    cache_miss_tokens: int
    output_tokens: int
    usd: float
    model: str | None = None
    # Summed per-call latency for this stage (serial-equivalent compute time, not
    # wall-clock: calls run concurrently, so wall-clock ≈ compute_seconds / parallelism).
    compute_seconds: float = 0.0
    # evenwhen-side spend (True) vs operator-key spend (False); see AGENT_SIDE_STAGES.
    evenwhen_side: bool = True
    # Input tokens billed by abandoned-on-timeout network retries: a call whose earlier
    # attempts timed out re-sent its whole prompt each time — a timed-out request is billed
    # server-side even though its response was discarded. Retries caused by retryable 5xx
    # are not counted here: a 5xx typically means the server rejected the request before
    # doing the work, so it did not bill.
    # Only ``network_timeout_attempts`` drives this, not ``network_attempts - 1``. Those attempts
    # make no call-log row of their own, so their spend would be invisible; it is billed here (all
    # miss, no output) and reported so the retry waste is auditable. Already folded into
    # ``input_tokens``/``cache_miss_tokens``/``usd``.
    abandoned_input_tokens: int = 0
    # The USD component of ``usd`` those abandoned tokens carry, at each row's own
    # miss rate. Kept exactly rather than re-derived at render time from a stage average,
    # because the whole point of rendering it is to say which dollars are retry waste.
    abandoned_usd: float = 0.0
    # Attempts that returned no usable completion envelope (``status: "error"``). They
    # carry no token fields, so they price at $0.00 and vanish into the ``calls`` count.
    # A call that reached the upstream provider before the local end dropped the
    # connection was billed to somebody and is reported here as free; this module cannot
    # tell that call from one that never reached the provider, so it counts them and
    # says so instead of pricing a guess.
    error_calls: int = 0
    # The miss-token and hit-token USD components of ``usd`` (output excluded), summed at each
    # row's own per-model rate, and for a row billed at its provider's charge, at the share of
    # the table's figure it was charged, so they stay parts of what the row billed. A stage
    # mixing models (a run judged again under another judge model logs both models' calls
    # under the one judge stage) has no single rate —
    # dividing these by cache_miss_tokens/cache_hit_tokens gives the stage's true
    # token-weighted average rate, which ``_optimization`` needs to price a
    # cache-efficiency fix correctly (see its docstring).
    miss_usd: float = 0.0
    hit_usd: float = 0.0
    # ``measured`` unless this stage made at least one non-errored call and none of its
    # calls (errored or not) ever reported a usage field — see ``METERING_*`` above. The
    # arithmetic ``usd`` still carries 0.0 then (every internal consumer of
    # ``.usd`` — grant reconciliation, the spend gate — keeps summing real numbers,
    # unaffected); only the rendered figure (``to_dict``/``to_markdown``) shows that
    # 0.0 as an explicit unknown, because 0.0 there is a silent, indistinguishable lie.
    metering: str = METERING_MEASURED
    # The share of ``output_tokens`` spent reasoning, summed over the calls whose
    # provider reported it; None where none did.
    reasoning_tokens: int | None = None
    # Where ``usd`` came from: the calls billed at the provider's own charge and
    # that charge, and the calls billed from the rate table and their figure,
    # abandoned attempts among them.
    charged_calls: int = 0
    charged_usd: float = 0.0
    tabled_calls: int = 0
    tabled_usd: float = 0.0
    # Among the charged calls, those whose record states the charge unitemized
    # (``UNITEMIZED_CALL_RECORD_SCHEMA``), and that charge as recorded: at most
    # twice what those calls billed.
    unitemized_calls: int = 0
    unitemized_usd: float = 0.0

    @property
    def cache_hit_fraction(self) -> float:
        return self.cache_hit_tokens / self.input_tokens if self.input_tokens else 0.0

    @property
    def rendered_usd(self) -> float | None:
        """``usd``, for display: null when ``unmetered`` rather than the internal 0.0 —
        the one figure every JSON/markdown surface must show instead of a silent
        zero. Internal consumers (grant reconciliation, the spend gate) keep using
        ``.usd`` directly and are unaffected."""
        return None if self.metering == METERING_UNMETERED else round(self.usd, 4)

    def to_dict(self) -> dict[str, Any]:
        return {
            "stage": self.stage,
            "model": self.model,
            "evenwhen_side": self.evenwhen_side,
            "calls": self.calls,
            "input_tokens": self.input_tokens,
            "cache_hit_tokens": self.cache_hit_tokens,
            "cache_miss_tokens": self.cache_miss_tokens,
            "cache_hit_fraction": round(self.cache_hit_fraction, 4),
            "output_tokens": self.output_tokens,
            # null, never 0.0, when no usage was ever captured — a genuine zero-token
            # call carries its fields valued 0 and stays ``measured`` (see ``METERING_*`` above).
            "usd": self.rendered_usd,
            "metering": self.metering,
            "compute_seconds": round(self.compute_seconds, 1),
            # Always present, including at zero: "no errored calls" is a measurement,
            # and a key that appears only when it is non-zero cannot say it.
            "error_calls": self.error_calls,
            **({"abandoned_input_tokens": self.abandoned_input_tokens,
                "abandoned_usd": round(self.abandoned_usd, 4)}
               if self.abandoned_input_tokens else {}),
            **({"reasoning_tokens": self.reasoning_tokens}
               if self.reasoning_tokens is not None else {}),
            **({"billed_from": self.billed_from(),
                "unitemized_charge": self.unitemized_charge()} if self.evenwhen_side else {}),
        }

    def billed_from(self) -> dict[str, dict[str, Any]]:
        """``usd`` by where it came from, each part its calls and its USD."""
        return {BILLED_FROM_CHARGE: {"calls": self.charged_calls,
                                     "usd": round(self.charged_usd, 6)},
                BILLED_FROM_TABLE: {"calls": self.tabled_calls,
                                    "usd": round(self.tabled_usd, 6)}}

    def unitemized_charge(self) -> dict[str, Any]:
        """The part of ``billed_from``'s provider charge whose calls' records
        state it unitemized: its calls and its USD, at most twice what they
        billed."""
        return {"calls": self.unitemized_calls, "usd": round(self.unitemized_usd, 6)}


def _sum_stages(
    name: str, stages: Iterable[StageCost], *, evenwhen_side: bool = True
) -> StageCost:
    stages = tuple(stages)
    # The aggregate is ``unmetered`` only when every constituent stage that actually made a
    # non-errored call is unmetered — a side mixing one measured stage with one unmetered
    # stage still has a real (if partial) dollar figure, so it stays ``measured`` and the
    # unmetered constituent is named separately (CostReport.unmetered_stages) rather than
    # nulling out a total that partly is known.
    with_signal = [s for s in stages if s.calls > s.error_calls]
    metering = (METERING_UNMETERED
                if with_signal and all(s.metering == METERING_UNMETERED for s in with_signal)
                else METERING_MEASURED)
    return StageCost(
        stage=name,
        calls=sum(s.calls for s in stages),
        input_tokens=sum(s.input_tokens for s in stages),
        cache_hit_tokens=sum(s.cache_hit_tokens for s in stages),
        cache_miss_tokens=sum(s.cache_miss_tokens for s in stages),
        output_tokens=sum(s.output_tokens for s in stages),
        usd=sum(s.usd for s in stages),
        compute_seconds=sum(s.compute_seconds for s in stages),
        evenwhen_side=evenwhen_side,
        abandoned_input_tokens=sum(s.abandoned_input_tokens for s in stages),
        abandoned_usd=sum(s.abandoned_usd for s in stages),
        error_calls=sum(s.error_calls for s in stages),
        miss_usd=sum(s.miss_usd for s in stages),
        hit_usd=sum(s.hit_usd for s in stages),
        metering=metering,
        reasoning_tokens=_reported_sum(s.reasoning_tokens for s in stages),
        charged_calls=sum(s.charged_calls for s in stages),
        charged_usd=sum(s.charged_usd for s in stages),
        tabled_calls=sum(s.tabled_calls for s in stages),
        tabled_usd=sum(s.tabled_usd for s in stages),
        unitemized_calls=sum(s.unitemized_calls for s in stages),
        unitemized_usd=sum(s.unitemized_usd for s in stages),
    )


def _reported_sum(counts: Iterable[int | None]) -> int | None:
    """The sum of the counts a provider reported, or None where it reported none."""
    reported = [count for count in counts if count is not None]
    return sum(reported) if reported else None


@dataclass(frozen=True)
class CostReport:
    stages: tuple[StageCost, ...]
    model_rates: dict[str, dict[str, float]]
    has_cache_split: bool
    optimization: dict[str, Any]
    # Measured per-pricing-class token intensity, the row the builtin survey
    # (core.token_prior_survey) transcribes a run into. {class: {"calls",
    # "avg_tokens_per_call", "template_versions", "reasoning_efforts"}}: the
    # prompt versions its calls were asked in, and the efforts they were asked
    # to reason at.
    token_intensity: dict[str, Any] = field(default_factory=dict)
    # {model: RATE_*} for every model seen in the logs: a provenance map that spoke
    # only about the exceptions would leave the ordinary run's rates unattributed.
    rate_provenance: dict[str, str] = field(default_factory=dict)
    # Whether the run's lineage is beside these figures. A cost report over a
    # directory that carries no lineage covers whatever call logs are there,
    # which is a different statement from a report on a run.
    has_lineage: bool = False
    # {model: {"calls", "charged_usd", "rate_table_usd", "ratio"}}: what the
    # provider charged the model's calls whose logs hold a charge, beside what
    # the rate table bills the same calls. A ratio far from what the route's
    # pricing leads one to expect is a wrong rate.
    charge_vs_rate_table: dict[str, dict[str, Any]] = field(default_factory=dict)
    # The agent's own model calls over the run's conversations, as its spans
    # record them, priced at the rate table where every call can be
    # (``model_rates.agent_spend``); {"model_calls": 0} where none is recorded.
    agent_model_calls: dict[str, Any] = field(default_factory=lambda: {"model_calls": 0})

    @property
    def run_usd(self) -> float | None:
        """The run's whole model cost: Evenwhen's calls and the agent's own model calls.
        None where either is not known."""
        ours = self.evenwhen_side.rendered_usd
        theirs = (self.agent_model_calls.get("usd") if self.agent_model_calls["model_calls"]
                  else 0.0)
        return None if ours is None or theirs is None else round(ours + theirs, 6)

    @property
    def unmetered_stages(self) -> tuple[str, ...]:
        """Our stage names whose ``usd`` renders as ``UNKNOWN`` rather than a number
        (see ``METERING_*`` above). The agent's side is unmetered by design and is
        not among them."""
        return tuple(s.stage for s in self.stages
                     if s.evenwhen_side and s.metering == METERING_UNMETERED)

    @property
    def total(self) -> StageCost:
        return _sum_stages("TOTAL", self.stages)

    @property
    def evenwhen_side(self) -> StageCost:
        """Spend that ran on our key — every stage but the agent's."""
        return _sum_stages("EVENWHEN_SIDE", (s for s in self.stages if s.evenwhen_side))

    @property
    def replaced_passes(self) -> StageCost:
        """Spend on a pass that paid and was then replaced, its call logs carried
        out beside the run they came from. Inside ``evenwhen_side`` already —
        this is the same money named separately, so a reader can see how much of
        the run's bill bought nothing the scored run uses."""
        return _sum_stages("REPLACED_PASSES",
                           (s for s in self.stages if s.stage.endswith(REPLACED_PASS_SUFFIX)))

    @property
    def agent_side(self) -> StageCost:
        """The agent's turns, on the operator's own infrastructure: counted,
        never priced."""
        return _sum_stages(
            "AGENT_SIDE",
            (s for s in self.stages if not s.evenwhen_side),
            evenwhen_side=False,
        )

    def to_dict(self) -> dict[str, Any]:
        total = self.total
        ours = self.evenwhen_side
        theirs = self.agent_side
        return {
            "schema": COST_REPORT_SCHEMA,
            "model_rates_usd_per_1m_tokens": self.model_rates,
            "model_rate_provenance": dict(sorted(self.rate_provenance.items())),
            "has_cache_split": self.has_cache_split,
            "stages": [s.to_dict() for s in self.stages],
            "total": total.to_dict(),
            # The payer split: which spend is the agent's and which Evenwhen's own calls.
            # Retries and judge rejections are inside the evenwhen side by
            # construction: the meter counts every call made.
            "payer": {
                "agent_side_stages": sorted(AGENT_SIDE_STAGES),
                "evenwhen_side_usd": ours.rendered_usd,
                "evenwhen_side_calls": ours.calls,
                "evenwhen_side_basis": BASIS_METERED,
                "evenwhen_side_unitemized_charge": ours.unitemized_charge(),
                "replaced_passes_usd": self.replaced_passes.rendered_usd,
                "replaced_passes_calls": self.replaced_passes.calls,
                "agent_side_turns": theirs.calls,
                "agent_side_basis": METERING_UNMETERED,
                "note": "the agent's turns run on your infrastructure and their log reports no "
                        "usage. The model calls the agent's spans record are priced at the rate "
                        "table under agent_model_calls, and paid on your key. Every other stage "
                        "is Evenwhen's own calls, on your provider keys, and is metered: counted "
                        "tokens at the rate the provider bills",
            },
            "agent_model_calls": self.agent_model_calls,
            "run_usd": self.run_usd,
            "optimization": self.optimization,
            "token_intensity": self.token_intensity,
            # Which stages render ``UNKNOWN`` above instead of a number, and why one
            # sentence can't live only in the markdown: a JSON consumer needs the same
            # fact machine-readably.
            "unmetered_stages": list(self.unmetered_stages),
            # What the figures above are figures over. See the field's own note.
            "has_lineage": self.has_lineage,
            "charge_vs_rate_table": self.charge_vs_rate_table,
        }
