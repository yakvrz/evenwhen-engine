"""Running a package's scenarios: each selected scenario ``per_scenario``
times, one episode each, and each episode played judged.

Nothing here plays the agent or the counterpart, and nothing makes up a message: the episode is
played by the runner (``episodes/runner.py``), the agent's turns through
``agent.py``'s ``reply`` and the counterpart's by a model from its brief, on
a fresh account the scenario's body sets up. The episodes played are judged as
a run on disk is (``evaluation/judging.py``).

The counts are the run's own account of itself.

* ``requested`` — every episode the run is handed: ``per_scenario`` of each
  of the package's scenarios.
* ``planned`` — those of the scenarios this run selected, written to the
  run's planned episodes.
* ``played`` — those for which an episode was actually obtained. One fails
  to run when every attempt at it fails on Evenwhen's part, or on the
  operator's systems before the agent replied, and the run writes that
  down rather than making an episode up; one whose scenario's
  body faulted is never played, and the run summary names the fault.

Each count is a subset of the one before it, so the gap between any two names
exactly one loss and where it happened.

A run its deadline stopped says so in its receipt's ``deadline``: the
seconds it had, and how many of the planned episodes were ``not_played``,
stopped in flight or never started. After an episode the agent never
replied to, the connection to it is checked again, as ``validate
--connect`` checks it, before another episode starts; a run whose check
failed says so in its receipt's ``unreachable``: what failed, the agent or one
of the systems the package reaches, and how many of the planned episodes were
``not_played``, those in flight having finished. Resuming either (``resume``) plays those, and the
run summary then holds neither; the reports judged before it are removed
first, since they judge fewer episodes than the run will hold, and the
answers kept beside the run stay. A
deadline that passes while the run is judging stops the judging: no page is
asked after it, the answers given are kept, and no report is written.

A run held to a price limit that the next charge would pass stops before it,
and a run its caller cancels stops there (`episodes/stops.py`): while it plays,
as at its deadline, its receipt's ``price_limit`` or ``cancelled`` saying how
many planned episodes were ``not_played``, and resuming it plays those; while
it is judged, as its deadline stops the judging, and judging it again finishes
it.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from evenwhen.core.contracts import HEARING_STAGE, PLANNED_EPISODE_SCHEMA
from evenwhen.core.data import write_jsonl
from evenwhen.core.json_contracts import canonical_json, sha256_text
from evenwhen.core.observer import Observer
from evenwhen.core.price_limit import PriceLimitReached
from evenwhen.core.refusal import RefusedValue
from evenwhen.environment.states import START
from evenwhen.episodes.connection import connect_row
from evenwhen.episodes.deadline import Cancelled, Deadline
from evenwhen.episodes.planned import load_planned
from evenwhen.episodes.runner import play_episodes, publish_pass
from evenwhen.episodes.settings import Players, PlayingLimits, Spans
from evenwhen.episodes.stops import JUDGING, PLAYING, STOPPED_PART_WAY, stop_entry
from evenwhen.evaluation.agent_turns import with_agent_turns
from evenwhen.evaluation.judging import JudgingSettings, judge_run, refuse_unheard
from evenwhen.evaluation.judging_stopped import DeadlinePassed
from evenwhen.package.loaded import Package
from evenwhen.runs import artifacts as run_artifacts
from evenwhen.runs import lineage
from evenwhen.runs.evidence import read_snapshots


@dataclass(frozen=True)
class Plan:
    """What a run plays: its episodes, ``{"episode", "scenario", "number"}``; what it was asked
    for, ``{"per_scenario", "requested"}``; the scenarios it selects, None for every one; and
    whether it resumes the run played before in its directory."""

    episodes: Sequence[Mapping[str, Any]]
    asked: Mapping[str, Any]
    select: Sequence[str] | None = None
    resume: bool = False


def run_scenarios(
    *,
    package: Package,
    out_dir: str | Path,
    players: Players,
    plan: Plan,
    limits: PlayingLimits,
    judging: JudgingSettings | None = None,
    spans: Spans,
    observer: Observer,
    model_cost: Callable[[Path], Mapping[str, Any]],
    checkpoint: Callable[[Path], None] | None = None,
) -> dict[str, Any]:
    """Play every selected scenario's episodes, then judge them as ``judging`` says
    (:func:`~evenwhen.evaluation.judging.judge_run`). The ``players``' agent and counterpart
    make the turns of each, the judge answers the pages, and the brief check, where given,
    decides on each episode whether the counterpart followed its brief; without
    ``judging``, the episodes are played and nothing is judged. The audio judge hears the
    recordings where a requirement is given ``RECORDING``; a run judged on such a
    requirement with no model that hears refuses before it plays anything.

    The ``plan``'s episodes are those the run plays, in ``out_dir``, made ready for them.
    What the run does it says to ``observer``.

    The receiver of ``spans`` is where the run listens for the spans the agent exports,
    started by the caller; where it has none, it listens for none. Where the
    conversations are spoken, each episode is played as a call by the simulated caller.
    The ``limits`` bound each conversation and the run.

    Where the limits' deadline passes before every episode has finished, the run
    records what finished, its run summary says the deadline stopped it and
    how many planned episodes were ``not_played``, and nothing is judged.
    After an episode the agent never replied to, the connection to the
    agent is checked again before another episode starts, as ``validate
    --connect`` checks it (:func:`reached`); where that fails, the run
    records what finished, its receipt's ``unreachable`` says why and how
    many planned episodes were ``not_played``, and nothing is judged. Where
    ``spans`` say so, a package that declares tools stops after its first
    conversation where no span reached the run
    (:func:`~evenwhen.episodes.runner.play_episodes`): the receipt's ``no_spans``
    says how many planned episodes were ``not_played``, and nothing is judged. Where the plan
    resumes, the run in ``out_dir`` is one played before: it removes the
    reports judged of it, those a pass set aside among them, so the run's
    record of its judgings starts again, plays the planned episodes left and
    those that failed before the agent replied
    (:func:`~evenwhen.episodes.earlier_passes.remaining`),
    records the run again as one, and judges every episode it holds.
    Where the deadline passes while it judges, the judging stops, the result
    says so in ``stopped_judging``, and no report is written. Where the limits' price limit
    stops it, or the deadline's caller cancels it, while it plays or while it judges, the same,
    its run summary saying so under ``price_limit`` or ``cancelled``. ``checkpoint``, where
    given, is called with the run's directory once its conversations are recorded, before any is
    judged: a copy of the directory then is a run whose judging is yet to come. A run that
    judges nothing states what its model calls cost as ``model_cost`` gives it."""
    chosen = package.select_scenarios(plan.select)
    if not chosen:
        raise RefusedValue("no scenarios selected, so the run has nothing to test")
    if judging is not None:
        refuse_unheard(package.requirements, judging.model(HEARING_STAGE))
    out_path = Path(out_dir)
    receipt = _played_and_published(package, chosen, plan, out_path, players=players,
                                    limits=limits, spans=spans, observer=observer)
    if checkpoint is not None:
        checkpoint(out_path)
    if judging is None or any(key in receipt for key in ("deadline", "unreachable", "no_spans",
                                                         *STOPPED_PART_WAY)):
        return {"run_summary": receipt, "cost": model_cost(out_path), "artifacts": {}}
    return _judged(package, out_path, receipt, judging, observer)


def _played_and_published(package: Package, chosen: Sequence[Any], plan: Plan, out_path: Path,
                          *, players: Players, limits: PlayingLimits, spans: Spans,
                          observer: Observer) -> dict[str, Any]:
    """Plan the run afresh, or make the run at ``out_path`` ready to play again, play it,
    and record and publish the pass: the run summary once it is played."""
    planned_path = out_path / run_artifacts.PLANNED_EPISODES
    asked = plan.asked
    if plan.resume:
        receipt, playing, asked = _resumed(out_path, planned_path)
    else:
        receipt, playing = _planned_afresh(package, chosen, plan.episodes, asked, out_path,
                                           planned_path)
    played = play_episodes(
        package=package, planned_path=planned_path, run_dir=out_path, players=players,
        limits=limits, spans=spans, resume=plan.resume, publish=False,
        reach=lambda: reached(package, players.agent,
                              spoken=players.spoken),
        observer=observer)
    receipt = _receipt_after_playing(receipt, played, limits.deadline)
    _published(out_path, played["staged"], receipt, asked, playing)
    return receipt


def _judged(package: Package, out_path: Path, receipt: Mapping[str, Any],
            judging: JudgingSettings, observer: Observer) -> dict[str, Any]:
    """The played run at ``out_path`` judged (:func:`~evenwhen.evaluation.judging.judge_run`);
    where its deadline passes, its price limit stops it or its caller cancels it while it
    judges, its run summary and cost, saying so, with what the next charge ``needs`` held where
    the price limit says."""
    run = str((lineage.load_lineage(out_path) or {}).get("run_id"))
    try:
        return judge_run(package=package, run_dir=out_path, settings=judging, observer=observer)
    except DeadlinePassed:
        return {"run_summary": receipt, "cost": _whole_cost(judging, run, out_path),
                "artifacts": {}, "stopped_judging": True}
    except (PriceLimitReached, Cancelled) as reached:
        key, entry = stop_entry(reached, not_played=0, during=JUDGING)
        needs = ({"needs": {"needs_usd": reached.needs_usd, "left_usd": reached.left_usd}}
                 if isinstance(reached, PriceLimitReached) and reached.needs_usd is not None
                 else {})
        return {"run_summary": {**receipt, key: entry},
                "cost": _whole_cost(judging, run, out_path), "artifacts": {},
                "stopped_judging": key, **needs}
    except BaseException:
        # A judging pass that fails leaves the run's lineage saying what the
        # run has cost so far, its failed judging included.
        lineage.record_cost(out_path, _whole_cost(judging, run, out_path))
        raise


def _whole_cost(judging: JudgingSettings, run: str, out_path: Path) -> dict[str, Any]:
    """What the run of identifier ``run`` at ``out_path`` has cost so far, every call of it
    the judge's record holds, with the agent's turns beside it."""
    return with_agent_turns(judging.judge.cost(run, whole_run=True), out_path)


def _resumed(out_path: Path, planned_path: Path
             ) -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, Any]]:
    """The run at ``out_path`` made ready to play again: its run summary without what stopped
    it, the planned episodes at ``planned_path``, and what it was asked for; the reports judged
    of it, those a pass set aside among them, removed."""
    run_lineage = lineage.load_lineage(out_path)
    if run_lineage is None or run_lineage.get("receipt") is None:
        raise RefusedValue(f"{out_path} has no lineage.json with a run summary to resume from")
    receipt = {key: value for key, value in run_lineage["receipt"].items()
               if key not in ("deadline", "unreachable", "no_spans", *STOPPED_PART_WAY)}
    playing = load_planned(planned_path)
    asked = {"per_scenario": run_lineage["played"]["per_scenario"],
             "requested": receipt["requested"]}
    stale = run_artifacts.report_files(out_path)
    lineage.drop_artifacts(out_path, stale)
    for path in [*stale.values(), *run_artifacts.set_aside_files(out_path)]:
        path.unlink(missing_ok=True)
    if (out_path / run_artifacts.SET_ASIDE_DIR).is_dir():
        (out_path / run_artifacts.SET_ASIDE_DIR).rmdir()
    return receipt, playing, asked


def _planned_afresh(package: Package, chosen: Sequence[Any],
                    episodes: Sequence[Mapping[str, Any]], asked: Mapping[str, Any],
                    out_path: Path, planned_path: Path
                    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """A new run's planned episodes, those of ``episodes`` whose scenario is ``chosen``,
    written to ``planned_path`` once the run summary so far is recorded: the run summary,
    and the episodes it plays."""
    names = {scenario.name for scenario in chosen}
    playing = [dict(one) for one in episodes if one["scenario"] in names]
    if not playing:
        raise RefusedValue("no planned conversation uses the requested scenarios")
    # One planned episode per episode the run plays, written to
    # planned_episodes.jsonl rather than passed in memory: the runner reads
    # what it plays from disk, and a second door into it would be a second
    # definition of a valid row.
    rows = [{"schema": PLANNED_EPISODE_SCHEMA, "episode": one["episode"],
             "scenario": one["scenario"], "number": one["number"]} for one in playing]
    receipt = {
        "requested": int(asked["requested"]),
        "planned": len(rows),
        "played": 0,
        "faults": [],
        "requirements_in_scope": [one.name for one in package.requirements],
    }
    # The run summary so far, written before anything is paid for: a run whose
    # judging dies after its episodes were played can be judged again from
    # disk (`judge_run`) without playing them again.
    lineage.record_run(out_dir=out_path, receipt=receipt, package=package.identity(),
                       episodes=[one["episode"] for one in playing],
                       scenarios=[scenario.name for scenario in chosen],
                       played=_played(asked, playing))
    write_jsonl(planned_path, rows)
    return receipt, playing


def _receipt_after_playing(receipt: Mapping[str, Any], played: Mapping[str, Any],
                           deadline: Deadline | None) -> dict[str, Any]:
    """The run summary once ``played`` has been played: its faults, how many episodes it
    played, and what stopped it, where something did."""
    faults = [{"episode": one["episode"], "scenario": one["scenario"], "error": one["error"],
               "where": one["where"]} for one in played["summary"]["faulted"]]
    receipt = {**receipt, "faults": faults, "played": len(played["episodes"])}
    if played["unreachable"]:
        receipt["unreachable"] = {"error": played["unreachable"],
                                  "not_played": len(played["not_played"])}
    elif played["no_spans"]:
        receipt["no_spans"] = {"not_played": len(played["not_played"])}
    elif played["stopped_by"] is not None:
        key, entry = stop_entry(played["stopped_by"], not_played=len(played["not_played"]),
                                during=PLAYING)
        receipt[key] = entry
    elif played["not_played"] and deadline is not None:
        receipt["deadline"] = {"seconds": deadline.seconds,
                               "not_played": len(played["not_played"])}
    return receipt


def _published(out_path: Path, staged: Mapping[Path, Path], receipt: Mapping[str, Any],
               asked: Mapping[str, Any], playing: Sequence[Mapping[str, Any]]) -> None:
    """Record the pass, the files ``staged`` by where each goes, and publish it."""
    # The evidence is recorded the moment play ends, before anything is
    # judged: a judging pass that dies leaves a lineage that already holds
    # what was observed, and a later `judge` is held to it. The pass is
    # recorded, every file of it as it will stand with its run summary and what
    # it played, in one write before it is published, so publishing that
    # stops part way is finished from the record.
    named = {path: name for name, path in run_artifacts.run_files(out_path).items()}
    files = {name: (path, path) for path, name in named.items() if path.is_file()}
    files.update({named.get(goes_to, goes_to.relative_to(out_path).as_posix()):
                  (goes_to, stands_at) for goes_to, stands_at in staged.items()})
    starting = _starting_states(staged[out_path / run_artifacts.SNAPSHOTS])
    lineage.record_publishing(out_path, files, receipt=receipt,
                              played=_played(asked, playing, starting=starting))
    publish_pass(out_path, staged)


def reached(package: Package, agent: Any, *, spoken: bool) -> str:
    """Why the connection check failed, as ``validate --connect`` makes it
    (:func:`~evenwhen.episodes.connection.connect_row`), through the ``reply``
    the run reaches the agent by, ``agent``'s, or, ``spoken``, its voice channel:
    the failure's own words, which name what failed, the agent's endpoint or a hook;
    ``""`` where every step passed. A step alone would not say: the account step
    reads the records too, so it fails on either hook."""
    row = connect_row(package, reply=getattr(agent, "reply", None), spoken=spoken)
    if row["status"] == "passed":
        return ""
    failed = [one for one in row["detail"].get("steps") or () if one["status"] == "failed"]
    return (failed[-1]["error"] if failed
            else str(row["detail"].get("error") or row["detail"].get("reason")))


def _played(asked: Mapping[str, Any], playing: Sequence[Mapping[str, Any]],
            starting: Mapping[str, str | None] | None = None) -> dict[str, Any]:
    """What the run's lineage keeps of what it played: how many episodes of
    each scenario, and every episode by its scenario and number — with, once
    the episodes are held, the fingerprint of each one's observed start
    snapshot."""
    return {"per_scenario": asked["per_scenario"],
            "episodes": [{"episode": one["episode"],
                          "scenario": one["scenario"], "number": one["number"],
                          **({"starting_state_sha256": starting.get(one["episode"])}
                             if starting is not None else {})}
                         for one in playing]}


def _starting_states(snapshots: Path) -> dict[str, str]:
    """Each played episode's start snapshot, as a fingerprint, from the file
    of the run's snapshots at ``snapshots``."""
    return {str(row["episode_id"]): sha256_text(canonical_json({"state": row["state"]}))
            for row in read_snapshots(snapshots) if row.get("boundary") == START}
