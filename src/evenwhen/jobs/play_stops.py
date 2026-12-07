"""What a run says where it stopped short or measured nothing, and how to carry on. Each line's
statement is the line as a caller other than the command line shows it; the command line prints it
after the command's name, ``run: ``."""
from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from evenwhen.core import endings
from evenwhen.core.data import read_jsonl
from evenwhen.core.endings import ACCEPTED, COMPLETED, FAILED
from evenwhen.core.observer import Observer
from evenwhen.core.price_limit import PriceLimitReached
from evenwhen.core.report_format import counted, dollars
from evenwhen.runs import artifacts as run_artifacts


def recorded_episodes(run: str) -> list[dict[str, Any]]:
    """The episodes the run at ``run`` recorded; none where it recorded none."""
    path = Path(run) / run_artifacts.EPISODES
    try:
        return list(read_jsonl(path))
    except (OSError, ValueError):
        return []


def say_where_the_agent_failed(run: str, rows: list[dict[str, Any]], observer: Observer) -> bool:
    """Say how many of the episodes the run at ``run`` recorded, ``rows``, the agent never
    replied in, which weren't played, and how many ended on a turn the agent failed after it
    replied, each judged on what came before the failure, each with the commonest reasons; and
    whether every one did either. A run whose every episode the agent failed, as when its endpoint
    is wrong, played no conversation to its end: played alone, it fails."""
    played = len(rows)
    failed = [row for row in rows if row.get("status") != COMPLETED
              and row.get("stop_reason") == FAILED]
    never = [row for row in failed if not endings.played(row)]
    cut = [row for row in failed if endings.played(row)]
    if never:
        said = (f"none of the {counted(played, 'conversation')} in {run} was played"
                if len(never) == played else
                f"{len(never)} of the {counted(played, 'conversation')} in {run} weren't played")
        line = f"{said}: the agent never replied. {_reasons(never)}"
        observer.status(line, quotes=True, cli_statement=f"run: {line}")
    if cut:
        said = (f"all {counted(played, 'conversation')} played in {run} ended on a turn the "
                "agent failed, so none was played to its end. Each is judged" if len(cut) == played
                else f"{len(cut)} of the {counted(played, 'conversation')} played in {run} ended "
                     "on a turn the agent failed, each judged")
        line = f"{said} on what came before the failure. {_reasons(cut)}"
        observer.status(line, quotes=True, cli_statement=f"run: {line}")
    return bool(rows) and len(failed) == played


def _reasons(rows: list[dict[str, Any]]) -> str:
    """The commonest reasons the agent's turns failed in ``rows``, each with how many
    conversations it ended."""
    found: dict[str, int] = {}
    for row in rows:
        reason = next((str(turn["reason"]) for turn in row.get("turns") or ()
                       if turn.get("status") != ACCEPTED and turn.get("reason")), "")
        found[reason] = found.get(reason, 0) + 1
    shown = sorted(found.items(), key=lambda one: -one[1])[:3]
    return "Why: " + "; ".join(f"{reason[:400] or 'no reason given'} "
                               f"({counted(count, 'conversation')})" for reason, count in shown)


def say_no_episode_was_played(run: str, receipt: Mapping[str, Any], observer: Observer) -> None:
    """Why a run that holds no episode measured nothing: every planned episode failed to run, on
    Evenwhen's part or on the operator's systems before the agent replied, or was not played
    because its scenario's body faulted. Played alone, or resumed with nothing left to play, it
    fails."""
    faulted = len(receipt.get("faults") or ())
    failed = receipt["planned"] - faulted
    why = [*([f"{failed} failed to run on every attempt; each attempt's error and who it's "
              f"attributed to are in {run_artifacts.FAILED_TO_RUN}"] if failed else []),
           *([f"{faulted} not played because their scenario's code failed, as the run "
              "summary's faults say"] if faulted else [])]
    none = (f"none of the {counted(receipt['planned'], 'planned conversation')} in {run} was "
            f"played, so the run tested nothing: {', and '.join(why)}.")
    observer.status(none, quotes=True, cli_statement=f"run: {none}")


def say_the_connection_check_failed(out_dir: str, receipt: Mapping[str, Any], *, judges: bool,
                                    observer: Observer) -> None:
    """What failed where the connection check stopped the run, in the failure's own words,
    which name it, and how to resume the run."""
    unreachable = receipt["unreachable"]
    left = unreachable["not_played"]
    planned = counted(receipt["planned"], "planned conversation")
    stopped = (f"the run stopped because the connection check failed: "
               f"{unreachable['error']}. A conversation ended before the agent replied, so the run "
               "checked the connection again")
    ended = (f". It didn't play {left} of the {planned}, and those in progress finished. What "
             f"finished is recorded in {out_dir} as a whole run, and nothing was judged")
    judged = ", and judges the run" if judges else ""
    observer.status(
        f"{stopped} to the agent{ended}. Once the connection is fixed, resuming the run plays the "
        f"{left} left and any that failed before the agent replied{judged}.", quotes=True,
        advice=": `evenwhen judge`, `cost` and `verify` can read it. Once that's fixed, "
        f"`evenwhen run --resume --out-dir {out_dir}` plays the {left} left and any that failed "
        f"before the agent replied{judged}.",
        cli_statement=f"run: {stopped}, as `validate --connect` does{ended}")


def say_no_span_reached_it(out_dir: str, package: str, endpoint: str,
                           receipt: Mapping[str, Any], observer: Observer) -> None:
    """Why the run stopped after one conversation, what to set, and how to carry on without
    spans. ``endpoint`` is where the run listened for them."""
    stopped = (
        f"the run stopped after its first conversation because no span from the agent "
        f"reached it. {package} declares tools, and without spans every rule that reads a tool "
        "call would say it did not come up, so it didn't play the other "
        f"{receipt['no_spans']['not_played']} of the "
        f"{counted(receipt['planned'], 'planned conversation')} and judged nothing")
    observer.status(
        f"{stopped}. For a rule to read a tool call, the agent has to export its spans and join "
        "the trace in each turn's traceparent header.", quotes=True,
        advice=f". Set OTEL_EXPORTER_OTLP_ENDPOINT={endpoint.removesuffix('/v1/traces')} in the "
        "agent's environment, have it join the trace in each turn's traceparent header, restart "
        "it, and run this command again with --force, which moves this run aside. If the agent's "
        "exporter sends late, raise --spans-wait-seconds. If you know your agent exports no "
        "spans, pass --allow-no-spans: `evenwhen run --resume --allow-no-spans --out-dir "
        f"{out_dir}` plays the rest of this run.", cli_statement=f"run: {stopped}")


def say_the_deadline_stopped_it(out_dir: str, receipt: Mapping[str, Any], *, judges: bool,
                                observer: Observer) -> None:
    """What happened when the run's deadline passed, and how to resume it."""
    deadline = receipt["deadline"]
    left = deadline["not_played"]
    passed = ("passed before every planned conversation was played, and the run stopped there. "
              f"It didn't play {left} of the {counted(receipt['planned'], 'planned conversation')}"
              ", and any in progress were stopped and not kept. What finished is recorded in "
              f"{out_dir} as a whole run, and nothing was judged")
    judged = ", and judges the run" if judges else ""
    charged = "A call in progress at the deadline may have been charged, and isn't in any call log."
    observer.status(
        f"the run's {deadline['seconds']:g}s deadline {passed}. {charged} Resuming the run plays "
        f"the {left} left{judged}.", quotes=False,
        advice=": `evenwhen judge`, `cost` and `verify` can read it. `evenwhen run --resume "
        f"--out-dir {out_dir}` plays the {left} left, with a --deadline-seconds long enough for "
        f"them{judged}. {charged}",
        cli_statement=f"run: the {deadline['seconds']:g}s limit from --deadline-seconds {passed}")


def what_it_needs(reached: PriceLimitReached | None) -> str:
    """What the charge a price limit stopped needs held, what the limit left of it and the least
    limit that holds it, as a clause that follows the limit; nothing where they aren't known."""
    least = reached.least_limit_usd() if reached is not None else None
    if reached is None or least is None:
        return ""
    return (f" (it needs ${reached.needs_usd:.2f} held, its fee and the most its model call can "
            f"cost, the limit leaves ${max(reached.left_usd or 0.0, 0.0):.2f}, and a limit of at "
            f"least ${least:.2f} holds it)")


def say_the_price_limit_stopped_it(out_dir: str, receipt: Mapping[str, Any],
                                   observer: Observer,
                                   reached: PriceLimitReached | None = None) -> None:
    """What happened when the next charge would have taken what this run is charged over its
    limit, what that charge needs where ``reached`` says, and how to finish it."""
    stopped = receipt["price_limit"]
    needs = what_it_needs(reached)
    set_at, printed = dollars(stopped["usd"]), f"${stopped['usd']:.2f}"
    if stopped["during"] == "playing":
        left = stopped["not_played"]
        over = "the next charge would have taken what this run is charged over its"
        rest = (f"limit{needs}, so the run stopped there. It didn't play {left} of the "
                f"{counted(receipt['planned'], 'planned conversation')}, and any in progress were "
                f"stopped and not kept. What finished is recorded in {out_dir}, and nothing was "
                f"judged. Resuming the run with a higher limit plays the {left} left and judges "
                "it.")
        observer.status(f"{over} {set_at} {rest}", quotes=False,
                        cli_statement=f"run: {over} {printed} {rest}")
        return
    over = "the next prompt would have taken what this run is charged over its"
    rest = (f"limit{needs}, so judging stopped there: no more prompts were sent and no report was "
            f"written. Every conversation is recorded in {out_dir}, and the answers so far are "
            f"kept beside it in {run_artifacts.ANSWERS}. Judging it again with a higher limit "
            "finishes the judging, paying only for prompts not answered yet.")
    observer.status(f"{over} {set_at} {rest}", quotes=False,
                    cli_statement=f"run: {over} {printed} {rest}")


def say_it_was_cancelled(out_dir: str, receipt: Mapping[str, Any], observer: Observer) -> None:
    """What happened when the run's caller cancelled it or Evenwhen's service failed, in the
    words its summary records, and how to finish it."""
    stopped = receipt["cancelled"]
    if stopped["during"] == "playing":
        left = stopped["not_played"]
        cancelled = (f"the run stopped ({stopped['reason']}). It didn't play {left} of the "
                     f"{counted(receipt['planned'], 'planned conversation')}, and any in "
                     f"progress were stopped and not kept. What finished is recorded in "
                     f"{out_dir}, and nothing was judged. Resuming the run plays the {left} left "
                     "and judges it.")
        observer.status(cancelled, quotes=False, cli_statement=f"run: {cancelled}")
        return
    cancelled = (f"the run stopped while it was judged ({stopped['reason']}): no more "
                 "prompts were sent and no report was written. Every conversation is recorded "
                 f"in {out_dir}, and the answers so far are kept beside it in "
                 f"{run_artifacts.ANSWERS}. Judging it again finishes the judging, paying only "
                 "for prompts not answered yet.")
    observer.status(cancelled, quotes=False, cli_statement=f"run: {cancelled}")
