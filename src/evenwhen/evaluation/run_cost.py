"""What a run cost on Evenwhen's side, from its call logs: the calls of the
judging models, of the simulated user's model or its live sessions and of the
transcriber, their tokens and the money. The agent's turns are counted beside
the figure on the developer's side (`evaluation/agent_turns.py`).
"""
from __future__ import annotations

import re
import statistics
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from evenwhen.core import model_rates
from evenwhen.core.contracts import COUNTERPART_STAGE, NO_REASONING, TRANSCRIBER_STAGE
from evenwhen.core.data import read_jsonl
from evenwhen.core.judge_protocol import PROTOCOL_VERSION
from evenwhen.evaluation.page import is_asked_again, parts_of
from evenwhen.runs import artifacts as run_artifacts
from evenwhen.runs import lineage


def cost(run: Path, judging: Sequence[tuple[str, Any]] = (), *,
          with_models: bool = True) -> dict[str, Any]:
    """What the run spent on our side: every call the judging models, the
    counterpart's model or its live sessions and, on a spoken run, the
    transcriber made, their tokens, and the money where every call is
    billed — in all, and for the counterpart, beside the effort its model
    reasoned at as the run's lineage records it, and for each seat of a
    spoken run on a line of its own, with the seconds of audio its calls
    carried: the counterpart's sessions, which reason at no effort, and the
    transcriber's calls. A call is billed at the charge
    its provider stated for it where its log holds one and from the rate
    table otherwise, and ``billed_from`` says how much came from each. The
    agent's turns run on the operator's infrastructure — unmetered here, its
    label is not a priced model — so they are counted beside the figure and
    never in it, and are counted beside it where the run is
    (:func:`~evenwhen.evaluation.agent_turns.agent_turns`).

    An unpriced model does not make the cost zero and does not make it up: the
    tokens are reported either way and the money is reported as not computed,
    naming the model, which is the one shape that cannot be misread as free.

    ``judging`` is each judging model by its stage, ``(stage, provider)``: the
    judge, and the brief check where one read the briefs, whose calls the run prices each on its
    own line too. Their calls are already in the total; each line says what that
    stage of judging cost, apart from the episodes it judged. With
    ``with_models``, the cost is the run's whole: the counterpart's calls
    and every call the logs of the judging stages hold, each judging pass
    the run billed, a failed one's included. Otherwise it is this pass's
    own calls alone."""
    played_by = {}
    for stage in (COUNTERPART_STAGE, TRANSCRIBER_STAGE):
        path = run_artifacts.call_log(run, stage)
        if with_models and path.exists():
            played_by[stage] = list(read_jsonl(path))
    stages = list(judging)
    judged = {stage: _judging_calls(run, stage, provider, logged=with_models)
              for stage, provider in stages}
    judging_calls = [call for calls in judged.values() for call in calls]
    calls = [*((call, None) for call in judging_calls),
             *((call, stage) for stage, held in played_by.items() for call in held)]
    lines: dict[str, dict[str, Any]] = {}
    totals: dict[str, Any] = {"calls": len(calls), "input_tokens": 0, "output_tokens": 0}
    bill = _Bill()
    for call, stage in calls:
        totals["input_tokens"] += int(call.get("input_tokens") or 0)
        totals["output_tokens"] += int(call.get("output_tokens") or 0)
        spent = bill.add(call)
        if stage is not None:
            line = lines.setdefault(stage, {"model": str(call.get("model") or "")})
            line["calls"] = line.get("calls", 0) + 1
            line["usd"] = line.get("usd", 0.0) + (spent or 0.0)
    played_with = lineage.load_lineage(run) or {}
    spoken = "transcriber" in (played_with.get("config") or {})
    for stage, line in lines.items():
        line["usd"] = None if line["model"] in bill.unpriced else round(line["usd"], 6)
        if spoken:
            line["audio_seconds"] = round(sum(float(call.get("audio_seconds") or 0.0)
                                              for call in played_by[stage]), 3)
        elif stage == COUNTERPART_STAGE:
            line["reasoning_effort"] = lineage.counterpart_reasoning_effort(played_with)
        totals["simulated_user" if stage == COUNTERPART_STAGE else stage] = line
    models = [_stage_cost(stage, provider, judged[stage]) for stage, provider in stages]
    return {**totals, "models": models, **bill.figures()}


def _judging_calls(run: Path, stage: str, provider: Any, *,
                   logged: bool) -> list[Mapping[str, Any]]:
    """A judging model's calls in ``stage`` that a cost counts, each with
    whether it asked a page again: with ``logged``, every call the run's log
    of the stage holds; otherwise those ``provider`` made in this pass."""
    if not logged:
        return list(getattr(provider, "calls", ()))
    path = run_artifacts.call_log(run, stage)
    return ([{**row, "asked_again": is_asked_again(row["prompt"])} for row in read_jsonl(path)]
            if path.exists() else [])


class _Bill:
    """What a set of logged calls billed: each at its provider's charge where
    it stands and from the rate table otherwise, its attempts abandoned on a
    timeout from the rate table as ``cost`` bills them, and the models the
    table prices none of that a call needed priced."""

    def __init__(self) -> None:
        self.usd = 0.0
        self.billed_from = {model_rates.BILLED_FROM_CHARGE: [0, 0.0],
                            model_rates.BILLED_FROM_TABLE: [0, 0.0]}
        self.unpriced: list[str] = []
        self._rates: dict[str, tuple[float, ...] | None] = {}

    def add(self, call: Mapping[str, Any]) -> float | None:
        """Ledger one call; None where nothing prices it."""
        model = str(call.get("model") or "")
        if model not in self._rates:
            try:
                self._rates[model] = model_rates.rate_for_model(model)[1]
            except model_rates.UnpricedModelError:
                self._rates[model] = None
        rates = self._rates[model]
        in_all = model_rates.call_usd(call, rates)
        if in_all is None:
            if model not in self.unpriced:
                self.unpriced.append(model)
            return None
        if not model_rates.reports_usage(call) and model_rates.stated_charge(call, None) is None:
            # A call that reported nothing and states no charge, such as one
            # that got no response, is counted and billed nothing, as `cost`
            # bills it.
            return 0.0
        spent, source = model_rates.billed_usd(call, rates)
        self.billed_from[source][0] += 1
        self.billed_from[source][1] += spent
        self.billed_from[model_rates.BILLED_FROM_TABLE][1] += in_all - spent
        self.usd += in_all
        return in_all

    def figures(self) -> dict[str, Any]:
        billed_from = {source: {"calls": calls, "usd": round(usd, 6)}
                       for source, (calls, usd) in self.billed_from.items()}
        if self.unpriced:
            return {"usd": None, "billed_from": billed_from,
                    "why": f"no rate for {', '.join(sorted(self.unpriced))}"}
        return {"usd": round(self.usd, 6), "billed_from": billed_from, "why": None}


def _stage_cost(stage: str, provider: Any,
                calls: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """One model's calls, tokens and money in ``stage``, off ``calls``, with
    the effort it reasoned at, how many of the calls asked a page again
    after a reply whose quote was not found, and, where its provider
    reported them, the prompt tokens its cache served and the output tokens
    it spent reasoning."""
    model = str(getattr(provider, "model", "") or "")
    reasoned = [call["reasoning_tokens"] for call in calls
                if call.get("reasoning_tokens") is not None]
    cached = [call["cache_hit_tokens"] for call in calls
              if call.get("cache_hit_tokens") is not None]
    row = {"stage": stage, "model": model, "calls": len(calls),
           "asked_again": sum(1 for call in calls if call.get("asked_again")),
           "reasoning_effort": str(getattr(provider, "reasoning_effort", NO_REASONING)),
           "input_tokens": sum(int(call.get("input_tokens") or 0) for call in calls),
           "output_tokens": sum(int(call.get("output_tokens") or 0) for call in calls),
           **({"cache_hit_tokens": sum(cached)} if cached else {}),
           **({"reasoning_tokens": sum(reasoned)} if reasoned else {})}
    bill = _Bill()
    for call in calls:
        bill.add({**call, "model": call.get("model") or model})
    return {**row, **bill.figures()}


#: One thing a page gives, under its label, as the page writes it.
_GIVEN = re.compile(r'<given label="([^"]*)">\n(.*?)\n</given>\n', re.S)


def pages_held(log: Path) -> dict[str, Any] | None:
    """What the judge's pages held, from its call log ``log``: over each
    page it was first asked under this protocol, once, never a page asked
    again or a page of the trial, the median and the total characters given
    under each label, in the order the pages give them; None where the log
    holds no such page."""
    if not log.is_file():
        return None
    seen: set[str] = set()
    held: dict[str, list[int]] = {}
    for row in read_jsonl(log):
        prompt = row.get("prompt")
        if (row.get("template_version") != PROTOCOL_VERSION or row.get("trial")
                or not isinstance(prompt, str) or row.get("prompt_sha256") in seen
                or is_asked_again(prompt)):
            continue
        seen.add(row.get("prompt_sha256"))
        try:
            user = parts_of(prompt)["user"]
        except (ValueError, KeyError, TypeError):
            continue
        for label, text in _GIVEN.findall(user):
            held.setdefault(label, []).append(len(text))
    if not held:
        return None
    return {"prompts": len(seen), "given": [
        {"label": label, "median_characters": int(statistics.median(lengths)),
         "total_characters": sum(lengths)} for label, lengths in held.items()]}
