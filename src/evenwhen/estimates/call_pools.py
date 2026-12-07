"""Recorded calls of one role at one model, pooled into what they measured."""
from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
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
    bills the same calls; and the same calls again by the version of the
    prompt text they were asked in."""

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
        #: ``{version: the calls asked under it}``.
        self.versions: dict[str, Pool] = {}

    def add(self, run: str, turns: float, row: Mapping[str, Any],
            rates: tuple[float, ...] | None, cold: bool = False) -> None:
        self._count(run, turns, row, rates, cold)
        version = row.get("template_version")
        if isinstance(version, str) and version:
            self.versions.setdefault(version, Pool())._count(run, turns, row, rates, cold)

    def _count(self, run: str, turns: float, row: Mapping[str, Any],
               rates: tuple[float, ...] | None, cold: bool) -> None:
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

    @classmethod
    def pooled(cls, pools: Iterable[Pool]) -> Pool:
        """Several pools' calls as one pool."""
        whole = cls()
        for pool in pools:
            for field in ("calls", "prompt", "out", "paged_calls", "paged_prompt", "written",
                          "charged_calls", "charged", "tabled", "timed_calls", "seconds"):
                setattr(whole, field, getattr(whole, field) + getattr(pool, field))
            whole.warm.take(pool.warm)
            whole.cold.take(pool.cold)
            whole.runs |= pool.runs
            if pool.turns is not None:
                whole.turns = pool.turns if whole.turns is None else min(whole.turns,
                                                                          pool.turns)
            for effort, points in pool.reasoning.items():
                whole.reasoning.setdefault(effort, []).extend(points)
        return whole

    def measured(self) -> dict[str, Any]:
        return {"calls": self.calls, "runs": len(self.runs), "turns": self.turns,
                "prompt": self.prompt / self.calls, "out": self.out / self.calls,
                "hit_share": self.warm.hit_share(), "write_share": self.warm.write_share(),
                "charged": ((self.charged / self.tabled, self.charged_calls)
                            if self.tabled > 0 else None)}

    def in_layout(self, layouts: Sequence[Sequence[str]]) -> dict[str, Any]:
        """What the calls asked in one layout measured, ``layouts`` the
        versions of each layout, that one first with its current version
        first, and the earlier ones after it, the latest first: each figure as
        the calls under the current version measured it, and where they
        measured none of it, as the calls under the layout's other versions
        measured it, pooled. What a cache served and wrote, of the warm calls
        and of the cold calls apart, and what a model reasoned at each
        effort, where no call in that layout measured them, are as the calls
        of the latest earlier layout that did measured them, pooled; the
        prompt and the charge never are, since the prompt is the page as it
        is written in this layout. The prompt is measured as
        ``prompt_per_character``: the prompt tokens of the calls on a page
        over the characters of their pages as written
        (:func:`~evenwhen.estimates.recorded_runs.page_characters`), so that a page of any length is
        priced by the same measure. A figure carries the number of calls it stands on
        and the versions they were asked under, and is None where no call
        measured it.

        ``page_characters`` is the mean length of those pages as written, in characters.

        ``{"prompt_per_character": (tokens, calls, versions), "page_characters": (characters,
        calls, versions), "hit_share": (share, calls,
        versions), "write_share": (share, calls, versions), "cold_hit_share":
        (share, calls, versions), "cold_write_share": (share, calls,
        versions), "charged": (ratio, calls, versions), "seconds": (seconds a
        call, calls, versions), "reasoning": {effort: (tokens a call, versions)}}``, the
        cache's shares of the warm calls under ``hit_share`` and ``write_share``."""
        (current, *others), *earlier = layouts
        this_layout = ([current], others)
        every_layout = (*this_layout, *earlier)

        def measuring(measures: Any, groups: Sequence[Sequence[str]]
                      ) -> tuple[Pool | None, tuple[str, ...]]:
            for group in groups:
                held = tuple(version for version in group if version in self.versions
                             and measures(self.versions[version]))
                if held:
                    return Pool.pooled(self.versions[version] for version in held), held
            return None, ()

        figures: dict[str, Any] = {"prompt_per_character": None, "page_characters": None,
                                   "hit_share": None,
                                   "write_share": None, "cold_hit_share": None,
                                   "cold_write_share": None, "charged": None, "seconds": None,
                                   "reasoning": {}}
        pool, held = measuring(lambda one: one.paged_calls > 0, this_layout)
        if pool is not None:
            figures["prompt_per_character"] = (pool.paged_prompt / pool.written,
                                               pool.paged_calls, held)
            figures["page_characters"] = (pool.written / pool.paged_calls, pool.paged_calls, held)
        for kind, hit, write in (("warm", "hit_share", "write_share"),
                                 ("cold", "cold_hit_share", "cold_write_share")):
            pool, held = measuring(lambda one, kind=kind: getattr(one, kind).calls > 0,
                                   every_layout)
            if pool is not None:
                cache = getattr(pool, kind)
                figures[hit] = (cache.hit_share(), cache.calls, held)
            pool, held = measuring(lambda one, kind=kind: getattr(one, kind).write_prompt > 0,
                                   every_layout)
            if pool is not None:
                cache = getattr(pool, kind)
                figures[write] = (cache.write_share(), cache.write_calls, held)
        pool, held = measuring(lambda one: one.tabled > 0, this_layout)
        if pool is not None:
            figures["charged"] = (pool.charged / pool.tabled, pool.charged_calls, held)
        pool, held = measuring(lambda one: one.timed_calls > 0, every_layout)
        if pool is not None:
            figures["seconds"] = (pool.seconds / pool.timed_calls, pool.timed_calls, held)
        for effort in sorted({effort for group in every_layout for version in group
                              if version in self.versions
                              for effort in self.versions[version].reasoning}):
            pool, held = measuring(lambda one, effort=effort: bool(one.reasoning.get(effort)),
                                   every_layout)
            if pool is not None:
                figures["reasoning"][effort] = (pool.reasoning[effort], held)
        return figures
