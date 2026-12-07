"""The names a run's artifacts go by, and where the call logs live.

A run is one directory, and every file in it has one spelling. A reader that
re-derives where a run keeps its report, with its own guess at the filename,
drifts from its siblings — so the names are defined once, here, and everything
that reads a run goes through them.
"""
from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote

from evenwhen.core.contracts import (
    BILLED_FILE,
    BRIEF_CHECK_STAGE,
    CALL_LOGS_DIR,
    COSTS_FILE,
    EARLIER_LABEL_FILES,
    HEARING_STAGE,
    JUDGE_STAGE,
    LINEAGE_FILE,
    NO_REASONING,
    PASS_ESTIMATES_FILE,
    READINGS_FILE,
    REPORT_FILE,
    SELECTIONS_FILE,
    label_file,
)
from evenwhen.core.contracts import run_reports as reports

#: A run exported as a record anyone can check (`cli/export.py`): the
#: export's schema, its manifest, and the folder beside it that holds the
#: run's files, a copy of the run.
EXPORT_SCHEMA = "evenwhen.export.v8"
#: The export manifests ``ls`` tells a copy of a run by: this one; the one before it, which holds
#: the run's call logs; and the one before that, which lists nothing withheld.
READABLE_EXPORT_SCHEMAS = (EXPORT_SCHEMA, "evenwhen.export.v7", "evenwhen.export.v6")
EXPORT_MANIFEST = "manifest.json"
EXPORTED_RUN = "run"

#: What the run was made of: the package, the models, the grant, the run summary,
#: and the path and sha256 of every artifact it read and wrote.
LINEAGE = LINEAGE_FILE
#: The run judged, and the identity signal for "this run has been judged".
REPORT = REPORT_FILE
#: The same report, rendered.
REPORT_RENDERED = "report.md"
#: The episodes the run plays, written before it pays for any: one row per
#: episode, with its scenario.
PLANNED_EPISODES = "planned_episodes.jsonl"
#: The episodes as they were played: every turn in order, each of the agent's
#: with the calls reported for it.
EPISODES = "episodes.jsonl"
#: Every snapshot of every episode, each row naming its own and the
#: boundary it was taken at.
SNAPSHOTS = "snapshots.jsonl"
#: Where every attempt at an episode keeps its own snapshots, one file per
#: attempt.
SNAPSHOTS_DIR = "snapshots"
#: Where every attempt at a spoken episode keeps its recording, a file for
#: the agent's track and one for the counterpart's: ``<attempt>.agent.wav`` and
#: ``<attempt>.counterpart.wav``.
RECORDINGS_DIR = "recordings"
#: Held by a pass that works on a run, for as long as it runs: one at a
#: time.
RUN_LOCK = ".run.lock"
#: Held by whatever writes the run's lineage, for as long as the one write
#: takes.
LINEAGE_LOCK = ".lineage.json.lock"
#: Where a pass keeps its attempts' snapshots and recordings while it plays,
#: under ``snapshots/`` and ``recordings/``: hidden, so a pass that never
#: finished is no part of the run's evidence. A finished pass moves the
#: attempts it keeps out of it.
STAGED_DIR = ".staged"
#: The directories that hold a file for each attempt.
ATTEMPT_DIRS = (SNAPSHOTS_DIR, RECORDINGS_DIR)
#: The episodes that failed to run, each with every attempt's error.
FAILED_TO_RUN = "failed_to_run.jsonl"
#: Every attempt a pass began at an episode, a line as it begins: a pass that resumes the run
#: numbers its attempts after them.
ATTEMPTS_BEGUN = ".attempts.jsonl"
#: The package as the run played it.
PACKAGE_SNAPSHOT = "package_snapshot.json"
#: How the run reached the agent and the test hooks, a copy of the package's
#: registration as it played, where it has one: credentials by name alone.
REGISTRATION = "registration.json"
#: What playing the episodes came to: the agent's turns and the counterpart's, the counts, the
#: failures, the calls.
EPISODES_SUMMARY = "episodes_summary.json"
#: The same summary, rendered.
EPISODES_SUMMARY_RENDERED = "episodes_summary.md"
#: The floor under what the counterpart's model said, computed from the
#: episodes.
MODEL_FIDELITY = "model_fidelity.json"
#: The pooled transport's health, sampled as each episode completes.
CONNECTION_POOL_LOG = "connection_pool_log.jsonl"
#: Every answer the judging models gave, kept beside the run under its whole
#: question so judging it again pays only for what nobody has
#: answered.
ANSWERS = "answers.json"
#: Each answer a judging pass is given, one line as it is given, until the
#: pass writes them into :data:`ANSWERS`: a pass stopped or killed part way
#: keeps every answer it paid for.
ANSWERS_GIVEN = ".answers.jsonl"
#: The pages a judging pass from an answers file met that the file does not
#: answer yet, each once: there only while one is pending.
PAGES = "prompts.jsonl"


def evenwhens_own(path: str) -> bool:
    """Whether the file at ``path`` in a run is one the judge and the simulated user keep for
    themselves: the record of each model call, with its prompt, the judge's saved answers and the
    prompts an answers file left unanswered."""
    return path.startswith(f"{CALL_LOGS_DIR}/") or path in (ANSWERS, ANSWERS_GIVEN, PAGES)


#: What each grant has billed of the run, a line each time one bills it: the
#: grant's file, the run's id and the dollars, so a grant cited later bills only
#: what the run's call logs record beyond what every grant has billed.
BILLED = BILLED_FILE
#: Each pass's projection of each stage whose calls went under one routing
#: session, and the session, a line as each pass completes, so a later
#: estimate measures billed over projected.
PASS_ESTIMATES = PASS_ESTIMATES_FILE
#: The second pass's answers and the flags it was asked on, where the run holds a
#: second pass: the label table and the samples beside it.
READINGS = READINGS_FILE
SELECTIONS = SELECTIONS_FILE
#: What the run's calls cost, by model.
COSTS = COSTS_FILE
#: The same costs, rendered.
COSTS_RENDERED = "costs.md"

#: Where a judging pass keeps the report it set aside at its destination, one
#: of another report schema, prompt version or package, and its rendering,
#: in place of writing over them (:func:`set_aside_name`), so no judging the
#: run recorded is lost. Judging the run again reads each requirement's last
#: judging from the reports here as from those at the top of the run
#: (:func:`set_aside_reports`); nothing else reads them, and neither
#: :func:`run_files` nor :func:`reports` names one.
SET_ASIDE_DIR = "set_aside"

#: The evidence: what the run observed and what it was playing. A report is
#: not evidence, and judging a run again never changes these.
EVIDENCE = (PLANNED_EPISODES, EPISODES, SNAPSHOTS, FAILED_TO_RUN, PACKAGE_SNAPSHOT, REGISTRATION)

__all__ = ["ANSWERS", "ANSWERS_GIVEN", "BILLED", "CALL_LOGS_DIR", "CONNECTION_POOL_LOG", "EPISODES",
           "EPISODES_SUMMARY", "EPISODES_SUMMARY_RENDERED", "COSTS", "COSTS_RENDERED",
           "PASS_ESTIMATES", "EVIDENCE", "FAILED_TO_RUN", "LINEAGE", "LINEAGE_LOCK",
           "PACKAGE_SNAPSHOT", "PAGES", "READABLE_EXPORT_SCHEMAS",
           "PLANNED_EPISODES", "READINGS", "REGISTRATION", "SELECTIONS", "STAGED_DIR", "REPORT",
           "REPORT_RENDERED", "MODEL_FIDELITY",
           "RUN_LOCK", "SET_ASIDE_DIR", "SNAPSHOTS", "SNAPSHOTS_DIR", "RECORDINGS_DIR",
           "ATTEMPT_DIRS", "ATTEMPTS_BEGUN", "appended", "beside_the_report", "call_log",
           "call_logs",
           "evidence_files", "evidence_sha256", "judging_files", "recording", "report_files",
           "reports", "run_files", "set_aside_files", "set_aside_name", "set_aside_reports"]


def beside_the_report(judge: str, reasoning_effort: str = NO_REASONING, *,
                      selection: str | None = None) -> tuple[str, str]:
    """What judging under ``judge`` reasoning at ``reasoning_effort`` writes
    beside the run's own report: the report and its rendering, named from the
    model id, from the effort where the judge reasons, and from the
    ``selection`` whose pairs alone it asked — ``report.<model>.json``,
    ``report.<model>+reasoning-high.json``,
    ``report.<model>+selection-<id>.json``.

    Percent-encoding preserves the model id without treating its slash as a
    directory or collapsing distinct ids such as ``a/b`` and ``a-b``. It also
    encodes every ``+``, so a suffix can never be read out of a model id."""
    if not judge.strip():
        raise ValueError("a report needs a nonempty judge model id")
    safe = quote(judge, safe="")
    if reasoning_effort != NO_REASONING:
        safe = f"{safe}+reasoning-{quote(reasoning_effort, safe='')}"
    if selection is not None:
        safe = f"{safe}+selection-{quote(selection, safe='')}"
    return f"report.{safe}.json", f"report.{safe}.md"


def recording(attempt: str, speaker: str) -> str:
    """Where one track of an attempt at a spoken episode is kept, by its
    path in the run: the agent's or the counterpart's, ``speaker``."""
    return f"{RECORDINGS_DIR}/{attempt}.{speaker}.wav"


def call_log(run: str | Path, stage: str) -> Path:
    """Where one stage's calls are written."""
    return Path(run) / CALL_LOGS_DIR / f"{stage}.jsonl"


def call_logs(run: str | Path) -> list[Path]:
    """Every call log a run holds, in name order."""
    directory = Path(run) / CALL_LOGS_DIR
    return sorted(directory.glob("*.jsonl")) if directory.is_dir() else []


def run_files(run: str | Path) -> dict[str, Path]:
    """Every file a run writes, by the name its lineage records it under:
    what playing its episodes wrote — the plan, the episodes, the snapshots
    and each attempt's own file of them, each spoken attempt's recording,
    the episodes that failed to run, the
    package as it was played, the summary and its rendering, the floor under what
    the models said and the connection pool's log — every report and its
    rendering, the answers the judge gave, the label table and the samples a second
    pass keeps in the run, and every stage's call log. All of them,
    so ``verify`` audits the run rather than one file of it: the logs are
    what a grant's settlement is measured from, and the episodes are what
    every report judges. A file the run has not written is left for the
    lineage to skip."""
    root = Path(run)
    named: dict[str, Path] = {
        "report": root / REPORT,
        "report_rendered": root / REPORT_RENDERED,
        "planned_episodes": root / PLANNED_EPISODES,
        "episodes": root / EPISODES,
        "snapshots": root / SNAPSHOTS,
        "failed_to_run": root / FAILED_TO_RUN,
        "package_snapshot": root / PACKAGE_SNAPSHOT,
        "registration": root / REGISTRATION,
        "episodes_summary": root / EPISODES_SUMMARY,
        "episodes_summary_rendered": root / EPISODES_SUMMARY_RENDERED,
        "model_fidelity": root / MODEL_FIDELITY,
        "connection_pool_log": root / CONNECTION_POOL_LOG,
        "answers": root / ANSWERS,
        "readings": label_file(root, READINGS),
        "selections": label_file(root, SELECTIONS),
    }
    for attempt in sorted((root / SNAPSHOTS_DIR).glob("*.jsonl")):
        named[f"{SNAPSHOTS_DIR}/{attempt.name}"] = attempt
    for track in sorted((root / RECORDINGS_DIR).glob("*.wav")):
        named[f"{RECORDINGS_DIR}/{track.name}"] = track
    for report in root.glob("report.*.json"):
        named[report.stem] = report
        named[report.stem + "_rendered"] = report.with_suffix(".md")
    for log in call_logs(root):
        named[log.stem + "_calls"] = log
    return named


def set_aside_name(name: str, began: str) -> str:
    """Where in a run its report, or rendering, ``name`` goes when a pass
    sets it aside: under :data:`SET_ASIDE_DIR`, after the time ``began``,
    as a record writes one, written in UTC without separators, so no two
    collide and they sort by it."""
    stamp = datetime.fromisoformat(began).astimezone(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    return f"{SET_ASIDE_DIR}/{stamp}.{name}"


def set_aside_files(run: str | Path) -> list[Path]:
    """Every report a pass set aside in the run, and each rendering, in
    name order."""
    directory = Path(run) / SET_ASIDE_DIR
    if not directory.is_dir():
        return []
    return sorted(path for path in directory.iterdir() if path.is_file())


def set_aside_reports(run: str | Path) -> list[Path]:
    """Every report a pass set aside in the run, in name order."""
    return [path for path in set_aside_files(run) if path.suffix == ".json"]


def report_files(run: str | Path) -> dict[str, Path]:
    """Every report the run holds and its rendering, by the names :func:`run_files`
    gives them: the run's own and each written beside it."""
    return {name: path for name, path in run_files(run).items()
            if path.name.startswith("report.")}


def appended(relative: str) -> bool:
    """Whether a run's file, by its path in the run, is only ever appended to:
    a call log, the connection pool's log, the label table or the samples beside
    it. Rows appended after the run recorded it are what a later pass or an
    annotator added, and the bytes it recorded stand as they were."""
    return (relative in (CONNECTION_POOL_LOG, READINGS, SELECTIONS,
                         *EARLIER_LABEL_FILES.values())
            or relative.startswith(f"{CALL_LOGS_DIR}/"))


def judging_files(run: str | Path, judge: str, reasoning_effort: str = NO_REASONING, *,
                  selection: str | None = None) -> dict[str, Path]:
    """What one judging pass under ``judge`` reasoning at ``reasoning_effort``,
    on the pairs chosen, writes, by the names :func:`run_files`
    gives them: the run's report or the one beside it named by the judge, their
    renderings, the calls of the judge, of the brief check and of the model that
    hears, the answers they kept, and the label table and samples a second pass
    keeps in the run. Every other file of the run is what it played."""
    root = Path(run)
    beside, beside_rendered = beside_the_report(judge, reasoning_effort, selection=selection)
    return {"report": root / REPORT,
            "report_rendered": root / REPORT_RENDERED,
            Path(beside).stem: root / beside,
            Path(beside).stem + "_rendered": root / beside_rendered,
            f"{JUDGE_STAGE}_calls": call_log(root, JUDGE_STAGE),
            f"{BRIEF_CHECK_STAGE}_calls": call_log(root, BRIEF_CHECK_STAGE),
            f"{HEARING_STAGE}_calls": call_log(root, HEARING_STAGE),
            "answers": root / ANSWERS,
            "readings": label_file(root, READINGS),
            "selections": label_file(root, SELECTIONS)}


def evidence_files(run: str | Path) -> list[Path]:
    """The run's evidence on disk, apart from its reports: the files
    :data:`EVIDENCE` names, every attempt's own file of snapshots under
    ``snapshots/``, and every track of a spoken attempt under
    ``recordings/``.

    A hidden file is not evidence. The run writes every file under its own
    name; a name that begins with a dot is the operating system's (a Finder
    ``.DS_Store``) or a write still in flight, and browsing a run must not make
    its episodes read as changed."""
    root = Path(run)
    paths = [root / name for name in EVIDENCE if (root / name).is_file()]
    for held in (root / name for name in ATTEMPT_DIRS):
        if held.is_dir():
            paths += [path for path in held.rglob("*") if path.is_file()
                      and not any(part.startswith(".")
                                  for part in path.relative_to(held).parts)]
    return sorted(paths)


def evidence_sha256(run: str | Path) -> str:
    """Hash the run's evidence: every file :func:`evidence_files` names."""
    from evenwhen.core.data import sha256_file
    from evenwhen.core.json_contracts import canonical_json, sha256_text

    root = Path(run)
    return sha256_text(canonical_json({path.relative_to(root).as_posix(): sha256_file(path)
                                       for path in evidence_files(root)}))
