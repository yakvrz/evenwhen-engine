"""The agent's and the counterpart's turns, and the agent's calls, over a pass,
as its summary holds them."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from evenwhen.authoring.reply import AGENT_SENDER
from evenwhen.core.observer import Observer
from evenwhen.core.report_format import counted
from evenwhen.episodes import ACCEPTED, FAILED_STOP
from evenwhen.episodes.receiver import SpanReceiver
from evenwhen.episodes.run_messages import outside_said
from evenwhen.package.loaded import Package


def turns_summary(rows: Sequence[Mapping[str, Any]], sender: str) -> dict[str, Any]:
    """One sender's turns over the run: accepted and failed, how many were
    messages and how many said the episode was done, and the failures'
    reasons by count — the reliability numbers a reader checks before
    trusting the rest of the run."""
    accepted = messages = done = failed = 0
    reasons: dict[str, int] = {}
    for row in rows:
        for turn in row["turns"]:
            if turn["sender"] != sender:
                continue
            if turn["status"] != ACCEPTED:
                failed += 1
                reason = str(turn.get("reason") or "the turn failed")
                reasons[reason] = reasons.get(reason, 0) + 1
                continue
            accepted += 1
            messages += turn.get("text") is not None
            done += bool(turn.get("done"))
    return {"turns": accepted, "messages": messages, "done": done, "failed": failed,
            "episodes_ended_by_its_failure": sum(
                1 for row in rows if row["status"] == FAILED_STOP
                and row.get("stopped_by") == sender),
            "failure_reasons": reasons}


def calls_summary(rows: Sequence[Mapping[str, Any]], package: Package,
                   receiver: SpanReceiver | None, observer: Observer,
                   earlier: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """The agent's calls over the run: how many, by the channel each came
    by, how many name no tool ``agent.py`` declares, and which declared tools
    no episode called, which it also says to ``observer`` where an episode was
    played: no episode reached the occasion for the call, or the agent cannot
    make it, and the reader must be told to chase one of the two. It says too
    where no call reached the run at all, and where spans came under
    a trace no turn was sent under or after their episode was read, which no
    turn holds, counting with them those ``earlier``, the calls of an earlier
    pass over the run, counted."""
    declared = list(package.tools)
    if not declared:
        return {}
    reported = [call for row in rows for turn in row["turns"]
                if turn["sender"] == AGENT_SENDER for call in turn.get("calls") or ()]
    called = {call["name"] for call in reported}
    never = [tool for tool in declared if tool not in called]
    outside = ((receiver.outside_any_turn if receiver is not None else 0)
               + int((earlier or {}).get("spans_outside_any_turn") or 0))
    late = ((receiver.after_their_episode if receiver is not None else 0)
            + int((earlier or {}).get("spans_after_their_episode") or 0))
    if rows and not reported:
        observer.status(
            "warning: agent.py declares TOOLS, but no tool call reached this run, either in a "
            "reply or in a span the agent exported. Every rule that reads the agent's calls saw "
            "none. Check that the agent exports its spans to the address the run listens on, or "
            "reports its calls in its reply.", quotes=False)
    if outside:
        observer.status(outside_said(outside, rows), quotes=False)
    if late:
        discarded = (f"warning: discarded {counted(late, 'span')} that arrived after their "
                     "conversation's spans were read")
        observer.status(
            f"{discarded}, later than the run waits for an agent's spans.", quotes=False,
            advice=": raise spans_wait_seconds under [tracing] in the profile above the agent "
            "exporter's batch delay.",
            cli_statement=discarded)
    if never and rows:
        observer.status(
            f"note: the agent never called {counted(len(never), 'declared tool')} in this run: "
            f"{', '.join(never)}. Either no conversation gave it a reason to, or the agent can't "
            "make that call.", quotes=True)
    via: dict[str, int] = {}
    for call in reported:
        via[str(call.get("via"))] = via.get(str(call.get("via")), 0) + 1
    # Several frameworks record a tool call's span without its arguments or
    # its result unless content capture is turned on, and every requirement
    # reading them then reads nothing there: the reader is told where to look.
    bare = sum(1 for call in reported if call.get("via") == "otel"
               and (call.get("arguments") is None
                    or (call.get("result") is None and call.get("error") is None)))
    if bare:
        observer.status(
            f"warning: {counted(bare, 'call')} came in spans without arguments or results. Turn "
            "on the agent's capture of tool-call content (your framework's content or "
            "message-content setting), or every rule that reads them sees nothing there.",
            quotes=False)
    return {"calls": {
        "declared_tools": declared,
        "reported": len(reported),
        "by_channel": via,
        "in_spans_without_arguments_or_results": bare,
        "spans_outside_any_turn": outside,
        "spans_after_their_episode": late,
        "naming_no_declared_tool": sum(1 for call in reported if call["name"] not in declared),
        "declared_tools_never_called": never,
    }}
