"""The customer's price of a run: Evenwhen's fee at its fee card (`core/pricing.py`), likely and
at most, and the models' cost, likely, before it is played, and what a judging pass over the
conversations a run already holds can add to it. The models' cost has no most: Evenwhen's service
holds it under the run's ceiling as it serves each call."""
from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from evenwhen.core.contracts import HEARING_STAGE, JUDGE_STAGE
from evenwhen.core.endings import most_replies
from evenwhen.core.json_contracts import sha256_text
from evenwhen.core.judge_protocol import PROTOCOL_VERSION
from evenwhen.core.price_limit import most_call_seconds
from evenwhen.core.pricing import Rates, price_usd
from evenwhen.core.report_format import price_said
from evenwhen.estimates.call import call_seconds
from evenwhen.estimates.pages import Judging, pages_put
from evenwhen.evaluation.answered import kept_answers
from evenwhen.evaluation.judge_interface import ConversationToJudge
from evenwhen.evaluation.page import Page
from evenwhen.package.loaded import Package
from evenwhen.package.recorded import Recorded


def price_of_a_run(package: Package, pages: Judging, rates: Rates, *, conversations: int,
                   spoken: bool, max_turns: int, max_call_seconds: float, replies: float,
                   seconds: float | None = None) -> dict[str, Any]:
    """Evenwhen's fee for a run of ``conversations`` at the fee card ``rates``, before it starts:
    under ``fee``, ``usd_likely``, and ``usd_upper_bound``, the most it can be, with what that
    assumes; and ``usd_likely`` beside it (the models' cost is added by :func:`with_models`). The
    likely figure takes ``replies``, the simulated user's likely messages, or on a call
    ``seconds``, the seconds a call is likely to last
    (:func:`~evenwhen.estimates.call.call_length`), :func:`call_seconds` where none is given,
    and the rules the judge is likely to read, ``pages``. The upper bound comes from the
    settings: each conversation runs to the turn limit, or the time limit with the agent's last
    words played out (:func:`~evenwhen.core.price_limit.most_call_seconds`), and every rule that
    can reach the judge (:attr:`~evenwhen.package.loaded.RequirementData.reaches_judge`) is read
    on it."""
    rules = sum(1 for one in package.requirements if one.reaches_judge)
    if spoken:
        typical = call_seconds(max_call_seconds) if seconds is None else seconds
        limit = most_call_seconds(max_call_seconds, package.speaks.done_after_silence)
        played = {"seconds": round(conversations * typical)}
        most = {"seconds_a_conversation": limit}
        likely = price_usd(rates, seconds=conversations * typical, rules_judged=pages.calls)
        upper = price_usd(rates, seconds=conversations * limit,
                          rules_judged=conversations * rules)
        runs_to = (f"lasts {max_call_seconds:g} seconds, the call's time limit, with the "
                   f"agent's last words played out, {limit} seconds, at "
                   f"{price_said(rates.call_minute)} a minute")
    else:
        turns = most_replies(max_turns)
        played = {"simulated_user_replies": round(replies)}
        most = {"simulated_user_replies_a_conversation": turns}
        likely = price_usd(rates, simulated_user_replies=replies, rules_judged=pages.calls)
        upper = price_usd(rates, simulated_user_replies=conversations * turns,
                          rules_judged=conversations * rules)
        runs_to = (f"runs to --max-turns {max_turns}, which allows {turns} simulated user "
                   f"replies at {price_said(rates.simulated_user_reply)} each")
    return {"conversations": conversations, "usd_likely": likely,
            "fee": {"usd_likely": likely, "usd_upper_bound": upper},
            "likely": {**played, "rules_judged": round(pages.calls)},
            "upper_bound": {**most, "rules_judged_a_conversation": rules},
            "assumes": (f"each conversation {runs_to}, and the LLM judge reads each of the "
                        f"{rules} rules that can reach it, at {price_said(rates.rule_judged)} a "
                        "rule. Code checks are free"),
            "longest_prompt_tokens": round(pages.longest)}


def with_models(price: Mapping[str, Any], likely: float, reserved: float) -> dict[str, Any]:
    """``price``, Evenwhen's fee for a run or a pass, with the models' cost beside it,
    ``models``: likely, and ``usd_covered``, what the estimate reserves for it, which the least
    ceiling covers; and the likely total, fee and models together."""
    return {**price, "models": {"usd_likely": round(likely, 6), "usd_covered": round(reserved, 6)},
            "usd_likely": round(price["fee"]["usd_likely"] + likely, 6)}


def price_of_a_pass(pages: Iterable[Page], rates: Rates, *, held_usd: float,
                    conversations: int) -> dict[str, Any]:
    """Evenwhen's fee that a judging pass over a run of ``conversations`` can add to its price at
    the fee card ``rates``: under ``fee``, ``usd_likely`` and ``usd_upper_bound``, and
    ``usd_likely`` beside it. Each starts from ``held_usd``, what the run's files hold that no
    report has charged yet, and counts once each of ``pages``, the pages the pass will send that
    no reply kept beside the run answers, at a rule judged each."""
    seen = {sha256_text(page.whole) for page in pages}
    fee = round(held_usd + price_usd(rates, rules_judged=len(seen)), 6)
    return {"conversations": conversations, "held_usd": round(held_usd, 6),
            "usd_likely": fee, "fee": {"usd_likely": fee, "usd_upper_bound": fee}}


def price_of_the_judging(package: Package, run: Path, rates: Rates,
                         rows: Sequence[tuple[ConversationToJudge, Recorded]],
                         judges: tuple[str, str | None], *, held_usd: float) -> dict[str, Any]:
    """What judging the conversations ``rows`` of the run at ``run`` hold
    (:func:`~evenwhen.estimates.pages.recorded_rows`) can add to its fee at ``rates``
    (:func:`price_of_a_pass`): ``held_usd``, what its files hold that no report has charged yet,
    and each page their rules put to the judge on them that no reply kept beside the run
    answers. ``judges`` names the judge and the audio judge, None for none, by the name their
    replies are kept under; a page of a rule given ``RECORDING`` on a spoken conversation goes
    to the audio judge where there is one."""
    put = pages_put(package, rows)[1]
    judge, hears = judges
    kept = {JUDGE_STAGE: set(kept_answers(run, judge, PROTOCOL_VERSION, JUDGE_STAGE)),
            HEARING_STAGE: (set(kept_answers(run, hears, PROTOCOL_VERSION, HEARING_STAGE))
                            if hears is not None else set())}
    pages = [page for recorded, requirement, page in put
             if sha256_text(page.whole) not in kept[
                 HEARING_STAGE if hears is not None and requirement.recording and recorded.speech
                 else JUDGE_STAGE]]
    return price_of_a_pass(pages, rates, held_usd=held_usd, conversations=len(rows))
