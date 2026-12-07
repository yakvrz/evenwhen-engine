"""Validating a package version: what its judging was measured at, on what was
built and in agreement with each reader named (`evaluation/judging_error.py`); a cause for every
disagreement (`evaluation/causes.py`); the version's validation report
(`evaluation/validation_text.py`); and the operator's approval of it (`evaluation/approvals.py`).

What is read comes from the table of readings (`evaluation/readings.py`), tied
to the conversation and the requirement, so a reading stands on every run that
holds that conversation, judged in those words. Rewriting a statement changes
its digest, so a reading made before it no longer stands, and the flag is read
again. A reading never changes a verdict, an outcome or a catch: a
flag a reading finds no breach goes back through its cause, and stays a flag.
Every reader named stands apart and no reader overrides another, so a pair two
readers answered is listed under each, naming who read it
(:class:`~evenwhen.evaluation.readings.Readings`).

The validation report sets out, for a package version, in one place: each
requirement left ambiguous, whose statement to clarify; each reading that left
a pair open; its coverage, each requirement's judged episodes and those it came up
on; what its judging was measured at, under each judge configuration; and its
disagreements, each with its cause. ``calibrate`` makes it of the runs it is
given; it calls no model.

A requirement holds all the meaning, so clarifying one is rewriting its statement.
An outcome of ambiguous rests on words that bear two readings, on one of which the
agent kept the requirement and on the other broke it. Outcomes whose readings rest
on the same words, in the same place, for the same requirement, are one thing to
clarify; nothing else is grouped, since only those words tell code that two cases
are one. Whoever owns the requirement picks a reading, the statement is rewritten
to say it, and the changed requirement alone is judged again, since a page is
asked anew only where it changed.

The table of readings, the causes and the approvals are records kept of the package's versions,
each at the path its caller gives (:class:`~evenwhen.evaluation.package_records.PackageRecords`),
and no part of its fingerprint.
"""
from __future__ import annotations

import os
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from evenwhen.core.contracts import (
    AMBIGUOUS,
    BREACH,
    CANT_TELL,
    DID_NOT_COME_UP,
    NO_BREACH,
)
from evenwhen.core.quotes import folded_label
from evenwhen.core.refusal import RefusedValue
from evenwhen.evaluation.ambiguous_readings import interpretations_of
from evenwhen.evaluation.causes import MUTANT, PAIR, key_of, pair_on_a_run, read_causes
from evenwhen.evaluation.fault_score import mutation_score
from evenwhen.evaluation.judge_setup import readers_of, setup_of, setup_parts
from evenwhen.evaluation.judged_pairs import judged_pairs
from evenwhen.evaluation.judging_error import judging_error
from evenwhen.evaluation.package_files import approval_of
from evenwhen.evaluation.package_records import PackageRecords
from evenwhen.evaluation.readings import Read, Readings
from evenwhen.evaluation.report_readers import came_up, row_for
from evenwhen.evaluation.report_text import setup_name
from evenwhen.evaluation.scored_runs import refuse_mixed_versions
from evenwhen.evaluation.scored_runs import whole_reports as every_whole_report

#: A package version's validation, as ``calibrate --json`` prints it.
VERSION_VALIDATION_SCHEMA = "evenwhen.version_validation.v10"


def readings_on(reads: Readings, judged: Sequence[tuple[str, Path, Mapping[str, Any]]]
                ) -> dict[tuple[str, str, str, str], list[Read]]:
    """What each reader ``reads`` reports holds on each pair of the reports ``judged``, each
    ``(run_id, its directory, the report)``, by the report's judge configuration, its run, its
    episode and its requirement: the table says which conversation and which words, and a
    report says which of its pairs those are, and whose own answers they are not."""
    held: dict[tuple[str, str, str, str], list[Read]] = {}
    for run_id, run, report in judged:
        own, named = readers_of(report), setup_name(setup_of(report))
        for pair in judged_pairs(run, report):
            found = reads.on((pair.conversation, pair.requirement), run_id, own)
            if found:
                held[named, run_id, str(pair.episode["conversation_id"]),
                     pair.row["requirement"]] = found
    return held


def _flags(report: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Each flag of a report, an outcome of a breach and no other, by its pair,
    with its scenario and who decided it."""
    run_id = str(report["run"]["run_id"])
    return [{"run_id": run_id, "conversation_id": episode["conversation_id"],
             "scenario": episode["scenario"],
             "requirement": row["requirement"], "decided_by": row.get("decided_by")}
            for episode in report["conversations"] for row in episode.get("requirements") or ()
            if row["outcome"] == BREACH]


def validation(package: Mapping[str, Any], requirements: Sequence[str],
               reports: Sequence[tuple[str, Mapping[str, Any]]],
               figures: Sequence[Mapping[str, Any]], folders: Mapping[str, str],
               standing: Mapping[tuple[str, str, str, str], Sequence[Read]],
               records: PackageRecords) -> dict[str, Any]:
    """The validation of the package version ``package``, its identity
    gives, its approvals and causes read where ``records`` says: whether it is approved; each
    requirement to clarify and each reading that left a pair open (:func:`_left_open`); its
    coverage over the reports of runs of the unchanged agent among ``reports``, each ``(run_id,
    report)`` a whole report judged under it, ``requirements`` in the
    package's order; what its judging was measured at, ``figures``, each
    judge configuration's (:func:`judging_error`); and, under each judge configuration,
    every disagreement, a flag read as no breach or a planted fault not caught,
    with its cause, where one stands, by the readers ``standing`` holds
    (:func:`readings_on`), each named. Each names its run by its id and by its folder,
    ``folders`` by run id, relative to the package's directory, so whoever reads it finds the
    conversation."""
    causes = read_causes(records.causes)
    unchanged = [(run_id, report) for run_id, report in reports if report.get("mutant") is None]
    setups = [_setup_disagreements(entry, reports, standing, causes, folders,
                                   package["sha256"]) for entry in figures]
    without = {key_of(one) for entry in setups for one in (*entry["flags"], *entry["mutants"])
               if one["cause"] is None}
    return {"schema": VERSION_VALIDATION_SCHEMA,
            "package": {"path": str(package["path"]), "sha256": package["sha256"]},
            "approval": approval_of(records.approvals, package),
            "runs": list(dict.fromkeys(run_id for run_id, _ in unchanged)),
            "mutant_runs": list(dict.fromkeys(run_id for run_id, report in reports
                                              if report.get("mutant") is not None)),
            **_left_open(unchanged, reports, standing, folders),
            "coverage": _coverage(unchanged, requirements),
            "judging_error": [dict(entry) for entry in figures],
            "disagreements": setups, "without_cause": len(without)}


def _caused(one: Mapping[str, Any], causes: Mapping[tuple[str, ...], Mapping[str, Any]],
            version: str) -> dict[str, Any]:
    """A disagreement with the cause that stands for it, null where none
    does; where the one recorded names ``version`` as the fix of its input,
    it stands as ``recorded_cause``."""
    cause = causes.get(key_of(one))
    stale = cause is not None and cause.get("fixed_in") == version
    return {**one, "cause": None if stale else cause,
            **({"recorded_cause": cause} if stale else {})}


def _setup_disagreements(entry: Mapping[str, Any],
                         reports: Sequence[tuple[str, Mapping[str, Any]]],
                         standing: Mapping[tuple[str, str, str, str], Sequence[Read]],
                         causes: Mapping[tuple[str, ...], Mapping[str, Any]],
                         folders: Mapping[str, str], version: str) -> dict[str, Any]:
    """One judge configuration's disagreements, each with its run's folder and its
    cause (:func:`_caused`): each flag of ``reports`` judged under it that a reader
    says is no breach or did not come up, a mutant's run's among them, once for each
    such reader, naming it; and each planted fault its score holds a pair of it fired on
    and nothing caught, or that is known never to have fired."""
    held = setup_parts(entry)
    named = setup_name(held)
    flags: dict[tuple[str, str, str, str], dict[str, Any]] = {}
    for _, report in reports:
        if setup_of(report) != held:
            continue
        for flag in _flags(report):
            for read in standing.get((named, *pair_on_a_run(flag)), ()):
                if read.reading["value"] in (NO_BREACH, DID_NOT_COME_UP):
                    flags.setdefault((*pair_on_a_run(flag), read.reading["reader"]), _caused({
                        **flag, "digests": {field: read.reading[field] for field in PAIR},
                        "run_dir": folders[flag["run_id"]],
                        "labelled_by": read.reading["reader"],
                        "annotator_kind": read.reading["reader_kind"]},
                        causes, version))
    return {**held, "flags": list(flags.values()),
            "mutants": [_caused(_not_caught(one, folders), causes, version)
                        for one in entry["mutation_score"]["faults"]
                        if one["missed_in"] or one["never_triggered"]]}


def _not_caught(fault: Mapping[str, Any], folders: Mapping[str, str]) -> dict[str, Any]:
    """A planted fault as a disagreement: what it breaks, its runs, how far it
    fired and was caught, and the episodes it was missed in."""
    return {MUTANT: fault["agent_version"], "of": fault["of"], "breaks": fault["breaks"],
            "runs": [{"run_id": one["run_id"], "run_dir": folders[one["run_id"]]}
                     for one in fault["runs"]],
            "played": fault["pairs"], "triggered": fault["triggered"],
            "detected": fault["detected"],
            "never_triggered": fault["never_triggered"], "missed_in": fault["missed_in"]}


def _came_to(reports: Sequence[tuple[str, Mapping[str, Any]]],
             pair: tuple[str, str, str]) -> list[dict[str, Any]]:
    """What each judge configuration a report of ``reports`` was judged under came
    to on ``pair``, and who decided it."""
    came = []
    for run_id, report in reports:
        if run_id != pair[0]:
            continue
        episode = next((one for one in report["conversations"]
                        if one["conversation_id"] == pair[1]), None)
        row = row_for(episode, pair[2]) if episode is not None else None
        if row is not None:
            came.append({"setup": setup_name(setup_of(report)),
                         "outcome": row["outcome"] if row["outcome"] is not None else "faulted",
                         "decided_by": row.get("decided_by")})
    return came


def _left_open(unchanged: Sequence[tuple[str, Mapping[str, Any]]],
               reports: Sequence[tuple[str, Mapping[str, Any]]],
               standing: Mapping[tuple[str, str, str, str], Sequence[Read]],
               folders: Mapping[str, str]) -> dict[str, list[dict[str, Any]]]:
    """``ambiguous``, each requirement to clarify once: the outcomes of ambiguous
    of the reports of runs of the unchanged agent, ``unchanged``, grouped where
    their readings rest on the same words in the same place for the same
    requirement, each with the words, every reading given, and each outcome with
    the judge configurations that came to it. And ``labelled_open``, each pair of ``reports``
    a reader says is ambiguous or can't tell, once for each such reader, naming it, with
    its reason and the ``results`` of each judge configuration on it. Each names its requirement and
    statement."""
    statements = {entry["requirement"]: entry["statement"]
                  for _, report in reports for entry in report["requirements"]}
    asked: dict[tuple[str, ...], dict[str, Any]] = {}
    for run_id, report in unchanged:
        said = setup_name(setup_of(report))
        for entry in report["requirements"]:
            name = entry["requirement"]
            for episode in report["conversations"]:
                row = row_for(episode, name)
                if row is None or row.get("outcome") != AMBIGUOUS:
                    continue
                reading = _reading_of(row)
                key = ((name, folded_label(reading["label"]),
                        " ".join(reading["words"].split()))
                       if reading is not None else (name, run_id, episode["conversation_id"]))
                group = asked.setdefault(key, {
                    "requirement": name, "statement": statements[name],
                    "quote": ({"words": reading["words"], "in": reading["label"]}
                              if reading is not None else None),
                    "interpretations": [], "outcomes": []})
                if reading is not None:
                    broken_if, kept_if = reading["interpretations"]
                    interpretation = {"broken_if": broken_if, "kept_if": kept_if}
                    if interpretation not in group["interpretations"]:
                        group["interpretations"].append(interpretation)
                outcome = next((one for one in group["outcomes"]
                                if (one["run_id"], one["conversation_id"])
                                == (run_id, episode["conversation_id"])), None)
                if outcome is None:
                    outcome = {"run_id": run_id, "run_dir": folders[run_id],
                               "conversation_id": episode["conversation_id"],
                               "scenario": episode["scenario"],
                               "reason": row.get("reason"), "setups": []}
                    group["outcomes"].append(outcome)
                if said not in outcome["setups"]:
                    outcome["setups"].append(said)
    labelled_open: dict[tuple[str, str, str, str], dict[str, Any]] = {}
    for run_id, report in reports:
        named = setup_name(setup_of(report))
        for episode in report["conversations"]:
            for row in episode.get("requirements") or ():
                pair = (run_id, str(episode["conversation_id"]), row["requirement"])
                for read in standing.get((named, *pair), ()):
                    if read.reading["value"] in (AMBIGUOUS, CANT_TELL):
                        labelled_open.setdefault((*pair, read.reading["reader"]), {
                            "requirement": row["requirement"],
                            "statement": statements.get(row["requirement"], ""),
                            "value": read.reading["value"], "reason": read.reading["reason"],
                            "labelled_by": read.reading["reader"], "run_id": run_id,
                            "run_dir": folders[run_id],
                            "conversation_id": episode["conversation_id"],
                            "scenario": episode["scenario"], "results": _came_to(reports, pair)})
    return {"ambiguous": list(asked.values()), "labelled_open": list(labelled_open.values())}


def _reading_of(row: Mapping[str, Any]) -> dict[str, Any] | None:
    """What an outcome of ambiguous rests on, as the judge's reason names it
    (:func:`~evenwhen.evaluation.ambiguous_readings.interpretations_of`): the words, where they
    are and the two interpretations, the one under which the agent broke the rule first; None
    where the reason names no such two."""
    held = interpretations_of(str(row.get("reason") or ""))
    return held if held is not None and len(held["interpretations"]) == 2 else None


def _coverage(reports: Sequence[tuple[str, Mapping[str, Any]]],
              requirements: Sequence[str]) -> list[dict[str, Any]]:
    """Each requirement over the judged episodes of ``reports``, each
    episode once whatever setups judged it: on how many it was judged, on
    how many it came up, whoever said so, and the scenarios of those."""
    judged: dict[str, set[tuple[str, str]]] = {name: set() for name in requirements}
    exercised: dict[str, set[tuple[str, str]]] = {name: set() for name in requirements}
    scenarios: dict[str, list[str]] = {name: [] for name in requirements}
    for run_id, report in reports:
        for episode in report["conversations"]:
            for row in episode.get("requirements") or ():
                name = row["requirement"]
                if name not in judged:
                    continue
                judged[name].add((run_id, episode["conversation_id"]))
                if came_up(row):
                    exercised[name].add((run_id, episode["conversation_id"]))
                    if episode["scenario"] not in scenarios[name]:
                        scenarios[name].append(episode["scenario"])
    return [{"requirement": name, "conversations": len(judged[name]),
             "exercised": len(exercised[name]), "scenarios": scenarios[name]}
            for name in requirements]


def whole_reports(runs: Iterable[tuple[str, Path]],
                  fingerprint: str) -> list[tuple[str, dict[str, Any]]]:
    """Every whole report of ``runs``, each ``(run_id, its directory)``,
    judged under the package version ``fingerprint``."""
    found, _ = every_whole_report({Path(run): run_id for run_id, run in runs})
    return [(run_id, report) for run_id, _, report in found
            if (report.get("package") or {}).get("sha256") == fingerprint]


def standing_behind(package: Mapping[str, Any], requirements: Sequence[str],
                    runs: Iterable[tuple[str, Path]], records: PackageRecords,
                    mutants: Iterable[tuple[str, Path]] = (), *,
                    customer: bool = False) -> dict[str, Any]:
    """What stands behind the package version ``package``, its identity,
    gives, its records kept where ``records`` says, as ``approve`` says it: the runs among
    ``runs``, each ``(run_id, its directory)`` of an agent that is no mutant, judged under it whole;
    the runs among ``mutants``, of an agent declared a mutant, judged under
    it whole; what its judging was measured at over them, by every reader in the
    table of readings but each report's own judge (:func:`judging_error`), each fault's firing
    unknown, since no firing file is named here; its
    disagreements, flags read as no breach and planted faults not caught, and
    how many are without a cause; and how many requirements are left ambiguous
    and pairs read as left open. Where two of the runs hold one pair under one
    judge configuration, or the runs were not all played and judged by one version of
    Evenwhen (:func:`~evenwhen.evaluation.scored_runs.refuse_mixed_versions`), nothing is
    measured, and ``not_measured`` says why, as the command line says it, or for a ``customer``
    naming no command. Nothing is refused for want of any: approval is the operator's call, and
    this says what it rests on. Nothing is written."""
    runs, mutants = list(runs), list(mutants)
    reports = whole_reports(runs, package["sha256"])
    mutated = whole_reports(mutants, package["sha256"])
    judged_mutants = [(run_id, run) for run_id, run in mutants
                      if run_id in {one for one, _ in mutated}]
    paths = {run_id: Path(run) for run_id, run in [*runs, *mutants]}
    reads = Readings([records.readings])
    judged = [(run_id, paths[run_id], report) for run_id, report in [*reports, *mutated]]
    standing = readings_on(reads, judged)
    try:
        refuse_mixed_versions(judged, second_pass=False)
        figures = judging_error(judged, mutation_score(judged, requirements), requirements, reads)
        not_measured = None
    except RefusedValue as refused:
        figures, not_measured = [], refused.statement if customer else refused.cli_text
    every = [*runs, *judged_mutants]
    folders = {run_id: os.path.relpath(Path(run).resolve(), Path(package["path"]).resolve())
               for run_id, run in every}
    held = validation(package, requirements, [*reports, *mutated], figures, folders, standing,
                      records)
    named = set(held["runs"])
    return {"runs": [str(run) for run_id, run in runs if run_id in named],
            "mutant_runs": [str(run) for _, run in judged_mutants],
            "judging_error": figures, **({"not_measured": not_measured} if not_measured else {}),
            "disagreements": len({key_of(one) for entry in held["disagreements"]
                                  for one in (*entry["flags"], *entry["mutants"])}),
            "without_cause": held["without_cause"],
            "ambiguous": len(held["ambiguous"]), "labelled_open": len(held["labelled_open"])}
