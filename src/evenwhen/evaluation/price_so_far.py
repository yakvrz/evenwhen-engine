"""The most a run can be charged so far, at a rate card (`core/pricing.py`), and how much of that
its reports have not charged yet: where a pass held to a price limit starts from
(`core/price_limit.py`). The developer's side says what the run's played conversations come to
and what its reports charged (`evaluation/charged_so_far.py`); the prompts the judge answered
are read from Evenwhen's record of the run."""
from __future__ import annotations

from pathlib import Path

from evenwhen.core.contracts import HEARING_STAGE, JUDGE_STAGE, STATUS_ACCEPTED
from evenwhen.core.data import read_jsonl
from evenwhen.core.pricing import Rates, price_usd
from evenwhen.evaluation.judge_interface import ChargedSoFar
from evenwhen.evaluation.page import is_asked_again
from evenwhen.runs import artifacts as run_artifacts


def price_so_far(record: Path, rates: Rates, played_usd: float) -> float:
    """The most a run is charged at the fee card ``rates`` for what it already holds: its played
    conversations, ``played_usd``; and each prompt of a rule the LLM judge or the audio judge has
    answered, once, as the record of the run's calls in ``record`` holds them, but a prompt asked
    again because a quote in its first answer wasn't found, which the rule's first prompt was
    charged for."""
    answered: set[str] = set()
    for stage in (JUDGE_STAGE, HEARING_STAGE):
        log = run_artifacts.call_log(record, stage)
        for call in read_jsonl(log) if log.is_file() else ():
            if (call.get("status", call.get("outcome")) == STATUS_ACCEPTED
                    and call.get("requirement") and not call.get("trial")
                    and call.get("prompt_sha256") and not is_asked_again(call.get("prompt", ""))):
                answered.add(str(call["prompt_sha256"]))
    return round(played_usd + price_usd(rates, rules_judged=len(answered)), 6)


def not_charged_yet(record: Path, rates: Rates, so_far: ChargedSoFar) -> float:
    """The most a run whose calls ``record`` holds can be charged at ``rates`` for what it holds
    (:func:`price_so_far`) beyond what its reports charged, as ``so_far`` says: what the next pass
    to write a report is charged before it asks anything."""
    return max(0.0, round(price_so_far(record, rates, so_far.played_usd) - so_far.charged_usd, 6))
