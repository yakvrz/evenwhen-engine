"""An estimate as ``--estimate`` prints it: what each stage is likely to cost, and its high
figure."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from evenwhen.core.report_format import counted
from evenwhen.estimates.second_pass import RESERVED_FLAG_SHARE

#: Each stage an estimate can price, by its block, and its name in the printed lines.
_STAGES = (("playing", "playing"), ("transcribing", "transcribing"), ("judging", "judging"),
           ("brief_checking", "brief check"), ("second_pass", "second pass"))


def _stage_figures(estimate: Mapping[str, Any]) -> list[tuple[str, float, float]]:
    """Each stage the estimate prices, with its likely cost and its high figure. A resumed run's
    judging of the conversations it already played, under ``played``, counts in its stage."""
    parts = [estimate, estimate.get("played") or {}]
    found = []
    for block, name in _STAGES:
        priced = [part[block] for part in parts if block in part]
        if priced:
            found.append((name, sum(float(one["usd"]) for one in priced),
                          sum(float(one["usd_reserved"]) for one in priced)))
    return found


def render_estimate(estimate: Mapping[str, Any], *, verb: str) -> str:
    """The lines ``--estimate`` prints: how many conversations it would ``verb``, each stage's
    likely cost and high figure and their totals, then what the high figure is."""
    rows = [(name, f"${likely:.4f}", f"${high:.4f}")
            for name, likely, high in _stage_figures(estimate)]
    total = estimate["cost_usd"]
    rows.append(("total", f"${float(total['usd_projected']):.4f}",
                 f"${float(total['usd_reserved']):.4f}"))
    wide = max(len(name) for name, _, _ in rows)
    likely_wide = max(len("likely"), *(len(likely) for _, likely, _ in rows))
    high_wide = max(len("high"), *(len(high) for _, _, high in rows))
    lines = [f"{counted(int(estimate['conversations']), 'conversation')} to {verb}", "",
             f"  {'':<{wide}}  {'likely':>{likely_wide}}  {'high':>{high_wide}}"]
    lines += [f"  {name:<{wide}}  {likely:>{likely_wide}}  {high:>{high_wide}}"
              for name, likely, high in rows]
    flags = "twice" if RESERVED_FLAG_SHARE == 2 else f"{RESERVED_FLAG_SHARE:g} times"
    also = [*(["longer calls and conversations played again"] if "transcribing" in estimate
              else []),
            *([f"{flags} the likely number of flags in the second pass"]
              if "second_pass" in estimate else [])]
    lines += ["", "The high figure allows for billed costs running as far above the likely "
              "figure as they did on 9 in 10 recorded runs"
              + "".join(f", {'and ' if at == len(also) - 1 else ''}for {one}"
                        for at, one in enumerate(also))
              + ". --max-cost must be at least the high figure, and the command stops when "
              "what it has spent reaches --max-cost. Neither figure includes the agent's own "
              "model calls."]
    return "\n".join(lines)
