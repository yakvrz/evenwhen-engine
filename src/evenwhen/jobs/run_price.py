"""What a pass is charged, the rate card a run is charged at, and a run refused before any model
is called where the fee it adds can come to more than its limit."""
from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from evenwhen.core.pricing import Rates, rates_of
from evenwhen.core.refusal import Refusal
from evenwhen.runs import lineage_schema


def charged_by(result: Mapping[str, Any]) -> float:
    """What the pass whose report is ``result`` is charged, in dollars
    (:func:`~evenwhen.core.pricing.charged_by_the_pass`); nothing for a pass that wrote no
    report."""
    return float((result.get("charged") or {}).get("this_pass_usd") or 0.0)


def charged_by_the_second_pass(second_pass: Mapping[str, Any] | None) -> float:
    """What the run's second pass, as its summary ``second_pass`` says it went, is charged,
    in dollars; nothing where none ran or it wrote no report."""
    return float((second_pass or {}).get("charged_usd") or 0.0)


def run_rates(run: Path | None) -> Rates:
    """The rate card the run at ``run`` records it is charged at; the default card for a run
    that records none, or for no run."""
    config = ((lineage_schema.load_lineage(run) or {}).get("config") or {}) if run else {}
    try:
        return rates_of(config.get("rates"))
    except ValueError as wrong:
        raise Refusal(f"{run}: {wrong}") from None


def new_run_rates(rate_card: Callable[[], Rates] | None) -> Rates:
    """The rate card a new run is charged at: the one ``rate_card`` gives, where its caller
    charges by use (:attr:`~evenwhen.jobs.services.Services.rate_card`); the default card
    otherwise."""
    return rate_card() if rate_card is not None else rates_of(None)


def refuse_over_the_limit(estimate: Mapping[str, Any], limit_usd: float | None,
                          what: str) -> None:
    """Refuse ``what`` where the most ``estimate`` says Evenwhen's fee for it can come to is over
    ``limit_usd``; nothing where there is no limit. The models' cost has no most to refuse on: a
    service that charges it holds each call's under the limit as it serves it."""
    if limit_usd is None:
        return
    most = estimate["estimate"]["price"]["fee"]["usd_upper_bound"]
    if most > limit_usd:
        raise Refusal(f"Evenwhen's fee for {what} can come to ${most:.2f}, over the price limit "
                      f"of ${limit_usd:.2f}, so it wasn't started and nothing was spent")
