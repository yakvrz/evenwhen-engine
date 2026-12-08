"""The markdown surface of the stage artifacts: pure renderers from a stage's
already-built report mapping to its human-readable `.md` sibling.

Rendering is a separate concern with no business deciding anything, so it lives
here rather than inside the engine that produced the report. A renderer must stay a pure
function of the report it is handed — it adds no answers, reads no other
artifacts, and never recomputes a number the report already carries.
"""
from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from evenwhen.core.contracts import NO_REASONING
from evenwhen.core.report_format import counted


def write_episodes_summary_markdown(path: Path, summary: Mapping[str, Any]) -> None:
    """Render the episodes' summary to markdown (``episodes_summary.md``)."""
    lines = [
        "# Conversations",
        "",
        f"- package: {summary['package_name']}",
        f"- conversations: {summary['episodes']}",
        f"- failed to run: {summary['failed_to_run']}",
        f"- not played, their scenario faulted: {len(summary['faulted'])}",
    ]
    agent, counterpart = summary["agent"], summary["simulated_user"]
    lines.append(f"- the agent, version {agent.get('agent_version') or '(unnamed)'}: "
                 f"{counted(agent['turns'], 'turn')}, {agent['failed']} failed")
    effort = (counterpart.get("provider") or {}).get("reasoning_effort") or NO_REASONING
    reasoned = ", without reasoning" if effort == NO_REASONING else f", reasoning at {effort}"
    lines.append(f"- the simulated user, played by the model {counterpart.get('model')}{reasoned}: "
                 f"{counted(counterpart['turns'], 'turn')}, {counterpart['failed']} failed")
    calls = agent.get("calls")
    if calls:
        lines.append(f"- the agent's calls: {calls['reported']}, "
                     f"{calls['naming_no_declared_tool']} naming no tool agent.py declares")
        never = calls.get("declared_tools_never_called") or []
        if never:
            lines.extend([
                "",
                "## Declared tools the agent never called",
                "",
                "> Either no conversation reached the occasion for that call, or the agent cannot "
                "perform it. Nothing else in this run distinguishes the two.",
                "",
                *(f"- {tool}" for tool in never),
            ])
    for name, turns in (("the agent", agent), ("the simulated user", counterpart)):
        reasons = turns.get("failure_reasons") or {}
        if not reasons:
            continue
        lines.extend(["", f"## Failed turns of {name}", ""])
        lines += [f"- {count} x {reason}" for reason, count in sorted(reasons.items())]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
