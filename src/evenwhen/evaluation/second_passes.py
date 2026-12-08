"""A run's second pass: its selections, who it was asked of, and the labels that count.

**A run's second pass** (:func:`second_pass_selection`) is a selection of the flags a model
decided, read by one annotator the selection names, with the table and the selections at the
top of the run's directory, so the run carries who re-read its flags and what they came to.
Its report stands beside the run's own and says which flags count; it is no judging of the run
(:func:`second_pass_ids`). Whoever reads the run then reads it through that annotator
(:func:`second_pass_annotator`, :func:`second_pass_answers`), a flag it has not answered
standing as not re-read. A run judged again may hold passes of each judging: a label counts toward
a report only where it answered the prompt that report's judge was sent (:func:`counted_labels`),
and a pass's report re-read the judging it was taken against (:func:`second_passes_against`).
"""
from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from evenwhen.core.contracts import READINGS_FILE
from evenwhen.core.json_contracts import load_json_object
from evenwhen.evaluation.digests import package_requirements
from evenwhen.evaluation.judged_pairs import flags_by_a_model, judged_pairs
from evenwhen.evaluation.readings import Answers, read_table, standing
from evenwhen.evaluation.run_conversations import digests_of
from evenwhen.evaluation.selections import ANNOTATOR, FLAGS, chosen_pairs, read_selections
from evenwhen.runs import artifacts as run_artifacts


def second_pass_selection(package: Any, run: Path, report: Mapping[str, Any],
                          annotator: str) -> dict[str, Any]:
    """The flags a model decided that ``report``, of the run ``run``, holds, chosen for a second
    pass by ``annotator``. A flag of a requirement the package no longer holds in those words
    cannot be asked, and is not chosen. It may draw no pair."""
    frame = [(conversation, requirement) for conversation in set(digests_of(run).values())
             for requirement in package_requirements(package)]
    return chosen_pairs(FLAGS, frame, flags_by_a_model(judged_pairs(run, report)),
                        **{ANNOTATOR: annotator})


def second_pass_selections(run: Path) -> list[dict[str, Any]]:
    """The selections of the second pass the run ``run`` holds at the top of its directory; none
    where it holds none."""
    return [one for one in read_selections(run / READINGS_FILE).values()
            if one["chosen"].get(ANNOTATOR)]


def second_pass_ids(run: Path) -> set[str]:
    """The ids of the selections of the run's second pass, each of which a report of that pass
    names under ``selection``: a report beside the run's own that says which of its flags count,
    and is no judging of the run."""
    return {one["id"] for one in second_pass_selections(run)}


def second_passes_against(run: Path, report: Mapping[str, Any], annotator: str
                          ) -> tuple[list[str], list[str]]:
    """The ids of the run's second passes by ``annotator`` that have a report, in the order
    recorded, split in two: those taken against the judging ``report`` holds, and those taken
    against another judging of the run. A pass's report was taken against another judging where
    it was first asked about a rule on a conversation on a prompt other than the one ``report``'s
    judge was first sent."""
    ids = [one["id"] for one in second_pass_selections(run)
           if one["chosen"][ANNOTATOR] == annotator]
    judged = {(str(episode.get("conversation_id")), row["requirement"]): _first_of(row)
              for episode in report.get("conversations") or ()
              for row in episode.get("requirements") or ()}
    held = {}
    for path in run_artifacts.reports(run):
        one = load_json_object(path, str(path))
        if one.get("sample") in ids:
            held[one["sample"]] = one
    other = {selection for selection, one in held.items()
             for episode in one.get("conversations") or ()
             for row in episode.get("requirements") or ()
             if _first_of(row) and judged.get((str(episode.get("conversation_id")),
                                               row["requirement"])) not in (None, _first_of(row))}
    return ([one for one in ids if one in held and one not in other],
            [one for one in ids if one in other])


def _asked(row: Mapping[str, Any]) -> list[str]:
    """The prompts a report's answer on one rule was asked on, in order: of its row or, where a
    truncated conversation set the answer aside, of that answer."""
    held = row["set_aside"] if isinstance(row.get("set_aside"), Mapping) else row
    return list(held.get("asked") or ())


def _first_of(row: Mapping[str, Any]) -> str | None:
    """The prompt a report's answer on one rule was first asked on (:func:`_asked`)."""
    return next(iter(_asked(row)), None)


def _first_prompts(run: Path, pages: Collection[str]) -> dict[str, str]:
    """For each of ``pages`` a result of the run's reports rests on, by sha256, the sha256 of the
    prompt that result was first asked on: the prompt itself or, for one asked again after a
    reply whose quote was not found, the prompt it was asked again of."""
    found: dict[str, str] = {}
    if not pages:
        return found
    for path in run_artifacts.reports(run):
        report = load_json_object(path, str(path))
        for episode in report.get("conversations") or ():
            for row in episode.get("requirements") or ():
                asked = _asked(row)
                for page in asked:
                    if page in pages:
                        found.setdefault(page, asked[0])
    return found


def second_pass_annotator(runs: Iterable[Path]) -> str | None:
    """Who the latest second pass the run directories ``runs`` hold was asked of; None where none
    holds one."""
    named = [one["chosen"][ANNOTATOR] for run in runs for one in second_pass_selections(run)]
    return named[-1] if named else None


def second_pass_answers(runs: Iterable[Path], annotator: str,
                        report: Mapping[str, Any] | None = None) -> Answers:
    """What ``annotator`` answered in the tables at the top of the run directories ``runs``, its
    later answer on a pair standing (:func:`~evenwhen.evaluation.readings.standing`); nothing
    where it has answered nothing, so each of its flags stands as not re-read. A run's labels
    count only from its second passes taken against the judging its report holds
    (:func:`counted_labels`): ``report``, given for a single run, or else the run's own report,
    where it has one."""
    rows = []
    for run in runs:
        table = read_table(run / READINGS_FILE)
        judged = report if report is not None else _own_report(run)
        rows += table if judged is None else counted_labels(run, judged, annotator, table)
    return standing(rows).get(annotator, {})


def counted_labels(run: Path, report: Mapping[str, Any], annotator: str,
                   table: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """The rows of the run's label ``table`` that count for ``report``: every row but a label by
    ``annotator`` on a flag ``report`` judged that answered another prompt than the one its judge
    was first sent, or than that prompt asked again. Such a label was given in a second pass taken
    against another judging of the run, and says nothing of this one's flag."""
    judged = {(pair.conversation, pair.requirement): _first_of(pair.row)
              for pair in judged_pairs(run, report)}
    mine = [row for row in table if row.get("reader") == annotator and row.get("page")
            and (row["conversation"], row["requirement"]) in judged]
    first = _first_prompts(run, {row["page"] for row in mine
                                 if row["page"] != judged[row["conversation"], row["requirement"]]})
    off = {id(row) for row in mine if first.get(row["page"], row["page"])
           != judged[row["conversation"], row["requirement"]]}
    return [row for row in table if id(row) not in off]


def _own_report(run: Path) -> Mapping[str, Any] | None:
    """The run's own report, where it has one."""
    path = run / run_artifacts.REPORT
    return load_json_object(path, str(path)) if path.is_file() else None


def second_pass_counted(runs: Sequence[Path]) -> tuple[str | None, Answers | None]:
    """Who says which of the flags of ``runs`` count, and what it answered: the second pass the
    run directories hold; neither where they hold none."""
    annotator = second_pass_annotator(runs)
    return (None, None) if annotator is None else (annotator,
                                                   second_pass_answers(runs, annotator))


def second_pass_of_the_sides(baseline: Sequence[tuple[Path, Mapping[str, Any]]],
                             candidate: Sequence[tuple[Path, Mapping[str, Any]]]
                             ) -> tuple[str | None, Answers | None]:
    """Who says which flags of the two sides of a comparison count, and what it answered on
    both, each side its runs with the report of each that is compared: the annotator of the
    candidate's second pass, or of the baseline's where the candidate holds none, since one
    annotator reads both sides. A run's labels count against the report of it that is compared
    (:func:`second_pass_answers`)."""
    theirs = second_pass_annotator([run for run, _ in baseline])
    mine = second_pass_annotator([run for run, _ in candidate])
    annotator = mine or theirs
    if annotator is None:
        return None, None
    answers: dict[tuple[str, str], Mapping[str, Any]] = {}
    for run, report in [*baseline, *candidate]:
        answers.update(second_pass_answers([run], annotator, report))
    return annotator, answers
