"""A judging pass over a run's conversations, and what it says when it is done."""
from __future__ import annotations

import contextlib
import json
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from evenwhen.authoring.reply import AGENT_SENDER
from evenwhen.authoring.values import records_misfits
from evenwhen.core.contracts import CITATIONS_FILE
from evenwhen.core.data import read_jsonl
from evenwhen.core.model_clients import ModelClients
from evenwhen.core.observer import Observer
from evenwhen.core.refusal import as_refusal
from evenwhen.core.report_format import counted
from evenwhen.episodes.deadline import Deadline
from evenwhen.evaluation import judge_setup, report_readers, report_text, untested
from evenwhen.evaluation.judging import JudgingSettings, judge_run
from evenwhen.evaluation.results_figures import answers_undecided, not_played_planned
from evenwhen.evaluation.results_run import read_run, second_pass_held
from evenwhen.jobs.models import (
    Judges,
    JudgingModels,
)
from evenwhen.jobs.services import JudgeAsked, Services
from evenwhen.package.citations import AGENTS_INSTRUCTIONS, not_in_the_instructions
from evenwhen.package.loaded import Package
from evenwhen.package.recorded import Recorded
from evenwhen.runs import artifacts as run_artifacts
from evenwhen.runs import lineage, lineage_schema


@dataclass(frozen=True)
class PassSetup:
    """What a judging pass works with: the models it names, the clients that reach them, where
    it says what it does, the folder of recorded runs its estimate learns from, None for none,
    how many calls it makes at a time, its deadline, with what its caller asks to stop it
    sooner, the rules it judges, None for every one; and the services it uses
    (:class:`~evenwhen.jobs.services.Services`)."""

    settings: Judges
    clients: ModelClients
    observer: Observer
    recorded_runs: Path | None
    at_once: int
    deadline: Deadline | None = None
    only: Sequence[str] | None = None
    services: Services = field(kw_only=True)


def what_the_report_states(run: str | Path, result: Mapping[str, Any]
                           ) -> tuple[dict[str, Any], untested.Untested | None]:
    """What a judged run's summary states of its report, the run at ``run``: everything not
    decided and what the run did not test (`evaluation/untested.py`); nothing where the run was
    not judged. Beside it, the list of what the run did not test, None where it was not
    judged."""
    if "not_decided" not in result:
        return {}, None
    left = untested.of_run(run, result)
    return {"not_decided": result["not_decided"], **left.as_json()}, left


def say_what_the_report_states(rendered: Path, result: Mapping[str, Any],
                               left: untested.Untested, observer: Observer) -> None:
    """Say, of a report written to ``rendered``: what the run did not test, ``left``
    (:func:`what_the_report_states`), each with what deals with it; and how many breaches it
    holds, how many answers it left undecided, as its summary counts them, and how many planned
    conversations were not played, each named in ``rendered``."""
    undecided = answers_undecided(result)
    unplayed = len(not_played_planned(result))
    observer.status(f"{untested.HEADING.lower()}:", quotes=False)
    for line in left.messages():
        observer.status(f"  {line.statement}", quotes=True, advice=line.advice,
                        cli_statement=f"  {line.cli_statement or line.statement}")
    left = [f"{counted(undecided, 'answer')} undecided",
            *([f"{counted(unplayed, 'conversation')} not played"] if unplayed else [])]
    observer.status(f"report: {_flags_counted(rendered.parent, result)}; {' and '.join(left)}, "
                    f"each named in {rendered}", quotes=False)


def _flags_counted(run: Path, result: Mapping[str, Any]) -> str:
    """How many flags the report ``result`` of the run at ``run`` counts, as its rendering does:
    after the run's second pass, where it has one, with how many that pass rejected."""
    kept_by, answers, _ = (None, None, ()) if result.get("sample") else second_pass_held(run,
                                                                                      result)
    if kept_by is None:
        return counted(report_readers.breaches_in(result), "flag")
    counts = read_run(run, result, kept_by=kept_by, answers=answers).now
    return f"{counted(counts.flags, 'flag')}, after the second pass rejected {counts.rejected:,}"


def say_the_deadline_stopped_the_judging(command: str, seconds: float, run: str | Path,
                                         package: str, observer: Observer) -> None:
    """What playing and judging say alike where their deadline passed while they judged, and
    how the judging is finished; the command line prints it after ``command``, the command's
    name."""
    stopped = ("passed during judging, and judging stopped there: no more prompts were sent and "
               f"no report was written. Every conversation is recorded in {run}, and the answers "
               f"so far are kept beside it in {run_artifacts.ANSWERS}")
    paying = "paying only for prompts not answered yet."
    observer.status(
        f"the {seconds:g}s deadline {stopped}. Judging the run again finishes the "
        f"judging, {paying}", quotes=False,
        advice=f". `evenwhen judge --package {package} --run {run} --max-cost <usd>` finishes the "
               f"judging, {paying}",
        cli_statement=f"{command}: the {seconds:g}s deadline {stopped}")


def judging_pass(setup: PassSetup, package: Package, run_path: Path, models: JudgingModels,
                 estimate: Mapping[str, Any], selection: Mapping[str, Any] | None = None, *,
                 readings: Path | None = None,
                 judged_rows: list[tuple[Mapping[str, Any], Recorded]] | None = None
                 ) -> dict[str, Any]:
    """One judging pass by ``models``: its run judged and what it wrote recorded. A pass the
    deadline stops raises :class:`~evenwhen.evaluation.judging_stopped.DeadlinePassed`; one its
    caller stops, :class:`~evenwhen.episodes.deadline.Cancelled`. A judging again and a run's
    second pass (``readings``, its table of readings) judge by this alike. ``judged_rows``
    are the run's episodes as its estimate built them
    (:func:`~evenwhen.evaluation.estimate_request.judged_rows_of`)."""
    settings, observer = setup.settings, setup.observer
    judge_model = models.judge
    judge = setup.services.judge(JudgeAsked(setup.clients, settings, models, run_path,
                                            setup.at_once, second_pass=readings is not None,
                                            key_at_once=False))
    chosen = selection["id"] if selection is not None else None
    with judging_recorded(run_path, judge_model, settings.judge_reasoning_effort,
                          selection=chosen):
        try:
            result = judge_run(package=package, run_dir=run_path,
                               settings=JudgingSettings(judge, readings=readings,
                                                        deadline=setup.deadline),
                               only=setup.only, selection=selection,
                               recorded_episodes={str(row["episode"]): recorded
                                                  for row, recorded in judged_rows or ()},
                               observer=observer)
        except ValueError as exc:
            raise as_refusal(exc) from exc
    lineage.record_artifacts(run_path, run_artifacts.run_files(run_path),
                             rewritten=run_artifacts.judging_files(
                                 run_path, judge_model, settings.judge_reasoning_effort,
                                 selection=chosen))
    setup.services.estimates(setup.recorded_runs, run_path).passed(
        str(result["run"]["run_id"]), result["judgings"][-1]["judged_at"], estimate)
    say_where_no_reasoning_was_reported(result["cost"], observer)
    return result


def say_judged(run_path: Path, result: Mapping[str, Any], observer: Observer,
               second_pass: Mapping[str, Any] | None = None) -> None:
    """Where a judging wrote its report, its run summary, cost, artifacts, what the report
    states and what its ``second_pass`` came to, as JSON output, and what the report states
    (:func:`say_what_the_report_states`)."""
    say_what_was_set_aside(run_path, result, observer)
    written = result["artifacts"]
    observer.status(f"wrote {run_path / written['rendered']} and {run_path / written['report']}",
                    quotes=False)
    if result.get("beside"):
        beside = (f"note: this report is beside the run's {run_artifacts.REPORT_RENDERED}, which "
                  f"stays as it was, because {result['beside']}")
        observer.status(
            f"{beside}. What reads the run's report reads its latest one, this one; the earlier "
            f"one is {run_path / run_artifacts.REPORT}.", quotes=False,
            advice=". Given the run's directory, `show`, `report` and `compare` read its "
            f"latest report, this one; give them {run_path / run_artifacts.REPORT} to read the "
            "earlier one. `recheck --package` checks the report judged under the package it's "
            "given.", cli_statement=beside)
    say_what_was_recorded(result, observer)
    stated, left = what_the_report_states(run_path, result)
    observer.output(json.dumps({"run_dir": str(run_path), "run_summary": result["run_summary"],
                                "cost": result["cost"], "artifacts": written, **stated,
                                **({"second_pass": second_pass}
                                   if second_pass is not None else {})},
                               sort_keys=True))
    if left is not None:
        say_what_the_report_states(run_path / written["rendered"], result, left, observer)


def say_what_was_recorded(result: Mapping[str, Any], observer: Observer) -> None:
    """How many answers a judging appended to the table of readings, by who gave them."""
    held = result.get("recorded") or {}
    for reader, count in (held.get("by_reader") or {}).items():
        observer.status(f"recorded {counted(count, 'answer')} by {reader} in {held['table']}",
                        quotes=False)


def say_what_was_set_aside(run_path: Path, result: Mapping[str, Any],
                           observer: Observer) -> None:
    """Where judging part of a run could not build on the report already at its destination,
    so judged every rule in full, which report and where it is kept."""
    if "set_aside" in result:
        held = result["set_aside"]
        observer.status(f"note: the earlier report, {run_path / held['report']}, is kept as "
                        f"{run_path / held['kept']}", quotes=False)


def say_where_the_snapshots_do_not_fit(run_path: Path, package: Package,
                                       observer: Observer) -> None:
    """Warn, by the field, where the run's snapshots do not fit ``RECORDS``
    as it stands, as when ``RECORDS`` changed after the run, or the agent left
    a value it did not foresee: a requirement reads them as they were taken,
    and its code faults where it reads a field they don't hold."""
    snapshots = [row["state"] for row in read_jsonl(run_path / run_artifacts.SNAPSHOTS)]
    for said, count in records_misfits(snapshots, package.records).items():
        observer.status(f"warning: {count} of the run's {counted(len(snapshots), 'snapshot')} "
                        f"don't fit RECORDS as it is now, {said}", quotes=True)


def say_where_a_cited_passage_is_not_in_the_instructions(run_path: Path, package: Package,
                                                         observer: Observer) -> None:
    """Warn, once for each rule, where its citation of the agent's instructions quotes a passage
    that isn't whole units of any instructions the run's agent turns recorded. The load can't check
    these, since the instructions come from the agent as it runs."""
    if not any(one["document"] == AGENTS_INSTRUCTIONS for one in package.citations.values()):
        return
    told = [turn["instructions"] for row in read_jsonl(run_path / run_artifacts.EPISODES)
            for turn in row.get("turns") or ()
            if turn.get("sender") == AGENT_SENDER and isinstance(turn.get("instructions"), str)
            and turn["instructions"].strip()]
    for rule, passage in not_in_the_instructions(package.citations, told):
        observer.status(
            f"warning: {CITATIONS_FILE}: the citation of {rule} quotes {passage!r} from "
            f"{AGENTS_INSTRUCTIONS}, "
            + ("and none of the instructions this run's agent turns recorded has it as whole "
               "sentences, list items, headings or table rows. Copy the passage from the "
               "instructions as they're written now" if told else
               "and no agent turn of this run recorded its instructions, so it couldn't be "
               "checked"), quotes=True)


@contextlib.contextmanager
def judging_recorded(run: Path, judge_model: str, reasoning_effort: str, *,
                     selection: str | None = None) -> Iterator[None]:
    """Record what a judging pass wrote when it fails part way: the answers
    it paid for, and the judge's calls, ``judge_model`` the judge, ``selection`` the selection that
    puts its report beside the run's own. The run then audits as what it holds,
    and the next pass is held to those files like every other. Where the run
    does not hold what it recorded, as when a pass died while it was
    publishing its episodes, nothing is recorded, and the failure is raised
    as it was."""
    try:
        yield
    except BaseException:
        if lineage_schema.load_lineage(run) is not None:
            judged = run_artifacts.judging_files(run, judge_model, reasoning_effort,
                                                 selection=selection)
            with contextlib.suppress(ValueError):
                lineage.record_artifacts(run, judged, rewritten=judged)
        raise


def say_where_no_reasoning_was_reported(cost: Mapping[str, Any], observer: Observer) -> None:
    for judge in judge_setup.reasoning_not_reported(cost):
        observer.status(f"warning: {judge}: {report_text.NO_REASONING_REPORTED}", quotes=False)
