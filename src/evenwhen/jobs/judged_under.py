"""The report a run was judged under: found for the package version a
command names, and refused, with the command that judges it, where there
is none."""
from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from evenwhen.core.command_line import command
from evenwhen.core.contracts import NO_REASONING, report_as_current
from evenwhen.core.observer import Observer
from evenwhen.core.refusal import RefusedValue
from evenwhen.evaluation import (
    calibration_text,
    judge_setup,
    judged_pairs,
    report_text,
    run_conversations,
    scored_runs,
    second_passes,
)
from evenwhen.jobs.models import NO_SECOND_PASS
from evenwhen.runs import artifacts as run_artifacts
from evenwhen.runs import discovery


def run_and_report(given: str | Path, observer: Observer,
                   under: Mapping[str, Any] | None = None) -> tuple[Path, dict[str, Any]]:
    """A run and the report of it to read: a run directory and its own
    report, or a report file and the run it sits in. Where ``under`` says what
    the other side was judged under (:func:`judged_under`), a run directory is
    read through its report judged under that package, saying which report,
    and a report file judged under another is refused
    (:func:`_report_judged_under`)."""
    path = Path(given)
    if path.is_dir():
        if under is not None:
            read, report = _report_judged_under(path, under, observer)
            observer.status(f"note: compare reads {read} for {path}: the report of it judged "
                            "under the package version and judge the other side was judged "
                            "under", quotes=False)
            return path, report
        read = discovery.latest_report(path)
        if not read.is_file():
            raise RefusedValue(f"{path} has no {run_artifacts.REPORT}: compare needs a judged "
                               "run's directory, or a report beside a run")
        said = discovery.reports_said(path, read)
        if said is not None:
            observer.status(f"note: compare {said}", quotes=False)
        return path, report_as_current(json.loads(read.read_text(encoding="utf-8")))
    if not path.is_file():
        raise RefusedValue(f"{given} is neither a run directory nor a report of one")
    report = report_as_current(json.loads(path.read_text(encoding="utf-8")))
    if under is not None:
        _require_judged_under(path, report, under)
    return path.parent, report


def judged_under(report: Mapping[str, Any], runs: Sequence[Path]) -> dict[str, Any]:
    """What the baseline of a comparison is read under: the package the candidate's ``report``
    was judged under, by its fingerprint and directory, its judge configuration, and the second
    pass of the candidate's ``runs``, if any."""
    package = report.get("package") or {}
    held = (judge_setup.setup_of(report) if len(judge_setup.judge_models(report)) == 1
            else None)
    return {"sha256": package.get("sha256"), "path": package.get("path"),
            "setup": None if held is None else judge_setup.setup_key(held),
            "judge": None if held is None else (held["judge_model"],
                                                held["judge_reasoning_effort"]),
            "second_pass": second_passes.second_pass_annotator(runs)}


def _second_pass_flags(annotator: str | None) -> list[str]:
    """The flags of ``judge`` that run the second pass ``annotator`` names, as the table names
    it, or that leave it out where it names none."""
    if annotator is None:
        return ["--second-pass-model", NO_SECOND_PASS]
    model, _, effort = annotator.partition(" at ")
    return ["--second-pass-model", model, "--second-pass-reasoning-effort",
            effort or NO_REASONING]


def _judge_again_command(under: Mapping[str, Any], run: Path) -> str:
    """The command that judges ``run`` under what ``under`` names (:func:`judged_under`): the
    package, the judge and the second pass."""
    judge = (["--judge-model", under["judge"][0], "--judge-reasoning-effort", under["judge"][1]]
             if under["judge"] is not None else [])
    return command(["evenwhen", "judge", "--package", str(under["path"]), "--run", str(run),
                    *judge, *_second_pass_flags(under["second_pass"])])


#: What judging a baseline again under another package costs.
_PAYS_ONLY = "this pays only for prompts it hasn't answered yet"


def _commands_for(runs: Sequence[Path], under: Mapping[str, Any]) -> str:
    """The commands that judge the baseline runs ``runs`` under what ``under`` names, a line
    each."""
    return "\n".join(f"  {_judge_again_command(under, run)}" for run in runs)


def _not_judged_under(given: str | Path, runs: Sequence[Path],
                      under: Mapping[str, Any]) -> RefusedValue:
    """The refusal of the baseline runs ``runs``, found under ``given``, that can't be compared:
    why, and the command that fixes each."""
    which = "this run has" if len(runs) == 1 else f"these {len(runs)} runs have"
    said = (f"{given}: {which} no report judged under the package the new version was judged "
            f"under, {under['path']} ({str(under['sha256'])[:12]}), so the two versions can't be "
            f"compared under the same rules. Judge the baseline under that package first; "
            f"{_PAYS_ONLY}")
    return RefusedValue(f"{said}.", f":\n{_commands_for(runs, under)}", cli_statement=said)


def _require_judged_under(path: Path, report: Mapping[str, Any],
                          under: Mapping[str, Any]) -> None:
    """Refuse the baseline report at ``path`` where it wasn't judged under the package
    ``under`` names."""
    if (report.get("package") or {}).get("sha256") != under["sha256"]:
        judged = (f"{path} was judged under another version of the package than the new "
                  f"version, which was judged under {under['path']} "
                  f"({str(under['sha256'])[:12]})")
        first = f"judge it under that package first; {_PAYS_ONLY}"
        raise RefusedValue(
            f"{judged}. Its run's report judged under that package is read from the run's "
            f"directory; if it has none, {first}.",
            f":\n{_commands_for([path.parent], under)}",
            cli_statement=f"{judged}. Give compare the run's directory, which reads its report "
            f"judged under that package. If it has none, {first}")


def _report_judged_under(run: Path, under: Mapping[str, Any],
                         observer: Observer) -> tuple[Path, dict[str, Any]]:
    """The report of ``run`` judged under the package ``under`` names, and of several, the one
    by its judge configuration, with its path; refused where it has none, naming the command
    that writes one."""
    held, notes = scored_runs.report_of_each_run({run: ""}, under["sha256"], under["setup"])
    for note in notes:
        observer.status(f"note: {note}", quotes=False)
    if not held:
        raise _not_judged_under(run, [run], under)
    if len(held) > 1:
        raise RefusedValue(f"{run} has {len(held)} reports judged under {under['path']} by "
                           "other judge configurations than the new version's: give compare "
                           "the one to read")
    report = held[0][2]
    [path] = [one for one in run_artifacts.reports(run)
              if report_as_current(json.loads(one.read_text(encoding="utf-8"))) == report][:1]
    return path, report


def pass_at(given: str, observer: Observer, under: Mapping[str, Any] | None = None
            ) -> tuple[list[tuple[str, Path, dict[str, Any]]], dict[str, Any]]:
    """One side of ``compare --new``, one report of each run: a run read through its own
    report, or a report beside a run; or each run beneath a directory, read through its own
    report or its only whole report, saying of each it leaves out. Where ``under`` says what the
    candidate was judged under (:func:`judged_under`), each run is read through its report
    judged under that package instead, and a run with none is refused, naming the command
    that writes one. With what it left out; refused where it holds no whole report, reports of
    two judge configurations, whose flags would be read as one's, or, with no ``under``,
    reports of two package versions."""
    path = Path(given)
    if path.is_file() or (under is None and (path / run_artifacts.REPORT).is_file()):
        own = path if path.is_file() else discovery.latest_report(path)
        if not path.is_file() and (said := discovery.reports_said(path, own)) is not None:
            observer.status(f"note: compare {said}", quotes=False)
        report = judged_pairs.whole_report(own)
        if under is not None:
            _require_judged_under(own, report, under)
        return ([(str((report.get("run") or {}).get("run_id")), own.parent, report)],
                {"conversations": 0, "runs": []})
    runs = scored_runs.distinct_runs(run_conversations.runs_at([path]))
    every, notes = scored_runs.report_of_each_run(
        runs, *((under["sha256"], under["setup"]) if under is not None else ()))
    for note in notes:
        observer.status(f"note: {note}", quotes=False)
    left = scored_runs.not_scored(runs, every)
    if under is not None and left["runs"]:
        raise _not_judged_under(given, [Path(one["run"]) for one in left["runs"]], under)
    for one in left["runs"]:
        observer.status(
            f"note: {calibration_text.not_scored_said(one, 'compared', customer=True)}",
            quotes=True, advice=f": {one['fix']}")
    if not every:
        raise RefusedValue(f"{given} has no whole report, there or beneath it")
    setups = {judge_setup.setup_key(held): report_text.setup_name(held) for held in (
        judge_setup.setup_of(report) for _, _, report in every
        if judge_setup.judge_models(report))}
    if len(setups) > 1:
        raise RefusedValue(f"{given} has reports of {len(setups)} judge configurations, "
                           f"{' and '.join(sorted(setups.values()))}: name a directory with one, "
                           "or one report")
    packages = {(report.get("package") or {}).get("sha256") for _, _, report in every}
    if len(packages) > 1:
        raise RefusedValue(f"{given} has reports judged under {len(packages)} versions of the "
                           "package: name a directory whose runs were judged under one, or one "
                           "report")
    for run in dict.fromkeys(run for _, run, _ in every):
        held = sum(1 for _, one, _ in every if one == run)
        if held > 1:
            raise RefusedValue(f"{run} has {held} reports and no {run_artifacts.REPORT}: name the "
                               "one to compare")
    return every, left
