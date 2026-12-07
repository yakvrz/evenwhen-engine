"""Reading a run for its results report: its conversations, as played and as judged, in the order it
planned them, its report, the second pass its directory holds, the earlier version it is compared
with, and each rule's flags.

**Which flags count** is :func:`~evenwhen.evaluation.readings.reader_came_to`, the rule ``show`` and
``calibrate`` read a second pass by, and the counts by rule are
:func:`~evenwhen.evaluation.fault_score.flags_by_rule`. **What is new** against an earlier version
is :func:`~evenwhen.evaluation.new_flags.new_flags`, which ``compare --new`` prints.

A run whose spoken conversations were recorded under another schema is refused
(:func:`~evenwhen.package.speech_figures.refuse_stale`), and so is a report of another schema, and
one of another run than the one it sits in."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from evenwhen.core.contracts import (
    BREACH,
    EXPERIMENTAL,
    READABLE_REPORT_SCHEMAS,
    REPORT_SCHEMA,
    report_as_current,
)
from evenwhen.core.data import read_jsonl
from evenwhen.core.json_contracts import load_json_object
from evenwhen.core.refusal import RefusedValue
from evenwhen.episodes.planned import in_planned_order
from evenwhen.evaluation import (
    judge_setup,
    judged_pairs,
    readings,
    second_passes,
    selections,
)
from evenwhen.evaluation.fault_score import flags_by_rule
from evenwhen.evaluation.new_flags import new_flags
from evenwhen.package.outcomes import CODE
from evenwhen.package.speech_figures import refuse_stale
from evenwhen.runs import artifacts as run_artifacts
from evenwhen.runs import discovery, lineage_schema
from evenwhen.runs.withheld import CustomerCopy


@dataclass(frozen=True)
class Version:
    """What one version's reports flagged: the reports, ``tally`` as
    :func:`~evenwhen.evaluation.fault_score.flags_by_rule` gives it, and each rule's figures."""

    judged: Sequence[tuple[str, Path, Mapping[str, Any]]]
    tally: Mapping[str, Any]

    @property
    def rules(self) -> dict[str, Mapping[str, Any]]:
        return {one["requirement"]: one for one in self.tally["rules"]}

    @property
    def conversations(self) -> int:
        return self.tally["conversations"]

    @property
    def flags(self) -> int:
        return self.tally["pooled"]["flags"]

    @property
    def applied(self) -> int:
        return self.tally["pooled"]["came_up"]

    @property
    def first_pass(self) -> int:
        return sum(one["flags"] for one in self.tally["rules"])

    @property
    def by_code(self) -> int:
        return sum(self.tally["by_code"].values())

    @property
    def no_flag(self) -> int:
        return self.conversations - self.tally["flags_per_conversation"]["with_a_flag"]

    @property
    def rejected(self) -> int:
        return (self.tally.get("second_pass") or {}).get("rejected", 0)

    @property
    def not_re_read(self) -> int:
        return (self.tally.get("second_pass") or {}).get("not_re_read", 0)

    @property
    def experimental(self) -> int:
        return self.tally.get("experimental", 0)

    @property
    def per_conversation(self) -> float:
        return self.flags / self.conversations if self.conversations else 0.0


def _version(judged: Sequence[tuple[str, Path, Mapping[str, Any]]], *, kept_by: str | None,
             answers: readings.Answers | None) -> Version:
    names = list(dict.fromkeys(one["requirement"] for _, _, report in judged
                               for one in report["requirements"]))
    played = [one for one in judged if one[2]["conversations"]]
    return Version(judged, flags_by_rule(played, names, kept_by=kept_by, answers=answers))


@dataclass(frozen=True)
class Flag:
    """One rule flagged on one conversation, and what the second pass came to on it."""

    rule: str
    episode: str
    scenario: str
    flags: Sequence[Mapping[str, Any]]
    by_code: bool
    came_to: str | None
    answer: Mapping[str, Any] | None
    experimental: bool = False

    @property
    def counts(self) -> bool:
        return self.came_to != readings.FLAG_NOT_KEPT and not self.experimental


def _flags_of(run: Path, report: Mapping[str, Any],
              answers: readings.Answers | None) -> list[Flag]:
    if not report["conversations"]:
        return []
    return [Flag(pair.row["requirement"], str(pair.episode["conversation_id"]),
                 str(pair.episode["scenario"]), pair.row["flags"],
                 pair.row["decided_by"] == CODE, None if experimental else came_to,
                 (answers or {}).get((pair.conversation, pair.requirement)), experimental)
            for pair in judged_pairs.judged_pairs(run, report) if pair.row["outcome"] == BREACH
            for came_to in [readings.reader_came_to(pair, answers)]
            for experimental in [pair.row.get(EXPERIMENTAL) is True]]


@dataclass(frozen=True)
class SecondPass:
    """What a run's second pass came to, of a report of that pass: who re-read the flags,
    ``annotator``; the judge that raised them, ``first_judge``, None where the run's report
    names several; how many flags it was given, ``flags``, on how many rules, ``rules``; and how
    many it ``kept``, ``dropped`` and didn't re-read, ``not_read``."""

    annotator: str
    first_judge: str | None
    flags: int
    rules: int
    kept: int
    dropped: int
    not_read: int


def second_pass_of(run: Path, report: Mapping[str, Any]) -> SecondPass | None:
    """What the second pass whose report is ``report`` came to on the flags of the run's own
    report; None where ``report`` is no report of a second pass taken against it."""
    chosen = next((one["chosen"][selections.ANNOTATOR]
                   for one in second_passes.second_pass_selections(run)
                   if one["id"] == report.get("sample")), None)
    at = run / run_artifacts.REPORT
    if chosen is None or not at.is_file():
        return None
    judged = report_as_current(load_json_object(at, str(at)))
    if report["sample"] not in second_passes.second_passes_against(run, judged, chosen)[0]:
        return None
    answers = second_passes.second_pass_answers([run], chosen, judged)
    came_to = [(pair.requirement, readings.reader_came_to(pair, answers))
               for pair in judged_pairs.judged_pairs(run, judged)
               if pair.row.get(EXPERIMENTAL) is not True]
    came_to = [(rule, said) for rule, said in came_to if said is not None]
    counts = readings.read_again_counts([said for _, said in came_to])
    judges = judge_setup.judge_models(judged)
    return SecondPass(chosen, judge_setup.reader_name(judge_setup.setup_of(judged))
                      if len(judges) == 1 else None, len(came_to),
                      len({rule for rule, _ in came_to}), counts[readings.FLAG_KEPT],
                      counts[readings.FLAG_NOT_KEPT], counts[readings.FLAG_NOT_READ])


@dataclass(frozen=True)
class Run:
    """Everything the report reads of the run it is about. With ``customer``, the report is that
    customer's copy: it states no model cost and names no form of a command, saying in words
    what a command would have shown where the reader needs it, the runs and the settings, and it
    names each run and package as the copy names them."""

    run: Path
    report: Mapping[str, Any]
    lineage: Mapping[str, Any]
    rows: Sequence[Mapping[str, Any]]
    now: Version
    flags: Sequence[Flag]
    kept_by: str | None
    annotators: Sequence[str]
    was: Version | None = None
    comparison: Mapping[str, Any] | None = None
    customer: CustomerCopy | None = None
    second_pass: SecondPass | None = None


def rows_of(run: Path) -> list[dict[str, Any]]:
    """The run's conversations as played, in the order it planned them."""
    at = run / run_artifacts.EPISODES
    if not at.is_file():
        return []
    rows = list(read_jsonl(at))
    refuse_stale(rows, at)
    return in_planned_order(run, rows, "episode")


def second_pass_held(run: Path, report: Mapping[str, Any]
                     ) -> tuple[str | None, readings.Answers | None, Sequence[str]]:
    """Who says which of a run's flags count, as its directory holds them, and what it answered,
    of the passes taken against the judging ``report`` holds. A run holding second passes by two
    annotators counts every flag and names them, since which of them counts is the customer's to
    name."""
    named = sorted({one["chosen"][selections.ANNOTATOR]
                    for one in second_passes.second_pass_selections(run)})
    if len(named) != 1:
        return None, None, named
    return named[0], second_passes.second_pass_answers([run], named[0], report), named


def read_run(run: Path, report: Mapping[str, Any], *, kept_by: str | None = None,
             answers: readings.Answers | None = None, annotators: Sequence[str] = (),
             baseline: Sequence[tuple[str, Path, Mapping[str, Any]]] | None = None,
             baseline_at: str = "", customer: CustomerCopy | None = None) -> Run:
    held = lineage_schema.load_lineage(run, schemas=lineage_schema.READABLE_LINEAGE_SCHEMAS) or {}
    rows = rows_of(run)
    report = report_as_current(report)
    report = {**report, "conversations": in_planned_order(run, report["conversations"],
                                                          "conversation_id")}
    judged =[(str((report.get("run") or {}).get("run_id")), run, report)]
    was = comparison = None
    if baseline is not None:
        was = _version(baseline, kept_by=kept_by, answers=answers)
        comparison = new_flags(baseline, judged, baseline_at=baseline_at, candidate_at=str(run),
                               kept_by=kept_by, answers=answers)
    return Run(run, report, held, rows, _version(judged, kept_by=kept_by, answers=answers),
               _flags_of(run, report, answers), kept_by, annotators, was, comparison, customer,
               second_pass_of(run, report) if report.get("sample") else None)


def reached_at(run: Path) -> str | None:
    """Where the run reached the agent, as the copy of ``registration.json`` it keeps records it,
    without any query; None for a package that reaches its agent through ``agent.py``."""
    path = run / run_artifacts.REGISTRATION
    if not path.is_file():
        return None
    parts = urlsplit(str(load_json_object(path, str(path))["agent"]["url"]))
    return f"{parts.scheme}://{parts.netloc}{parts.path}"


def _read_report(path: Path, held: Mapping[str, Any]) -> dict[str, Any]:
    """The report at ``path``, of a schema this reads and of the run ``held`` is the lineage of."""
    try:
        report = report_as_current(load_json_object(path, str(path)))
    except ValueError as error:
        raise RefusedValue(f"{path} is not a report: {error}") from error
    if report.get("schema") not in READABLE_REPORT_SCHEMAS:
        raise RefusedValue(f"{path} is a report of schema {report.get('schema')!r}, and this "
                           f"reads {REPORT_SCHEMA!r}: judge the run again")
    judged = (report.get("run") or {}).get("run_id")
    if judged != held.get("run_id"):
        raise RefusedValue(f"{path} is a report of the run {judged}, and the run it sits in is "
                           f"{held.get('run_id')}")
    return report


def run_and_report(given: str | Path) -> tuple[Path, Mapping[str, Any], dict[str, Any] | None]:
    """A run as ``evenwhen report`` reads it, ``given`` its directory, read through the report its
    reader is shown (:func:`~evenwhen.runs.discovery.report_to_show`), or a report beside it: the
    directory, its lineage and the report, None where it holds none."""
    path = Path(given).resolve()
    if path.is_dir():
        run, report_at = path, discovery.report_to_show(path)
    elif path.is_file():
        run, report_at = path.parent, path
    else:
        raise RefusedValue(f"{given} is neither a run directory nor a report beside a run")
    held = lineage_schema.load_lineage(run, schemas=lineage_schema.READABLE_LINEAGE_SCHEMAS)
    if held is None:
        raise RefusedValue(f"no {run_artifacts.LINEAGE} at {run}: no run was made there")
    if not (run / run_artifacts.EPISODES).is_file():
        raise RefusedValue(f"no {run_artifacts.EPISODES} at {run}: the run has no conversation")
    return run, held, _read_report(report_at, held) if report_at is not None else None
