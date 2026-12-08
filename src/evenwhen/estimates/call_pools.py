"""Recorded calls of one role at one model, pooled into what they measured."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from evenwhen.core.contracts import NO_REASONING
from evenwhen.core.logged_calls import count_of
from evenwhen.core.model_rates import stated_charge, table_usd


class _Cache:
    """What a provider's cache served and wrote of a run of calls: their
    prompt tokens and the hits among them, and, of the calls that reported
    their writes, their prompt tokens and the tokens they wrote."""

    def __init__(self) -> None:
        self.calls = self.prompt = self.hit = 0
        self.write_calls = self.write_prompt = self.write = 0

    def count(self, prompt: int, hit: int, write: Any) -> None:
        self.calls += 1
        self.prompt += prompt
        self.hit += hit
        if count_of(write) and write <= prompt - hit:
            self.write_calls += 1
            self.write_prompt += prompt
            self.write += write

    def take(self, other: _Cache) -> None:
        for field in ("calls", "prompt", "hit", "write_calls", "write_prompt", "write"):
            setattr(self, field, getattr(self, field) + getattr(other, field))

    def hit_share(self) -> float:
        return self.hit / self.prompt if self.prompt else 0.0

    def write_share(self) -> float | None:
        return self.write / self.write_prompt if self.write_prompt else None


class Pool:
    """Calls of one role at one model as they are pooled: a call's prompt
    and its reply, what the cache served and wrote of the calls on a prefix
    asked before their own pass, ``warm``, and of the calls on a prefix
    first asked in their own pass, ``cold`` (:func:`~evenwhen.estimates.token_priors._cold_calls`),
    the reasoning tokens each call spent, by the effort, and what the provider
    charged for the calls whose logs hold a charge beside what the rate table
    bills the same calls."""

    def __init__(self) -> None:
        self.calls = 0
        self.prompt = self.out = 0
        #: Of the calls on a page, how many, their prompt tokens and the
        #: characters of their pages as written
        #: (:func:`~evenwhen.estimates.recorded_runs.page_characters`).
        self.paged_calls = self.paged_prompt = self.written = 0
        self.warm, self.cold = _Cache(), _Cache()
        #: The calls whose logs hold the provider's charge, the charge, and
        #: what the rate table bills those calls.
        self.charged_calls = 0
        self.charged = self.tabled = 0.0
        self.runs: set[str] = set()
        self.turns: float | None = None
        #: ``{effort: [reasoning tokens, ...]}``, one per call.
        self.reasoning: dict[str, list[int]] = {}
        #: The calls that say how long they took, and the seconds they took.
        self.timed_calls = 0
        self.seconds = 0.0

    def add(self, run: str, turns: float, row: Mapping[str, Any],
            rates: tuple[float, ...] | None, cold: bool = False) -> None:
        prompt, output = row["input_tokens"], row["output_tokens"]
        hit, miss = row.get("cache_hit_tokens"), row.get("cache_miss_tokens")
        self.calls += 1
        self.runs.add(run)
        self.turns = turns if self.turns is None else min(self.turns, turns)
        self.prompt += prompt
        written = row.get("page_characters")
        if count_of(written) and written > 0:
            self.paged_calls += 1
            self.paged_prompt += prompt
            self.written += written
        hit = hit if count_of(hit) and count_of(miss) and hit + miss == prompt else 0
        self.out += output
        (self.cold if cold else self.warm).count(prompt, hit, row.get("cache_write_tokens"))
        charge = stated_charge(row, rates) if rates is not None else None
        if charge is not None:
            self.charged_calls += 1
            self.charged += charge
            self.tabled += table_usd(row, rates)
        effort = row.get("reasoning_effort")
        reasoning = row.get("reasoning_tokens")
        if isinstance(effort, str) and effort != NO_REASONING and count_of(reasoning):
            self.reasoning.setdefault(effort, []).append(reasoning)
        latency = row.get("latency_ms")
        if isinstance(latency, (int, float)) and not isinstance(latency, bool) and latency > 0:
            self.timed_calls += 1
            self.seconds += latency / 1000

    def measured(self) -> dict[str, Any]:
        return {"calls": self.calls, "runs": len(self.runs), "turns": self.turns,
                "prompt": self.prompt / self.calls, "out": self.out / self.calls,
                "hit_share": self.warm.hit_share(), "write_share": self.warm.write_share(),
                "charged": ((self.charged / self.tabled, self.charged_calls)
                            if self.tabled > 0 else None)}

    def paged(self) -> dict[str, Any]:
        """What the calls on a page measured. The prompt is measured as
        ``prompt_per_character``: the prompt tokens of the calls on a page over the characters of
        their pages as written (:func:`~evenwhen.estimates.recorded_runs.page_characters`), so
        that a page of any length is priced by the same measure, and ``page_characters`` is the
        mean length of those pages as written. Each figure carries the number of calls it stands
        on, and is None where no call measured it.

        ``{"prompt_per_character": (tokens, calls), "page_characters": (characters, calls),
        "hit_share": (share, calls), "write_share": (share, calls), "cold_hit_share": (share,
        calls), "cold_write_share": (share, calls), "charged": (ratio, calls), "seconds":
        (seconds a call, calls), "reasoning": {effort: [tokens, ...]}}``, the cache's shares of
        the warm calls under ``hit_share`` and ``write_share``."""
        figures: dict[str, Any] = {"prompt_per_character": None, "page_characters": None,
                                   "hit_share": None, "write_share": None,
                                   "cold_hit_share": None, "cold_write_share": None,
                                   "charged": None, "seconds": None,
                                   "reasoning": {effort: list(points) for effort, points
                                                 in sorted(self.reasoning.items()) if points}}
        if self.paged_calls:
            figures["prompt_per_character"] = (self.paged_prompt / self.written, self.paged_calls)
            figures["page_characters"] = (self.written / self.paged_calls, self.paged_calls)
        for kind, hit, write in (("warm", "hit_share", "write_share"),
                                 ("cold", "cold_hit_share", "cold_write_share")):
            cache = getattr(self, kind)
            if cache.calls:
                figures[hit] = (cache.hit_share(), cache.calls)
            if cache.write_prompt:
                figures[write] = (cache.write_share(), cache.write_calls)
        if self.tabled > 0:
            figures["charged"] = (self.charged / self.tabled, self.charged_calls)
        if self.timed_calls:
            figures["seconds"] = (self.seconds / self.timed_calls, self.timed_calls)
        return figures
