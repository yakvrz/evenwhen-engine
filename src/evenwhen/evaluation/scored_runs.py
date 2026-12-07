"""The runs a scoring or a comparison is given, and the reports of them it scores: each run once
(:func:`distinct_runs`), every whole report of each (:func:`whole_reports`) or one report of each
(:func:`report_of_each_run`), and those that add nothing (:func:`not_scored`).

Figures stated together rest on one version of Evenwhen, which must have played every run and
judged every report (:func:`refuse_mixed_versions`), and a report names that version
(:func:`system`).

**What is not scored is named.** A run ``calibrate`` is given that holds no whole
report, or none judged under the package it names, adds nothing to the figures: it is
named beside them with how many conversations it holds, and the fault it plants
(:func:`not_scored`).
"""
from __future__ import annotations

import json
import shlex
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from evenwhen.core.contracts import READABLE_REPORT_SCHEMAS, REPORT_SCHEMA, report_as_current
from evenwhen.core.data import read_jsonl
from evenwhen.core.refusal import RefusedValue
from evenwhen.evaluation import versions
from evenwhen.evaluation.judge_setup import judge_models, setup_key, setup_of
from evenwhen.evaluation.report_readers import pending
from evenwhen.evaluation.report_text import setup_name
from evenwhen.evaluation.second_passes import second_pass_ids
from evenwhen.runs import artifacts as run_artifacts
from evenwhen.runs import code_revision_text, lineage


def distinct_runs(runs: Sequence[str | Path]) -> dict[Path, str]:
    """Each run by its id, as its lineage names it. A run named twice — by
    two spellings of its path, or as a copy of itself — is refused, naming
    both, since its outcomes would be counted twice."""
    if not runs:
        raise RefusedValue("a calibration needs at least one run", ": pass --run",
                           cli_statement="calibrate needs at least one run")
    named: dict[str, Path] = {}
    for run in runs:
        held = lineage.load_lineage(run)
        if held is None or not held.get("run_id"):
            raise RefusedValue(f"{run} has no {run_artifacts.LINEAGE} with its run ID")
        run_id = str(held["run_id"])
        if run_id in named:
            raise RefusedValue(f"{named[run_id]} and {run} are the same run, {run_id}: pass each "
                               "run once")
        named[run_id] = Path(run)
    return {path: run_id for run_id, path in named.items()}


def whole_reports(runs: Mapping[Path, str]) -> tuple[list[tuple[str, Path, dict[str, Any]]],
                                                     list[str]]:
    """Every whole report of the runs, each ``(run_id, its directory, the
    report)``, and each one left out, and why. A report of a run's second pass is none of them:
    it says which of the run's flags count, and is read through its label table."""
    found, notes = [], []
    for run, run_id in runs.items():
        held, said = _whole_reports_of(run)
        found += [(run_id, run, report) for _, report in held]
        notes += said
    return found, notes


def report_of_each_run(runs: Mapping[Path, str], package: str | None = None,
                       setup: tuple[Any, ...] | None = None
                       ) -> tuple[list[tuple[str, Path, dict[str, Any]]], list[str]]:
    """One whole report of each run, as :func:`whole_reports` gives them, and each report left
    out, and why. Where ``package`` names a package's fingerprint, the report judged under it,
    and of several, the one judged under the judge configuration ``setup`` names; otherwise the
    run's own report where it holds one, or its only whole report. A run that holds none of
    these gives nothing, and :func:`not_scored` names it. A run with several and no way to choose
    between them gives each, for the caller to refuse."""
    found, notes = [], []
    for run, run_id in runs.items():
        held, said = _whole_reports_of(run)
        notes += said
        if package is not None:
            held = [one for one in held if (one[1].get("package") or {}).get("sha256") == package]
            alike = [one for one in held if setup is not None and len(judge_models(one[1])) == 1
                     and setup_key(setup_of(one[1])) == setup]
            held = alike if len(alike) == 1 else held
        elif len(held) > 1:
            own = [one for one in held if one[0].name == run_artifacts.REPORT]
            held = own or held
        found += [(run_id, run, report) for _, report in held]
    return found, notes


def _whole_reports_of(run: Path) -> tuple[list[tuple[Path, dict[str, Any]]], list[str]]:
    """Every whole report of the run with its path, and each one left out, and why."""
    found, notes = [], []
    second_pass = second_pass_ids(run)
    for path in run_artifacts.reports(run):
        report = report_as_current(json.loads(path.read_text(encoding="utf-8")))
        if report.get("sample") in second_pass:
            continue
        if report.get("schema") not in READABLE_REPORT_SCHEMAS or pending(report):
            notes.append(f"{path} isn't a complete {REPORT_SCHEMA} report, so it isn't "
                         "measured")
            continue
        found.append((path, report))
    return found, notes


def not_scored(runs: Mapping[Path, str], judged: Sequence[tuple[str, Path, Mapping[str, Any]]],
               fingerprint: str | None = None, package: str | None = None) -> dict[str, Any]:
    """Each of ``runs`` that adds nothing, by its directory and id: one that holds no report
    of ``judged``, each ``(run_id, its directory, a whole report)``, or, where ``fingerprint``
    names a package version, none judged under it; ``why`` it does not and the command that
    would ``fix`` it, judging it under ``package`` where named; how many ``conversations`` it
    holds, and the ``fault`` its agent declares, by its version, or null; and how many
    ``conversations`` those are in all."""
    whole = {run_id for run_id, _, _ in judged}
    scored = {run_id for run_id, _, report in judged
              if fingerprint is None or (report.get("package") or {}).get("sha256") == fingerprint}
    left = []
    for run, run_id in runs.items():
        if run_id in scored:
            continue
        agent = ((lineage.load_lineage(run) or {}).get("config") or {}).get("agent") or {}
        apart = run_id in whole
        command = (f"evenwhen judge --package "
                   f"{'<package>' if package is None else shlex.quote(package)} "
                   f"--run {shlex.quote(str(run))}")
        left.append({"run": str(run), "run_id": run_id,
                     "why": "was judged under another package version" if apart
                            else "has no complete report",
                     "fix": (f"judge it again under this version with `{command}`, with the "
                             "models it was judged by" if apart
                             else f"judge it with `{command}`"),
                     "conversations": sum(1 for _ in read_jsonl(run / run_artifacts.EPISODES)),
                     "fault": agent.get("agent_version") if agent.get("mutant") else None})
    return {"conversations": sum(one["conversations"] for one in left), "runs": left}


def system(reports: Sequence[tuple[Path, Mapping[str, Any]]],
            setup: Mapping[str, Any]) -> dict[str, Any]:
    """The one version of Evenwhen that judged ``reports`` (:func:`refuse_mixed_versions`): its
    version and commit, as the lineage of the first records its judging, the judge's prompt
    version, and the judge configuration ``setup``."""
    run, report = reports[0]
    judging = lineage.judging_of(lineage.load_lineage(run) or {}, report) or {}
    return {"evenwhen_version": str(judging.get("evenwhen") or "not recorded"),
            "prompt_version": str(report.get("prompt_version")),
            "setting": setup_name(setup),
            "commit": code_revision_text.commit_said(judging.get("code_revision"))}


def refuse_mixed_versions(judged: Sequence[tuple[str, Path, Mapping[str, Any]]],
                          package: str | None = None, *, second_pass: bool = True) -> None:
    """Refuse the reports ``judged``, each ``(run_id, its directory, a whole report)``, unless
    one version of Evenwhen played every run and judged every report
    (:func:`~evenwhen.evaluation.versions.refuse_mixed`), the commands it names judging under
    ``package`` where it is given; each run's own second pass among how it was judged where
    ``second_pass``, as where its flags are counted through it. Each judge configuration's
    figures stand apart, so the models of the judging are compared within one configuration,
    and everything else across them all."""
    held = Counter(run for _, run, _ in judged)
    setups: dict[str, Any] = {}
    found = []
    for _, run, report in judged:
        one = setup_of(report) if len(judge_models(report)) == 1 else None
        name = (str(run) if held[run] == 1 or one is None
                else f"{run} ({setup_name(one)})")
        setups[name] = setup_key(one) if one is not None else None
        found.append(versions.judged(run, report, name=name, second_pass=second_pass))
    versions.refuse_mixed(found, package=package, within=lambda version: setups[version.name])
