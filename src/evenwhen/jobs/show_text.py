"""A run's showing as text: its summary, one conversation's transcript, and its quality metrics
(:mod:`~evenwhen.jobs.show`)."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from evenwhen.core.report_format import counted
from evenwhen.evaluation import untested
from evenwhen.evaluation.fault_score_text import flags_by_rule_lines
from evenwhen.package.metrics import section
from evenwhen.package.transcript_text import render_transcript
from evenwhen.runs import code_revision_text
from evenwhen.runs.lineage_text import the_lineage_line


def summary_text(summary: Mapping[str, Any], left: untested.Untested | None,
                 read_again: Mapping[str, Any] | None, *, customer: bool = False) -> str:
    """A run's summary as lines: what it is, whether it was judged, the models it ran on, how far
    its lineage verifies, what it did not test or detect, its conversations and its flags by rule
    read again; for a ``customer``, naming no form of a command."""
    unfinished = summary.get("unfinished_publishing")
    lineage_line = (
        f"unfinished: the last pass stopped while publishing {counted(unfinished, 'file')}"
        + ("" if customer else
           f". `evenwhen verify {summary['run_dir']}` finishes it and checks the run")
        if unfinished else the_lineage_line(summary["lineage"], summary["lineage_counts"]))
    lines = [f"run              {summary['run_id'] or '(no run ID)'}",
             f"  dir            {summary['run_dir']}",
             f"  package        {summary['package']}",
             f"  judged         {'yes' if summary['judged'] else 'no'}"]
    if "report" in summary:
        lines.append(f"  report         {summary['report']}")
    if "not_decided" in summary:
        lines.append(f"  undecided      {len(summary['not_decided'])}")
    elif "why" in summary:
        lines.append(f"  report         not read: {summary['why']}")
    if summary["models"]:
        lines.append("  models         " + "; ".join(f"{one['stage']} {one['model']}"
                                                   for one in summary["models"]))
    lines += [f"  lineage        {lineage_line}",
              f"  code           "
              f"{code_revision_text.code_revision_line(summary['code_revision'])}",
              f"  env            {code_revision_text.environment_line(summary['environment'])}"]
    if left is not None:
        lines.append(f"  {untested.HEADING.lower()}:")
        lines += [f"    {line}" for line in (left.without_commands() if customer
                                                 else left).lines()]
    lines += [f"  {'conversations' if at == 0 else '':<14} {episode['conversation_id']} "
              f"({episode['scenario']}, {episode['status']}, {episode['stop_reason']})"
              for at, episode in enumerate(summary["conversations"])]
    if read_again is not None:
        lines += ["", "\n".join(flags_by_rule_lines(read_again, "This run")).rstrip()]
    return _text(lines)


def conversation_text(run: Path, row: Mapping[str, Any], shown: Sequence[Mapping[str, Any]],
                      recordings: Mapping[str, str], offset: Any) -> str:
    """One conversation as lines: its ID, scenario and how it ended, where its recordings are,
    its clock's offset, and its transcript."""
    lines = [f"conversation  {row['episode']}",
             f"scenario      {row.get('scenario')}",
             f"status        {row.get('status')}, {row.get('stop_reason')}"]
    lines += [f"{'recording' if at == 0 else '':<13} {run / path} ({speaker})"
              for at, (speaker, path) in enumerate(recordings.items())]
    if isinstance(offset, (int, float)):
        lines.append(f"clock         the agent's clock is {offset:+.3f}s from Evenwhen's")
    return _text([*lines, "", render_transcript(shown)])


def metrics_text(metrics: Mapping[str, Any]) -> str:
    """The quality metrics' figures as the report shows them."""
    return _text(["\n".join(section(metrics)).rstrip()])


def _text(lines: Sequence[str]) -> str:
    """``lines`` as printed, each ending a line."""
    return "".join(f"{line}\n" for line in lines)
