"""What judging a set of reports took: dollars per hundred conversations, tokens per pair, the
latency of a call and the share of the prompt read from the cache (:func:`cost`)."""
from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from evenwhen.runs import artifacts as run_artifacts


def cost(reports: Sequence[tuple[Path, Mapping[str, Any]]]) -> dict[str, Any] | None:
    """What the reports ledger and their call logs took, over the conversations they hold
    a result on. Tokens per pair is over every pair the reports hold, code's among them."""
    conversations = sum(1 for _, report in reports for episode in report["conversations"]
                        if episode.get("requirements"))
    pairs = sum(len(episode.get("requirements") or ()) for _, report in reports
                for episode in report["conversations"])
    models = [one for _, report in reports
              for one in (report.get("cost") or {}).get("models") or ()]
    if not models or not conversations:
        return None
    known = all(one.get("usd") is not None for one in models)
    prompt = sum(one.get("input_tokens") or 0 for one in models)
    seconds: list[float] = []
    for run, report in reports:
        for log in run_artifacts.call_logs(run):
            for line in log.read_text(encoding="utf-8").splitlines():
                row = json.loads(line)
                if (not row.get("trial") and row.get("latency_ms")
                        and row.get("template_version") == report.get("prompt_version")):
                    seconds.append(row["latency_ms"] / 1000)
    seconds.sort()
    return {"usd_per_100_conversations": (round(100 * sum(one.get("usd") or 0.0 for one in models)
                                                / conversations, 4) if known else None),
            "tokens_per_pair": (round((prompt + sum(one.get("output_tokens") or 0
                                                    for one in models)) / pairs)
                                if pairs else None),
            "latency_mean_seconds": (round(sum(seconds) / len(seconds), 1) if seconds else None),
            "latency_p90_seconds": (round(seconds[int(.9 * len(seconds))], 1) if seconds else None),
            "cache_read": [sum(one.get("cache_hit_tokens") or 0 for one in models), prompt]}
