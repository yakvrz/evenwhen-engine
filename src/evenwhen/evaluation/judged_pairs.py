"""What a run came to, as a selection and a reading see it: a whole report, each pair it
judged by its digests, and what each came to."""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any, NamedTuple

from evenwhen.core.contracts import (
    BREACH,
    READABLE_REPORT_SCHEMAS,
    REPORT_SCHEMA,
    report_as_current,
)
from evenwhen.core.json_contracts import load_json_object
from evenwhen.core.refusal import RefusedValue
from evenwhen.evaluation.digests import report_requirements
from evenwhen.evaluation.report_readers import refuse_partial
from evenwhen.evaluation.run_conversations import digests_of
from evenwhen.package.outcomes import CODE

#: What a report's row comes to where no answer exists, which no reading says.
SYSTEM_FAILED = "system failed"


def whole_report(path: Path) -> dict[str, Any]:
    """The report at ``path``, refused where it is not whole and of this
    schema, since what it came to is what a selection rests on."""
    report = report_as_current(load_json_object(path, str(path)))
    if report.get("schema") not in READABLE_REPORT_SCHEMAS:
        raise RefusedValue(f"{path} has a different schema, {report.get('schema')!r}. Judge the "
                           f"run again with this version of Evenwhen, which reads {REPORT_SCHEMA}")
    refuse_partial(report, str(path))
    return report


def verdict_of(row: Mapping[str, Any]) -> str:
    """What a report's row came to, as a reading says it: its outcome, one of the
    five answers. A fault, or a page that got no answer, is :data:`SYSTEM_FAILED`."""
    outcome = row.get("outcome")
    return SYSTEM_FAILED if outcome is None or row.get("no_answer") else outcome


class JudgedPair(NamedTuple):
    """One requirement on one judged episode: its digests, its report's row,
    and its episode as the report holds it."""

    conversation: str
    requirement: str
    row: Mapping[str, Any]
    episode: Mapping[str, Any]


def judged_pairs(run: Path, report: Mapping[str, Any]) -> list[JudgedPair]:
    """Each pair a report of the run ``run`` judged."""
    digests = digests_of(run)
    requirements = report_requirements(report)
    return [JudgedPair(digests[str(episode["conversation_id"])], requirements[row["requirement"]],
                       row,
                       episode)
            for episode in report["conversations"] for row in episode.get("requirements") or ()
            if row["requirement"] in requirements]


def flags_by_a_model(pairs: Iterable[JudgedPair]) -> list[tuple[str, str]]:
    """The pairs of ``pairs`` a model came to a breach on, by their digests: a flag decided by
    code is no annotator's to change."""
    return [(one.conversation, one.requirement) for one in pairs
            if one.row["outcome"] == BREACH and one.row["decided_by"] != CODE]
