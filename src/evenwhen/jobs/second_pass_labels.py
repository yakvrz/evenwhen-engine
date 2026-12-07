"""A run's flags counted with an annotator's labels on its second pass."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from evenwhen.core.refusal import RefusedValue
from evenwhen.evaluation import digests, judged_pairs, readings, second_passes
from evenwhen.evaluation.fault_score import mutation_score
from evenwhen.runs import artifacts as run_artifacts


def second_pass_counted(kept_by: str | None, tables: Sequence[str], runs: Sequence[Path]
                        ) -> tuple[str | None, readings.Answers | None]:
    """Who says which of the flags of ``runs`` count, and what it answered: the annotator
    ``kept_by`` names, read from ``tables``, or the second pass the run directories hold, read
    from the tables in them; neither where none is named or held."""
    if kept_by is not None:
        return kept_by, answers_of_kept_by(kept_by, tables)
    annotator = second_passes.second_pass_annotator(runs)
    return (None, None) if annotator is None else (
        annotator, second_passes.second_pass_answers(runs, annotator))


def answers_of_kept_by(kept_by: str | None, tables: Sequence[str]) -> readings.Answers | None:
    """What the reader ``kept_by`` names answered, in ``tables``; None where it names none.
    Refused without a table to read them from, where a path holds no table, and where a table
    holds no row by that reader."""
    if kept_by is None:
        return None
    if not tables:
        raise RefusedValue(f"the annotator {kept_by!r} is read from a label table, and no table "
                           "is given", ": pass --labels, once for each table",
                           cli_statement=f"--second-pass {kept_by!r} reads from a label table")
    return readings.answers_of(kept_by, [Path(one) for one in tables])


def refuse_readings_alone(kept_by: str | None, tables: Sequence[str]) -> None:
    """Refuse label tables where all they name is where a reader's answers are read from, and no
    reader is named."""
    if kept_by is None and tables:
        raise RefusedValue("label tables are given, and no annotator to read from them",
                           ": pass --second-pass, with the annotator's name as in the table",
                           cli_statement="--labels names the tables --second-pass reads from")


def flags_by_rule(run: Path, kept_by: str, answers: readings.Answers | None) -> dict[str, Any]:
    """The run's flags by rule and the headline figures over them, as ``calibrate`` gives a
    clean desk of the run ``run``, read through the annotator ``kept_by``; refused where it has
    no whole report or none of its pairs judged, and where it plants a fault: what a fault's run
    flags is scored against what it was built to break."""
    path = run / run_artifacts.REPORT
    if not path.is_file():
        raise RefusedValue(f"{run} has no report, so it has no flags to show: judge the run")
    report = judged_pairs.whole_report(path)
    if report.get("mutant"):
        raise RefusedValue(f"{run} has an injected fault, so its flags are measured against the "
                           "rules it was built to break, by a calibration",
                           ", so use `evenwhen calibrate`, which measures it against the rules it "
                           "was built to break", cli_statement=f"{run} has an injected fault")
    [score] = mutation_score([(str(report["run"]["run_id"]), run, report)],
                             list(digests.report_requirements(report)),
                             kept_by=kept_by, answers=answers)
    if not score["clean"]["rules"]:
        raise RefusedValue(f"{path} has no judged pair, so it has no flags to show")
    return score["clean"]


def second_pass_of_the_sides(baseline: Sequence[tuple[Path, Mapping[str, Any]]],
                             candidate: Sequence[tuple[Path, Mapping[str, Any]]]
                             ) -> tuple[str | None, readings.Answers | None]:
    """Who says which flags of the two sides of ``compare --new`` count, and what it answered in
    the tables of both, each side its runs with the report of each that is compared: the
    annotator of the candidate's second pass, or of the baseline's where the candidate holds
    none, since one annotator reads both sides. Two sides re-read by two annotators, or one
    re-read and one with flags to re-read that isn't, were judged by two versions, and are
    refused before this reads them
    (:func:`~evenwhen.evaluation.scored_runs.refuse_mixed_versions`). A run's labels count
    against the report of it that is compared
    (:func:`~evenwhen.evaluation.second_passes.second_pass_answers`)."""
    theirs, mine = (second_passes.second_pass_annotator([run for run, _ in baseline]),
                    second_passes.second_pass_annotator([run for run, _ in candidate]))
    annotator = mine or theirs
    if annotator is None:
        return None, None
    answers: dict[tuple[str, str], Mapping[str, Any]] = {}
    for run, report in [*baseline, *candidate]:
        answers.update(second_passes.second_pass_answers([run], annotator, report))
    return annotator, answers
