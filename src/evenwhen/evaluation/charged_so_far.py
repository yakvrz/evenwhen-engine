"""What a run is charged so far, as the developer's side reads it from the run's own files: what
its played conversations come to at a rate card, and what its reports have charged
(`core/pricing.py`). Evenwhen's side adds the prompts its judge answered on the run, from its own
record (`evaluation/price_so_far.py`)."""
from __future__ import annotations

from pathlib import Path

from evenwhen.core.data import read_jsonl
from evenwhen.core.endings import call_seconds, held, simulated_user_replies
from evenwhen.core.pricing import Rates, charged_before, price_usd
from evenwhen.evaluation.judge_interface import ChargedSoFar
from evenwhen.evaluation.judged_before import recorded_judgings
from evenwhen.runs import artifacts as run_artifacts
from evenwhen.runs import lineage


def played_usd(run: Path, rates: Rates) -> float:
    """What the conversations the run at ``run`` holds come to at ``rates``: each conversation
    the agent replied in, its simulated user's replies or its call's seconds, unless the run was
    carried from another, which charged them. A conversation that is not charged counts all the
    same, so this is never less than what the run is charged for them."""
    carried = bool((lineage.load_lineage(run) or {}).get("carried"))
    usd = 0.0
    episodes = run / run_artifacts.EPISODES
    for row in read_jsonl(episodes) if episodes.is_file() and not carried else ():
        if held(row):
            usd += (price_usd(rates, seconds=call_seconds(row)) if row.get("speech") is not None
                    else price_usd(rates, simulated_user_replies=simulated_user_replies(row)))
    return usd


def charged_so_far(run: Path, rates: Rates, charged_usd: float | None = None) -> ChargedSoFar:
    """What the run at ``run`` is charged so far at ``rates``: its played conversations, and what
    its reports charged in all, ``charged_usd``, read from them where it is not given."""
    if charged_usd is None:
        run_id = str((lineage.load_lineage(run) or {}).get("run_id"))
        charged_usd = charged_before(held for _, held in recorded_judgings(run, run_id))[
            "in_all_usd"]
    return ChargedSoFar(played_usd(run, rates), charged_usd)
