"""What a run's reports record of its earlier judgings: where a pass writes its
report, whether it can build on the report already there or sets it aside, and
each requirement's last judging on each episode, against which a pass says
what it judged anew.
"""
from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from pathlib import Path
from typing import Any

from evenwhen.core.contracts import (
    NO_REASONING,
    READABLE_REPORT_SCHEMAS,
    REPORT_SCHEMA,
    report_as_current,
)
from evenwhen.core.data import read_json_object_or_none as read_json_or_none
from evenwhen.core.endings import HEARING, SETUP, time_of
from evenwhen.core.pricing import Rates, judged_again, judged_again_charge
from evenwhen.core.refusal import RefusedValue
from evenwhen.evaluation import judge_setup, report_readers, versions
from evenwhen.evaluation.judge_names import judge_name
from evenwhen.package.loaded import Package
from evenwhen.runs import artifacts as run_artifacts


def report_or_none(path: Path) -> dict[str, Any] | None:
    """The report at ``path`` under the current field names; None where there is none that reads."""
    held = read_json_or_none(path)
    return None if held is None else report_as_current(held)


def before(there: Mapping[str, Any] | None, name: str,
            runs: Mapping[str, Any] | None) -> tuple[Mapping[str, Any], str] | None:
    """The report a pass says what it changed from, and its name: the one
    at its destination, which it replaces, or, where there is none and the
    pass writes beside the run's own report, that one. A partial report is
    none."""
    if there is not None and not report_readers.pending(there):
        return there, name
    if there is None and runs is not None:
        return runs, run_artifacts.REPORT
    return None


#: What a report's judging records it was judged under, as a requirement's
#: last judging carries it: the judge configuration and the package.
JUDGED_UNDER = (*SETUP, *HEARING, "package_sha256")


def recorded_judgings(run: Path, run_id: str) -> list[tuple[str, Mapping[str, Any]]]:
    """Each report of the run ``run_id`` under this report schema, a partial
    one among them, by its path in the run: those at the top of the run, and
    those a pass set aside (:func:`kept_aside`), whose judgings it records.
    A report of another schema records none this reads, and one of another
    run none of this one's."""
    found = []
    for path in [*sorted(run_artifacts.report_files(run).values()),
                 *run_artifacts.set_aside_reports(run)]:
        if path.suffix != ".json":
            continue
        held = report_or_none(path)
        if (held is not None and held.get("schema") in READABLE_REPORT_SCHEMAS
                and str((held.get("run") or {}).get("run_id")) == run_id):
            found.append((path.relative_to(run).as_posix(), held))
    return found


def kept_aside(run: Path, name: str, held: Mapping[str, Any], judged_at: str) -> str:
    """Move the report ``held``, at ``name`` in ``run``, which a pass set
    aside, and its rendering beside it, under ``set_aside/`` in the run, in
    place of writing over them, and say where the report went: each named
    after when the last judging it records began, or, where it records none,
    as a report of an earlier schema does not, when this pass began,
    ``judged_at`` (:func:`~evenwhen.runs.artifacts.set_aside_name`). A file
    already standing where one goes is refused, and nothing is moved."""
    began = _began(held, judged_at)
    moving = [(run / one, run / run_artifacts.set_aside_name(one, began))
              for one in (name, Path(name).with_suffix(".md").name) if (run / one).is_file()]
    standing = [goes for _, goes in moving if goes.exists()]
    if standing:
        raise RefusedValue(f"can't move the old report at {run / name} aside: {standing[0]} "
                           "already exists")
    (run / run_artifacts.SET_ASIDE_DIR).mkdir(exist_ok=True)
    for stands, goes in moving:
        stands.rename(goes)
    return aside_name(name, held, judged_at)


def _began(held: Mapping[str, Any], judged_at: str) -> str:
    """When the last judging the report ``held`` records began, or, where it records none,
    ``judged_at``."""
    judgings = held.get("judgings")
    return (str(judgings[-1].get("judged_at"))
            if isinstance(judgings, list) and judgings and isinstance(judgings[-1], Mapping)
            else judged_at)


def aside_name(name: str, held: Mapping[str, Any], judged_at: str) -> str:
    """Where :func:`kept_aside` keeps the report ``held``, at ``name`` in the run."""
    return run_artifacts.set_aside_name(name, _began(held, judged_at))


def last_judged(recorded: Sequence[tuple[str, Mapping[str, Any]]]
                 ) -> dict[tuple[str, str], dict[str, Any]]:
    """Each requirement's last judging on each episode, by the episode and
    the requirement: the latest the reports ``recorded`` hold, whichever it
    was written to, by when each judging began. Each is the report, when its
    judging began, ``judged_at``, what the requirement came to, null for a
    fault, with ``pending`` where it waited on a page, and the judge configuration
    and the package it was judged under (:data:`JUDGED_UNDER`). A report's
    row stands from the last judging it records of that requirement; a row
    no judging it records judged is refused."""
    last: dict[tuple[str, str], dict[str, Any]] = {}
    for name, held in recorded:
        judgings = list(held.get("judgings") or ())
        for episode in held.get("conversations") or ():
            for row in episode.get("requirements") or ():
                requirement = str(row["requirement"])
                judging = next((one for one in reversed(judgings)
                                if requirement in (one.get("requirements") or ())), None)
                if judging is None:
                    raise RefusedValue(f"{name} has an outcome for {requirement}, but none of its "
                                       "recorded judgings judged that rule")
                key = (str(episode["conversation_id"]), requirement)
                if key in last and (time_of(judging["judged_at"])
                                    <= time_of(last[key]["judged_at"])):
                    continue
                last[key] = {"report": name, "judged_at": judging["judged_at"],
                             "outcome": row.get("outcome"),
                             **({"fault": row["fault"]} if row.get("fault") else {}),
                             **({"pending": True} if report_readers.is_pending(row) else {}),
                             **{part: judging.get(part) for part in JUDGED_UNDER}}
    return last


def judged_anew(episode: Mapping[str, Any], names: Collection[str],
                 asked: Mapping[str, str | None],
                 last: Mapping[tuple[str, str], Mapping[str, Any]],
                 now: Mapping[str, Any], rates: Rates, *, named: bool = False,
                 second_pass: bool = False) -> dict[str, Any]:
    """What ``episode`` records of the requirements this pass judged anew on
    it: each of ``names`` with a page ``asked`` since its last judging on the
    episode, as ``last`` holds it, or with none recorded; that last judging as
    its ``before``; whether it is charged and why, judged ``now`` by a judge model
    ``named`` for the pass or not, a run's ``second_pass`` or not
    (:func:`~evenwhen.core.pricing.judged_again`); and how many are charged, and
    what they come to at ``rates`` by the size of each one's prompt
    (:func:`~evenwhen.core.pricing.judged_again_charge`)."""
    judged = []
    for row in episode["requirements"]:
        name = row["requirement"]
        if name not in names:
            continue
        before = last.get((str(episode["conversation_id"]), name))
        if not any(page in asked and (before is None or _since(asked[page], before))
                   for page in report_readers.judge_pages(row)):
            continue
        judged.append({"requirement": name,
                       **judged_again(before, now, named=named, second_pass=second_pass),
                       "before": dict(before) if before is not None else None})
    return judged_again_charge(judged, episode["requirements"], rates)


def _since(asked_in: str | None, before: Mapping[str, Any]) -> bool:
    """Whether a reply asked in the judging that began at ``asked_in`` was
    asked since the judging ``before``: none where it was kept before any
    judging a report of this schema records, its ``asked_in`` null."""
    return asked_in is not None and time_of(asked_in) > time_of(before["judged_at"])


def destination(out_path: Path, package_sha256: str, model: str, effort: str,
                 selection: str | None) -> tuple[str, str | None, dict[str, Any] | None]:
    """Where a pass by the judge ``model`` reasoning at ``effort``, under the package
    ``package_sha256`` names, of the sample ``selection`` where it names one, writes its report:
    its name in the run; why that is beside the run's own report, or None where it is the run's
    own; and the run's own report, where a whole one is there."""
    judge = judge_name(model, effort)
    runs_report = report_or_none(out_path / run_artifacts.REPORT)
    if runs_report and report_readers.pending(runs_report):
        runs_report = None
    older = bool(runs_report and runs_report.get("schema") not in READABLE_REPORT_SCHEMAS)
    named = None if older else judge_setup.judge_named_by(runs_report)
    different_package = bool(runs_report and (runs_report.get("package") or {}).get("sha256")
                             != package_sha256)
    beside = (f"it judged only the pairs of sample {selection}" if selection is not None
              else "the run's report is of an older schema" if older
              else "it was judged under another package version" if different_package
              else f"it was judged by {judge}, and the run's report by {named}"
              if named and judge != named else None)
    name = (run_artifacts.beside_the_report(model, effort, selection=selection)[0]
            if beside is not None else run_artifacts.REPORT)
    return name, beside, runs_report


def stage_of(provider: Any) -> tuple[str, str] | None:
    """A judging model's provider as a version names it, ``(model, effort)``; None for none."""
    if provider is None:
        return None
    return (str(getattr(provider, "model", "") or ""),
            str(getattr(provider, "reasoning_effort", NO_REASONING)))


def set_aside(held: Mapping[str, Any], run: Path, package_sha256: str, *,
               judge: tuple[str, str], brief_check: tuple[str, str] | None,
               audio_judge: tuple[str, str] | None) -> str | None:
    """Why a pass judging some of the run's requirements cannot build on the report ``held``
    at its destination, as a sentence ends ``because``, or None where it can: a report of
    another schema, or one not judged under this version of Evenwhen, with these models
    (:func:`~evenwhen.evaluation.versions.why_not_built_on`), was judged on other pages or by
    other code, so none of its rows stand beside this pass's."""
    if held.get("schema") not in READABLE_REPORT_SCHEMAS:
        return f"it was written with a report schema other than {REPORT_SCHEMA}"
    return versions.why_not_built_on(run, held, package_sha256=package_sha256, judge=judge,
                                     brief_check=brief_check, audio_judge=audio_judge)


def judged_in_full(package: Package, run_dir: str | Path, *, judge: tuple[str, str],
                   brief_check: tuple[str, str] | None = None,
                   audio_judge: tuple[str, str] | None = None
                   ) -> tuple[str, str] | None:
    """Where a pass judging only some requirements of the run at ``run_dir``, under ``package``
    as it is now and with these models, ``(model, effort)`` each, would replace rows in a
    report it cannot build on (:func:`set_aside`): that report's name in the run, and why. The
    pass then judges every requirement in full (:func:`~evenwhen.evaluation.judging.judge_run`).
    None where there is no report to build on, or it was judged under this version."""
    out_path = Path(run_dir)
    sha = package.identity()["sha256"]
    name, _, _ = destination(out_path, sha, judge[0], judge[1], None)
    held = report_or_none(out_path / name)
    if held is None:
        return None
    why = set_aside(held, out_path, sha, judge=judge, brief_check=brief_check,
                     audio_judge=audio_judge)
    return (name, why) if why is not None else None
