#!/usr/bin/env python3
"""Check an exported Evenwhen run with plain Python and nothing else from Evenwhen.

    python3 check.py [export folder]

The folder is the one ``evenwhen export`` wrote. Without an argument, it's the folder this file is
in. The record holds the run's conversations with their tool calls and records, the package it was
judged with, and the report: each rule's result on each conversation, with the judge's reason,
quote and moments. It doesn't hold the judge's prompts, its replies or what its calls cost. The
check runs these checks and prints one line for each:

- **files**: every file in the manifest matches its sha256, and the folder has no other files.
- **run**: each of the run's files matches the run's lineage by sha256. A label table is compared
  on the bytes the lineage counted, and every row after those must be a whole label or sample. Each
  package file matches the sha256 in the report. Each standard the package adopts is identified by
  the sha256 of its text and code, and the package's sha256 covers those. Every rule the report
  judges from a standard belongs to one of them.
- **answers**: the report has a schema this check reads, and every answer the audio judge gave is
  marked experimental, with each of its flags, and no other answer is.
- **quotes**: every quote of the conversation behind a flag appears word for word in the turns of
  whoever the report says said it, as ``quotes.py`` finds it, and a quote of a call's recording is
  among the words of its turns at the times given. A quote of a call the agent made, of what a tool
  returned, of the records or of a document is counted as the judge found it, and not checked here.
- **code**: every result from a code check follows from what the code recorded: no prompt was sent,
  and there's a flag for each failed check, with the check's line and the values the code read. If
  the export includes the file, that line is a ``check`` in the package's code.
- **counts**: each conversation is judged according to how it ended. A truncated conversation is
  judged on what came before the stop, and each answer on it counts or is undecided as
  ``endings.py`` decides. If the run was re-judged, each re-judged rule has an outcome on its
  conversation and the last answer the report records for it. What the report leaves undecided and
  its counts by rule and scenario follow from its conversations and their answers, including each
  scenario's brief check answers and the conversations it wasn't tested on. The scenarios that cover
  each rule follow from what the report says each scenario covers, and so do the conversations of
  those scenarios each rule was judged and applied on. Each quality metric's mean, median, 90th
  percentile and maximum follow from the values the conversations hold; those values aren't worked
  out again here.
- **second pass**, if the record has one: its report's quotes are checked the same way as the
  run's own, each flag it re-read was asked on the same prompt as the run's judge, and each of its
  answers has the same value in the label table. Whether each flag from a model was confirmed,
  rejected or not re-read follows from those labels. The report of a pass taken against another
  judging of the run isn't in the record, and the manifest lists it under ``left_out``.

A record can leave out what the run's model calls cost, each field the manifest lists under
``withheld`` by its file. The lineage in such a record gives the sha256 of each of those files as
the record holds it, so they are checked against it, not against the files as the run recorded
them, and what was withheld is printed with what this check can't establish.

It exits 0 if every check passes, and 1 with a line for each problem otherwise.

Finding a quote in a text comes from ``quotes.py`` beside it, the code the judge's quotes were
checked with. How a conversation's ending affects its judging comes from ``endings.py``, the code
the run judged each conversation with. Both use only Python's standard library. What this check
can't establish is printed last: the record shows what the run concluded, not that each answer was
right."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import re
import statistics
import sys
from pathlib import Path

#: The export schema this file reads.
EXPORT_SCHEMA = "evenwhen.export.v8"
#: The report schema this file reads, and the older schemas it also accepts.
REPORT_SCHEMA = "evenwhen.report.v112"
READABLE_REPORT_SCHEMAS = (REPORT_SCHEMA, "evenwhen.report.v111", "evenwhen.report.v110",
                           "evenwhen.report.v109", "evenwhen.report.v108", "evenwhen.report.v107",
                           "evenwhen.report.v106", "evenwhen.report.v105", "evenwhen.report.v104",
                           "evenwhen.report.v103", "evenwhen.report.v102", "evenwhen.report.v101",
                           "evenwhen.report.v100", "evenwhen.report.v99", "evenwhen.report.v98",
                           "evenwhen.report.v97", "evenwhen.report.v96", "evenwhen.report.v95",
                           "evenwhen.report.v94")
#: The report schemas that differ only by what this file does without: their fields have the names
#: :data:`RENAMED_REPORT_FIELDS` gives, and their reasons are written as this one's.
AS_THIS_SCHEMA = (REPORT_SCHEMA, "evenwhen.report.v111", "evenwhen.report.v110",
                  "evenwhen.report.v109", "evenwhen.report.v108", "evenwhen.report.v107",
                  "evenwhen.report.v106", "evenwhen.report.v105", "evenwhen.report.v104",
                  "evenwhen.report.v103", "evenwhen.report.v102", "evenwhen.report.v101",
                  "evenwhen.report.v100", "evenwhen.report.v99")
#: The report schemas that mark the audio judge's answers experimental and state each rule's
#: coverage of its scenarios' conversations.
MARKED_SCHEMAS = (REPORT_SCHEMA, "evenwhen.report.v111", "evenwhen.report.v110",
                  "evenwhen.report.v109", "evenwhen.report.v108", "evenwhen.report.v107",
                  "evenwhen.report.v106", "evenwhen.report.v105")
#: The report schemas whose metric figures state their unit and mean.
WITH_METRIC_UNITS = (REPORT_SCHEMA, "evenwhen.report.v111", "evenwhen.report.v110",
                     "evenwhen.report.v109", "evenwhen.report.v108", "evenwhen.report.v107",
                     "evenwhen.report.v106", "evenwhen.report.v105", "evenwhen.report.v104",
                     "evenwhen.report.v103", "evenwhen.report.v102", "evenwhen.report.v101",
                     "evenwhen.report.v100")
#: Report fields named differently before ``evenwhen.report.v99``, and the parts of a report
#: whose keys are the operator's own and stay as they are.
RENAMED_REPORT_FIELDS = {
    "episodes": "conversations", "episode": "conversation_id",
    "text_episodes": "text_conversations",
    "receipt": "run_summary", "cut_off": "truncated", "judge_protocol": "prompt_version",
    "selection": "sample", "measures": "metrics", "measure": "metric",
    "judged_again": "re_judged", "page_sha256": "prompt_sha256", "judge_pages": "judge_prompts",
    "pages": "prompts", "pressed_by": "covered_by", "presses": "covers",
    "breach_share": "flag_rate", "hearing_model": "audio_judge_model",
    "hearing_reasoning_effort": "audio_judge_reasoning_effort", "release": "agent_version",
    "flags_not_read": "flags_not_labelled", "counterpart": "simulated_user",
    "counterpart_transcript_error": "simulated_user_transcript_error"}
OPERATORS_OWN = {"package", "reads", "references", "system_under_test", "brief", "quote"}

MANIFEST = "manifest.json"
RUN = "run"
#: The code Evenwhen finds a quote with and the code it applies a conversation's ending with, next
#: to this file in the export.
QUOTES = "quotes.py"
ENDINGS = "endings.py"

CODE = "code"
#: The mark on an answer the audio judge gave, and on each of its flags.
EXPERIMENTAL = "experimental"
BREACH, NO_BREACH, AMBIGUOUS, CANT_TELL = "breach", "no breach", "ambiguous", "can't tell"
DID_NOT_COME_UP = "did not come up"
OUTCOMES = (BREACH, NO_BREACH, DID_NOT_COME_UP, AMBIGUOUS, CANT_TELL)
COMPLETED = "completed"
EXECUTIONS = ("completed", "interrupted", "invalid")
RECORDING = "the recording"
#: How the reason starts when the judge said the rule didn't apply but a check in its code ran
#: and passed, which makes the outcome no breach. This text is in the report, so it has to match
#: exactly. The second is how reports written before this wording start it.
HELD_OVER_THE_PAGE = ("a code check ran and passed, and ",
                      "a check of its code ran and held, and ")


def main(argv: "list[str]") -> int:
    root = Path(argv[1] if len(argv) > 1 else Path(__file__).resolve().parent).resolve()
    found = check(root)
    print(render(found))
    return 0 if found["holds"] else 1


# -- the checks -------------------------------------------------------------------------


def check(root: Path) -> dict:
    """Run every check of the export at ``root``. Each check has a name, the sentence to print if it
    passes and the problems it found."""
    checks: "list[dict]" = []

    def ran(name: str, holds: str, problems: "list[str]") -> None:
        checks.append({"name": name, "holds": holds, "problems": problems})

    try:
        manifest = _json(root / MANIFEST)
    except (OSError, ValueError) as error:
        ran("files", "", [f"{MANIFEST} can't be read: {error}"])
        return _done(root, checks, [])
    ran("files", *_files(root, manifest))
    try:
        _load(root)
        record = _record(root, manifest)
    except (OSError, ValueError, KeyError, TypeError) as error:
        ran("record", "", [f"the record can't be read: {error}"])
        return _done(root, checks, [])
    ran("run", *_run_files(root, manifest, record))
    ran("answers", *_answers(record["report"]))
    ran("quotes", *_quotes(record, record["report"]))
    ran("code", *_code(root, manifest, record))
    ran("counts", *_counts(record))
    if manifest.get("second_pass") is not None:
        try:
            for name, holds, problems in _second_pass(root, manifest["second_pass"], record):
                ran(name, holds, problems)
        except (OSError, ValueError, KeyError, TypeError) as error:
            ran("second pass", "", [f"the second pass can't be read: {error}"])
    return _done(root, checks, _not_checked(manifest, record))


#: ``quotes.py`` and ``endings.py``, once loaded.
_QUOTES = None
_ENDINGS = None


def _load(root: Path) -> None:
    """Load ``quotes.py`` and ``endings.py`` from the export at ``root``: how the judge's quotes
    were matched, and how a conversation's ending affects its judging. Both use only Python's
    standard library."""
    global _QUOTES, _ENDINGS
    _QUOTES, _ENDINGS = (_module(root / name) for name in (QUOTES, ENDINGS))


def _module(path: Path):
    """Load the module in the file at ``path``, writing no compiled copy of it into the
    record."""
    spec = importlib.util.spec_from_file_location(path.stem, path)
    if spec is None or spec.loader is None:
        raise OSError(f"{path} can't be loaded")
    module = importlib.util.module_from_spec(spec)
    sys.modules[path.stem] = module
    writes, sys.dont_write_bytecode = sys.dont_write_bytecode, True
    try:
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = writes
    return module


def _done(root: Path, checks: "list[dict]", unchecked: "list[str]") -> dict:
    return {"root": str(root), "holds": not any(one["problems"] for one in checks),
            "checks": checks, "not_checked": unchecked}


def render(found: dict) -> str:
    """The checks as text: whether they all passed, a line for each check, each problem under its
    check, and what wasn't checked."""
    lines = [f"check: {'all checks passed' if found['holds'] else 'FAILED'}"
             f" — {found['root']}"]
    wide = max([9, *(len(one["name"]) for one in found["checks"])])
    for one in found["checks"]:
        if one["problems"]:
            lines.append(f"  {one['name']:<{wide}} FAILED: "
                         f"{_counted(len(one['problems']), 'problem')}")
            lines += [f"    - {problem}" for problem in one["problems"]]
        else:
            lines.append(f"  {one['name']:<{wide}} {one['holds']}")
    if found["not_checked"]:
        lines.append("Not checked here:")
        lines += [f"  - {one}" for one in found["not_checked"]]
    return "\n".join(lines)


def _json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _fields_renamed(value):
    if isinstance(value, dict):
        return {RENAMED_REPORT_FIELDS.get(key, key):
                one if key in OPERATORS_OWN
                else one.replace("counterpart", "simulated_user") if key == "measure"
                else _fields_renamed(one)
                for key, one in value.items()}
    return [_fields_renamed(one) for one in value] if isinstance(value, list) else value


def _report_as_current(report: dict) -> dict:
    """A report with the field names of :data:`REPORT_SCHEMA`, whichever readable schema it has."""
    schema = report.get("schema")
    if schema in AS_THIS_SCHEMA or schema not in READABLE_REPORT_SCHEMAS:
        return report
    return _fields_renamed(report)


def _jsonl(path: Path) -> list:
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()]


def _facts(value: dict, report: dict, explains: str) -> dict:
    """``value`` as a check compares it with what ``endings.py`` gives. The sentence that explains
    it, the field ``explains``, is worded by the code that wrote the report, so it's only compared
    on a report with the current schema."""
    if report.get("schema") in AS_THIS_SCHEMA:
        return value
    return {key: one for key, one in value.items() if key != explains}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as held:
        for block in iter(lambda: held.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _short(sha: str) -> str:
    return (sha or "(none)")[:12]


def _counted(count: int, noun: str) -> str:
    """A count in a sentence: ``1 file``, ``2 files``."""
    return f"{count:,} {noun if count == 1 else noun + 's'}"


# -- files ------------------------------------------------------------------------------


def _files(root: Path, manifest: dict) -> "tuple[str, list[str]]":
    """Every file in the manifest matches its sha256, and the folder has no other files."""
    problems = []
    if manifest.get("schema") != EXPORT_SCHEMA:
        problems.append(f"{MANIFEST} has schema {manifest.get('schema')!r}, but this check reads "
                        f"{EXPORT_SCHEMA!r}")
    listed = manifest.get("files") or {}
    for path, sha in sorted(listed.items()):
        held = root / path
        if not held.is_file():
            problems.append(f"{path} is listed in the manifest but isn't in the folder")
        elif _sha256(held) != sha:
            problems.append(f"{path} doesn't match its sha256 in the manifest: the file was "
                            "changed")
    for held in sorted(root.rglob("*")):
        relative = held.relative_to(root).as_posix()
        if (held.is_file() and relative != MANIFEST and relative not in listed
                and "__pycache__" not in held.parts):
            problems.append(f"{relative} is in the folder but isn't listed in the manifest")
    return f"all {len(listed)} files match the sha256 in the manifest", problems


# -- the record -------------------------------------------------------------------------


def _record(root: Path, manifest: dict) -> dict:
    """The run's files in the export."""
    run = root / RUN
    report = _report_as_current(_json(root / manifest["report"]))
    snapshot = _json(run / "package_snapshot.json")
    rows = _jsonl(run / "episodes.jsonl")
    statements = {one["name"]: one["statement"] for one in snapshot.get("requirements") or ()}
    statements.update({one["requirement"]: one.get("statement") or statements.get(
        one["requirement"], "") for one in report.get("requirements") or ()})
    return {"report": report, "report_path": manifest["report"],
            "lineage": _json(run / "lineage.json"), "snapshot": snapshot,
            "rows": {str(row.get("episode")): row for row in rows},
            "planned": _jsonl(run / "planned_episodes.jsonl"),
            "failed": _jsonl(run / "failed_to_run.jsonl"),
            "statements": statements}


def _run_files(root: Path, manifest: dict, record: dict) -> "tuple[str, list[str]]":
    """Each of the run's files matches its lineage. Each package file matches the report, and those
    sha256s make up the report's package sha256. The report, the lineage and the snapshot agree on
    the package played."""
    problems = []
    lineage, snapshot, report = record["lineage"], record["snapshot"], record["report"]
    recorded = {entry["path"]: entry for entry in (lineage.get("artifacts") or {}).values()
                if isinstance(entry, dict) and isinstance(entry.get("path"), str)}
    held = [path for path in manifest.get("files") or {} if path.startswith(f"{RUN}/")]
    for path in sorted(held):
        inside = path[len(RUN) + 1:]
        if inside == "lineage.json":
            continue
        entry = recorded.get(inside)
        if entry is None:
            problems.append(f"{path} isn't in the run's lineage")
            continue
        data = (root / path).read_bytes()
        size = entry.get("bytes")
        if isinstance(size, int):
            whole = (len(data) >= size and hashlib.sha256(data[:size]).hexdigest()
                     == entry["sha256"] and _whole_rows(data[size:], inside))
        else:
            whole = hashlib.sha256(data).hexdigest() == entry["sha256"]
        if not whole:
            problems.append(f"{path} doesn't match the run's lineage: its sha256 differs")
    package = report.get("package") or {}
    files = package.get("files") or {}
    copied = (manifest.get("package") or {}).get("files") or {}
    for name, at in sorted(copied.items()):
        if at is None:
            continue
        if name not in files:
            problems.append(f"{at} isn't a file of the package the run was judged with")
        elif _sha256(root / at) != files[name]:
            problems.append(f"{at} doesn't match {name} in the package the run was judged with: "
                            "its sha256 differs from the report's")
    metrics = (manifest.get("package") or {}).get("metrics")
    if metrics is not None and _sha256(root / metrics) != package.get("metrics_sha256"):
        problems.append(f"{metrics} isn't the file the report ran: its sha256 differs from the "
                        "report's")
    standards = package.get("standards")
    problems += _standards(standards, report, manifest)
    tools = package.get("tools")
    made = {"name": report.get("package_name"), "files": files,
            **({"tools": tools} if tools else {}),
            **({"standards": standards} if standards else {})}
    named = hashlib.sha256(json.dumps(made, sort_keys=True,
                                      separators=(",", ":")).encode()).hexdigest()
    if named != package.get("sha256"):
        problems.append("the package sha256 in the report doesn't match the package's files, "
                        f"tools and adopted standards: those give {_short(named)}, and the report "
                        f"says {_short(package.get('sha256'))}")
    played = (report.get("run") or {}).get("package_sha256")
    if not (played == snapshot.get("sha256") == (lineage.get("package") or {}).get("sha256")):
        problems.append("the report, the lineage and the package snapshot disagree on which "
                        f"package was played: {_short(played)}, "
                        f"{_short((lineage.get('package') or {}).get('sha256'))} and "
                        f"{_short(snapshot.get('sha256'))}")
    if (report.get("run") or {}).get("run_id") != lineage.get("run_id"):
        problems.append(f"the report is for run {(report.get('run') or {}).get('run_id')}, but the "
                        f"lineage is for run {lineage.get('run_id')}")
    included = sum(1 for at in copied.values() if at is not None)
    package_said = (f"{_counted(included, 'package file')} against the report" if included
                    else "the package's sha256 against the report (this export includes none of "
                         "the package's files)")
    adopted = (f", and {_counted(len(standards), 'adopted standard')} by the sha256 of text and "
               "code" if standards else "")
    return (f"checked {_counted(len(held), 'run file')} against the run's lineage, "
            f"{package_said}{adopted}"), problems


#: A sha256, in hex.
_SHA256 = re.compile(r"[0-9a-f]{64}")


def _standards(standards, report: dict, manifest: dict) -> "list[str]":
    """What's wrong with the standards adopted by the report's package: one isn't identified by
    name, version and the sha256 of its text and code, the manifest lists different ones, or a rule
    the report judges belongs to none of them."""
    if not isinstance(standards, list):
        return ["the report doesn't list the standards adopted by the package the run was judged "
                "with"]
    problems = []
    for one in standards:
        if not (isinstance(one, dict) and isinstance(one.get("name"), str)
                and isinstance(one.get("version"), int)
                and all(isinstance(one.get(field), str) and _SHA256.fullmatch(one[field])
                        for field in ("text_sha256", "code_sha256"))):
            problems.append(f"the report lists an adopted standard as {one!r}, not by its name, "
                            "version and the sha256 of its text and code")
    if standards != (manifest.get("package") or {}).get("standards"):
        problems.append("the manifest and the report list different adopted standards")
    named = {f"{one.get('name')}, version {one.get('version')}" for one in standards
             if isinstance(one, dict)}
    judged = sorted({str(one.get("section")) for one in report.get("requirements") or ()
                     if ", version " in str(one.get("section"))} - named)
    problems += [f"the report judges rules from {section}, but has no sha256 for its code"
                 for section in judged]
    return problems


#: Each append-only file, by its name in the run, with the start of its rows' schema.
_APPENDED = {"labels.jsonl": "evenwhen.reading.", "samples.jsonl": "evenwhen.selection.",
             "readings.jsonl": "evenwhen.reading.", "selections.jsonl": "evenwhen.selection."}


def _whole_rows(data: bytes, inside: str) -> bool:
    """Whether ``data``, the bytes of a file after those the lineage counted, is whole rows of that
    file's kind: a label or sample added by a second pass."""
    begins = _APPENDED.get(inside)
    if not data:
        return True
    if begins is None:
        return False
    if not data.endswith(b"\n"):
        return False
    for line in data.split(b"\n")[:-1]:
        try:
            row = json.loads(line.decode("utf-8"))
        except ValueError:
            return False
        if not (isinstance(row, dict) and str(row.get("schema", "")).startswith(begins)):
            return False
    return True


# -- answers ----------------------------------------------------------------------------


def _answers(report: dict) -> "tuple[str, list[str]]":
    """The report has a schema this check reads, and every answer from a model is marked
    experimental, with each of its flags, exactly where the audio judge gave it: the audio judge
    of the judging that judged its rule last, where that is a model other than the judge."""
    problems = []
    if report.get("schema") not in READABLE_REPORT_SCHEMAS:
        problems.append(f"the report has schema {report.get('schema')!r}, but this check reads "
                        f"{REPORT_SCHEMA!r}")
    marks = report.get("schema") in MARKED_SCHEMAS
    judgings = report.get("judgings") or []
    checked = heard = 0
    for episode, name, row in _readings(report):
        if row.get("outcome") is None or row.get("decided_by") == CODE:
            continue
        checked += 1
        judging = next((one for one in reversed(judgings)
                        if name in (one.get("requirements") or ())), {})
        ear = (_judge_named(judging.get("audio_judge_model"),
                            judging.get("audio_judge_reasoning_effort"))
               if judging.get("audio_judge_model") else None)
        if ear is None or ear == _judge_named(judging.get("judge_model"),
                                              judging.get("judge_reasoning_effort")):
            continue
        by_ear = row.get("decided_by") == ear
        heard += by_ear
        said = {row.get(EXPERIMENTAL) is True,
                *(flag.get(EXPERIMENTAL) is True for flag in row.get("flags") or ()
                  if flag.get("decided_by") != CODE)}
        if marks and said != {by_ear}:
            problems.append(f"conversation {episode.get('conversation_id')}, {name}: "
                            + ("the audio judge gave this answer, but it isn't marked experimental"
                               if by_ear else
                               "it's marked experimental, but the audio judge didn't give it"))
    return (f"checked {_counted(checked, 'model answer')}"
            + (f", {heard} of them from the audio judge and each of those marked experimental, "
               "since Evenwhen has not measured how often the audio judge is right, and its flags "
               "counted apart" if heard else "")), problems


def _judge_named(model, effort) -> str:
    """A judging model as a report names who decided an answer: its model, and the effort it
    reasons at where it reasons."""
    return str(model) if effort in (None, "none") else f"{model} reasoning at {effort}"


# -- quotes -----------------------------------------------------------------------------


def _readings(report: dict):
    """Each answer on a conversation, with its conversation and rule: the outcome itself or, if a
    truncated conversation left it undecided, the answer set aside."""
    for episode in report.get("conversations") or ():
        for row in episode.get("requirements") or ():
            yield episode, row["requirement"], _read(row)


def _read(row: dict) -> dict:
    """The answer one rule got: its row, or what a truncated conversation set aside."""
    return row["set_aside"] if isinstance(row.get("set_aside"), dict) else row


def _quotes(record: dict, report: dict) -> "tuple[str, list[str]]":
    """Every quote of the conversation behind a flag appears in the turns of whoever the report
    says said it, and every quote of a call's recording among the words of its turns at the times
    given. Counted per flag."""
    problems = []
    checked = called = elsewhere = omissions = moments = 0
    held = record["snapshot"].get("names") or {}
    names = (held["agent"], held["counterpart"]) if "agent" in held and "counterpart" in held \
        else None
    for episode, name, reading in _readings(report):
        row_of = record["rows"].get(str(episode.get("conversation_id"))) or {}
        for flag in reading.get("flags") or ():
            if flag.get("decided_by") == CODE:
                continue
            if "moment" in flag:
                moments += 1
                continue
            if "quote" not in flag:
                omissions += 1
                continue
            label = str(flag["quote"].get("in") or "")
            if not _QUOTES.of_a_turn(label) or (
                    _QUOTES.folded_label(label) != _QUOTES.folded_label(RECORDING)
                    and flag.get("said_by") not in TURNS_OF):
                elsewhere += 1
                continue
            why = _unfound(flag, row_of, names)
            if why is None:
                called += 1
                continue
            checked += 1
            if why:
                problems.append(f"conversation {episode.get('conversation_id')}, {name}: {why}")
    return (f"checked {_counted(checked, 'quote')} of the conversation behind flags: each appears "
            f"word for word in the turns the report says. {_counted(called, 'quote')} of a call "
            f"the agent made and {_counted(elsewhere, 'quote')} of a tool's result, the records "
            f"or a document {'was' if called + elsewhere == 1 else 'were'} found by the judge and "
            f"not checked here. {_counted(omissions, 'flag')} for an omission and "
            f"{_counted(moments, 'flag')} on a moment the rule's code found had no quote to "
            "check"), problems


#: Whose turns a quote of the conversation can be in, by the name the report gives them, and how
#: a quote in neither's is said.
TURNS_OF = {"agent": "the agent's turns", "counterpart": "the simulated user's turns"}
NO_TURN = "no one's turn"


def _unfound(flag: dict, row: dict, names) -> "str | None":
    """Why a quote of the conversation isn't in the turns the report says, or empty if it is; None
    for a quote that isn't among their words and names a call of theirs, which quotes the call as
    the judge was shown it. A quote of a recording is among the words of the turns the report says
    at the times it gives. ``names`` are the agent's and the simulated user's names, which a quote
    copied with a turn's heading carries."""
    quote = flag["quote"]
    words = str(quote.get("words") or "")
    if _QUOTES.folded_label(str(quote.get("in") or "")) == _QUOTES.folded_label(RECORDING):
        speech = row.get("speech") or {}
        seconds = max((one.get("seconds") or 0.0 for one in
                       (speech.get("recordings") or {}).values()), default=0.0)
        heard = speech.get("words") or ()
        span = (float(quote["from"]), float(quote["to"])) if "from" in quote else None
        if span is None or not _QUOTES.heard_in(words, span, heard, seconds):
            return (f"the quote {words!r} isn't among the transcript's words from "
                    f"{quote.get('from')}s to {quote.get('to')}s of the recording")
        made = _QUOTES.heard_from(words, span, heard, seconds)
        if flag.get("said_by") != made:
            return (f"the report puts the quote {words!r} in "
                    f"{TURNS_OF.get(flag.get('said_by'), NO_TURN)}, but it's in "
                    f"{TURNS_OF.get(made, NO_TURN)}")
        return ""
    turns = [turn for turn in row.get("turns") or () if turn.get("sender") == flag["said_by"]]
    if words.strip() and _QUOTES.quoted_from(words, [str(turn.get("text") or "")
                                                     for turn in turns], names) is not None:
        return ""
    folded = _QUOTES.folded_text(words)
    if any(_QUOTES.folded_text(str(call.get("name") or "")) in folded
           for turn in turns for call in turn.get("calls") or () if call.get("name")):
        return None
    return f"the quote {words!r} isn't in {TURNS_OF[flag['said_by']]}"


# -- code -------------------------------------------------------------------------------


def _code(root: Path, manifest: dict, record: dict) -> "tuple[str, list[str]]":
    """Every result from code follows from what the code recorded."""
    problems = []
    checked = lines = 0
    by_name = {}
    for name, at in ((manifest.get("package") or {}).get("files") or {}).items():
        if at is not None:
            by_name.setdefault(Path(name).name, []).append(root / at)
    for episode in record["report"].get("conversations") or ():
        rows = []
        for held in episode.get("requirements") or ():
            rows += [held] if _read(held) is held else [held, _read(held)]
        for row in rows:
            if row.get("decided_by") != CODE or row.get("outcome") is None:
                continue
            checked += 1
            where = f"conversation {episode.get('conversation_id')}, {row['requirement']}"
            flags = row.get("flags") or []
            outcome = row["outcome"]
            if row.get("asked") and not (
                    outcome == NO_BREACH
                    and str(row.get("reason") or "").startswith(HELD_OVER_THE_PAGE)):
                problems.append(f"{where}: code decided it, but it refers to a prompt")
            if any(flag.get("decided_by") != CODE for flag in flags):
                problems.append(f"{where}: code decided it, but one of its flags comes from a "
                                "model")
            if outcome == BREACH and not flags:
                problems.append(f"{where}: code flagged it, but no check failed")
            if outcome != BREACH and flags:
                problems.append(f"{where}: code decided {outcome!r}, but it has a failed check, "
                                "which should make it a flag")
            if outcome == CANT_TELL and not row.get("reason"):
                problems.append(f"{where}: code answered can't tell, but gives no reason")
            for flag in flags:
                file, _, line = str(flag.get("where") or "").rpartition(":")
                if not file or not line.isdigit() or not isinstance(flag.get("reads"), list):
                    problems.append(f"{where}: its failed check gives no line of code, or no "
                                    "values read")
                    continue
                held = by_name.get(file)
                if not held:
                    continue
                if len(held) == 1:
                    text = held[0].read_text(encoding="utf-8").splitlines()
                    lines += 1
                    if not (0 < int(line) <= len(text) and "check(" in text[int(line) - 1]):
                        problems.append(f"{where}: its failed check points to {flag['where']}, and "
                                        "that line of the package's code isn't a check")
    shown = (f", and {_counted(lines, 'failed check')} against the package's code" if lines
             else "")
    return (f"checked {_counted(checked, 'code-check result')} against what the code "
            f"recorded{shown}"), problems


# -- counts -----------------------------------------------------------------------------


def _counts(record: dict) -> "tuple[str, list[str]]":
    """Each conversation is judged according to how it ended (:func:`_judged_as_it_ended`); and
    what the report leaves undecided and its counts follow from its conversations and their
    answers. A conversation that wasn't played, such as one the agent never replied in, isn't in the
    report (``endings.py``)."""
    report = record["report"]
    rows = {name: row for name, row in record["rows"].items() if _ENDINGS.played(row)}
    episodes = list(report.get("conversations") or ())
    problems = []
    named = {str(one.get("conversation_id")): one for one in episodes}
    if set(named) != set(rows):
        problems.append(f"the report has {_counted(len(named), 'conversation')}, but the run "
                        f"played {len(rows)}. These differ: {sorted(set(named) ^ set(rows))[:3]}")
    for name, episode in named.items():
        row = rows.get(name)
        if row is None:
            continue
        if episode.get("scenario") != row.get("scenario"):
            problems.append(f"conversation {name}: the report says scenario "
                            f"{episode.get('scenario')}, but the run played {row.get('scenario')}")
        execution = episode.get("execution") or {}
        if execution.get("stop_reason") != row.get("stop_reason"):
            problems.append(f"conversation {name}: the report says it stopped because of "
                            f"{execution.get('stop_reason')}, but the run says "
                            f"{row.get('stop_reason')}")
        if execution.get("state") == COMPLETED and row.get("status") != COMPLETED:
            problems.append(f"conversation {name}: the report says it completed, but it didn't")
        problems += _judged_as_it_ended(name, episode, row, report)
    problems += _judged_again(report)
    in_scope = list((report.get("run_summary") or {}).get("requirements_in_scope") or ())
    receipt = report.get("run_summary") or {}
    if receipt.get("played") != len(rows):
        problems.append(f"the run summary says {receipt.get('played')} conversations were played, "
                        f"but the run has {len(rows)}")
    if record["planned"] and receipt.get("planned") != len(record["planned"]):
        problems.append(f"the run summary says {receipt.get('planned')} conversations were "
                        f"planned, but the run planned {len(record['planned'])}")
    for state in ("interrupted", "invalid"):
        count = sum(1 for one in episodes if (one.get("execution") or {}).get("state") == state)
        if (report.get("truncated") or {}).get(state) != count:
            problems.append(f"the report counts {(report.get('truncated') or {}).get(state)} "
                            f"conversations as {state}, but its conversations show {count}")
    problems += _metric_figures(report)
    problems += _not_decided(report, episodes, rows, record)
    problems += _requirements(report, episodes, in_scope)
    problems += _scenarios(report, episodes)
    return ("the report's counts and what it leaves undecided follow from its "
            f"{_counted(len(episodes), 'conversation')} and their answers"), problems


def _judged_as_it_ended(name: str, episode: dict, row: dict, report: dict) -> "list[str]":
    """What's wrong with how the report judged one conversation, given how the run recorded its
    ending in ``row``: its truncation isn't what ``endings.py`` reads off the row, or a rule's
    outcome isn't what ``endings.py`` makes of it. An answer the rest of the conversation couldn't
    change counts. One it could have changed is set aside as undecided."""
    try:
        cut = _ENDINGS.cut_off(row)
    except ValueError as refused:
        return [f"conversation {name}: {refused}"]
    if episode.get("truncated") != cut:
        return [f"conversation {name}: the report gives its truncation as "
                f"{episode.get('truncated')}, but the run's record of how it ended says {cut}"]
    problems = []
    for held in episode.get("requirements") or ():
        try:
            made = _ENDINGS.as_cut_off(_read(held), cut)
        except KeyError as missing:
            made = {"missing": str(missing)}
        if _facts(made, report, "reason") != _facts(held, report, "reason"):
            said = ("is undecided because the conversation was truncated" if "set_aside" in held
                    else f"has the answer {held.get('outcome')!r}")
            problems.append(f"conversation {name}, {held.get('requirement')}: the report says it "
                            f"{said}, but given how the conversation ended "
                            + ("its answer counts" if "set_aside" in held
                               else "it should be undecided because the conversation was "
                                    "truncated"))
    return problems


def _metric_figures(report: dict) -> "list[str]":
    """What's wrong with the report's quality metrics: a figure, over the run, a scenario or a
    manner, that doesn't follow from the values its conversations hold. A report of an earlier
    schema states figures this file doesn't work out."""
    found = report.get("metrics")
    if not found or report.get("schema") not in WITH_METRIC_UNITS:
        return []
    held = [one for one in report.get("conversations") or () if "metrics" in one]
    problems = _figures_follow(found.get("figures") or (), held, "over the run")
    for key in ("scenario", "manner"):
        for group in found.get(f"by_{key}") or ():
            problems += _figures_follow(group.get("figures") or (),
                                        [one for one in held if one.get(key) == group[key]],
                                        f"for the {key} {group[key]!r}")
    return problems


def _figures_follow(figures: "list[dict]", held: "list[dict]", where: str) -> "list[str]":
    """What's wrong with each of ``figures`` as what the conversations ``held`` hold gives it,
    each within the rounding a figure takes."""
    problems = []
    for figure in figures:
        name = figure.get("metric")
        applies = [value for one in held
                   if (value := _metric_value(one["metrics"], str(name))) is not None]
        values = ([item for one in applies for item in one] if "items" in figure else applies)
        made = {"conversations": len(applies), "mean": None, "median": None, "p90": None,
                "max": None}
        if "items" in figure:
            made["items"] = len(values)
        if values:
            made.update({"mean": statistics.fmean(values), "median": statistics.median(values),
                         "max": max(values),
                         "p90": (values[0] if len(values) == 1 else statistics.quantiles(
                             values, n=10, method="inclusive")[-1])})
        for field, value in made.items():
            said = figure.get(field)
            if said != value and (said is None or value is None or abs(said - value) > 0.00051):
                problems.append(f"the metric {name}'s {field} {where} is {said}, but the "
                                f"conversations' values give {value}")
    return problems


def _metric_value(measures: dict, name: str):
    """The metric ``name`` in a conversation's metrics, by its path; None where any step of it is,
    or the conversation doesn't hold it."""
    held = measures
    for step in name.split("."):
        if held is None:
            return None
        held = held.get(step)
    return held


def _judged_again(report: dict) -> "list[str]":
    """What's wrong with what the report says about re-judging the run: a conversation lists
    re-judged rules though the report doesn't say the run was re-judged, or lists none though it
    does; or a re-judged rule has no last answer recorded, or no outcome on its conversation. The
    earlier answers are taken as recorded, since the reports they were written to aren't in this
    export."""
    episodes = list(report.get("conversations") or ())
    if report.get("re_judged") is None:
        return [f"conversation {one.get('conversation_id')}: it lists re-judged rules, but the "
                "report doesn't say the run was re-judged"
                for one in episodes if "re_judged" in one]
    problems = []
    for episode in episodes:
        name = episode.get("conversation_id")
        block = episode.get("re_judged")
        if not isinstance(block, dict):
            problems.append(f"conversation {name}: the report says the run was re-judged, but "
                            "lists nothing re-judged on this conversation")
            continue
        held = {row.get("requirement") for row in episode.get("requirements") or ()}
        for one in block.get("requirements") or ():
            if not isinstance(one, dict) or not isinstance(one.get("before"), (dict, type(None))):
                problems.append(f"conversation {name}: the report lists a re-judged rule as "
                                f"{one!r}, without its last answer")
                continue
            if one.get("requirement") not in held:
                problems.append(f"conversation {name}: the report says it re-judged "
                                f"{one.get('requirement')}, but has no outcome for it")
    return problems


def _not_decided(report: dict, episodes: list, rows: dict, record: dict) -> "list[str]":
    """Everything the report leaves undecided is what its conversations leave undecided: each
    planned conversation not played, and each outcome of ambiguous or can't tell, faulted or
    pending. Those a truncated conversation left undecided are listed together, once for the
    conversation."""
    found = set()
    played = set(rows)
    for one in record["planned"]:
        if str(one.get("episode")) not in played:
            found.add((str(one.get("episode")), None))
    for episode in episodes:
        name = str(episode.get("conversation_id"))
        for row in episode.get("requirements") or ():
            if row.get("pending") or row.get("outcome") in (None, CANT_TELL, AMBIGUOUS):
                found.add((name, row["requirement"]))
    said = {(str(one.get("conversation_id")), requirement)
            for one in report.get("not_decided") or ()
            for requirement in one.get("requirements") or [one.get("requirement")]}
    problems = []
    for episode, requirement in sorted(said - found, key=str):
        problems.append("the report leaves conversation "
                        f"{episode}{', ' + requirement if requirement else ''} undecided, but its "
                        "conversations decide it")
    for episode, requirement in sorted(found - said, key=str):
        problems.append(f"conversation {episode}{', ' + requirement if requirement else ''} is "
                        "undecided, but the report doesn't say so")
    return problems


def _came_up(row: dict) -> bool:
    """Whether a rule applied on a conversation, whoever decided it."""
    return row.get("outcome") in (BREACH, NO_BREACH, AMBIGUOUS)


def _tally(rows: list) -> dict:
    counts = {outcome: 0 for outcome in OUTCOMES}
    faulted = no_answer = by_code = by_model = experimental = 0
    for row in rows:
        if row.get("pending"):
            continue
        if row.get("outcome") is None:
            faulted += 1
        elif row.get("no_answer"):
            no_answer += 1
        else:
            counts[row["outcome"]] += 1
            experimental += row["outcome"] == BREACH and row.get(EXPERIMENTAL) is True
            if _came_up(row):
                by_code += row.get("decided_by") == CODE
                by_model += row.get("decided_by") != CODE
    return {"conversations": len(rows), "outcomes": counts, "faulted": faulted,
            "no_answer": no_answer, "system_failed": faulted + no_answer,
            "came_up": {"by_code": by_code, "by_model": by_model},
            **({"experimental_flags": experimental} if experimental else {})}


def _requirements(report: dict, episodes: list, in_scope: list) -> "list[str]":
    """Each rule's counts over the conversations, and the scenarios that cover it, ``covered_by``,
    from what each scenario's summary says it covers, in the report's scenario order."""
    problems = []
    rolled = {one.get("requirement"): one for one in report.get("requirements") or ()}
    if list(rolled) != in_scope:
        problems.append("the report's rules aren't the ones its run summary lists as in scope")
    for name, rollup in rolled.items():
        mine = [(one, row) for one in episodes for row in one.get("requirements") or ()
                if row["requirement"] == name]
        tally = _tally([row for _, row in mine])
        held = {key: rollup.get(key) for key in tally}
        if held != tally:
            problems.append(f"{name}: the report counts {held}, but its conversations give {tally}")
        exercised = list(dict.fromkeys(one["scenario"] for one, row in mine if _came_up(row)))
        if rollup.get("exercised_by") != exercised:
            problems.append(f"{name}: the report says it applied in {rollup.get('exercised_by')}, "
                            f"but its conversations say {exercised}")
        pressed = [one.get("scenario") for one in report.get("scenarios") or ()
                   if name in (one.get("covers") or ())]
        if rollup.get("covered_by") != pressed:
            problems.append(f"{name}: the report says {rollup.get('covered_by')} cover it, but its "
                            f"scenarios say {pressed}")
        on_them = [row for one, row in mine if one["scenario"] in pressed
                   and row.get("pending") is not True]
        covered = {"conversations": len(on_them), "came_up": sum(map(_came_up, on_them))}
        if (report.get("schema") in MARKED_SCHEMAS or "covered" in rollup) \
                and rollup.get("covered") != covered:
            problems.append(f"{name}: the report says it applied on {rollup.get('covered')} of the "
                            "conversations of the scenarios that cover it, but they give "
                            f"{covered}")
        for manner in rollup.get("by_manner") or ():
            tally = _tally([row for one, row in mine if one.get("manner") == manner["manner"]])
            held = {key: manner.get(key) for key in tally}
            if held != tally:
                problems.append(f"{name}, manner {manner['manner']!r}: the report counts {held}, "
                                f"but its conversations give {tally}")
    return problems


def _scenarios(report: dict, episodes: list) -> "list[str]":
    """Each scenario's counts over its conversations. If a brief check ran on them, also its
    answers, ``brief``, and the conversations the scenario wasn't tested on, ``not_tested``: each
    one where the simulated user left its brief and the conversation didn't reach the situation the
    brief is built around, ``reached`` false, with the quote where it left its brief (in
    ``evenwhen.report.v101``, the quote the brief check's answer on the situation rested on)."""
    problems = []
    for rollup in report.get("scenarios") or ():
        name = rollup.get("scenario")
        mine = [one for one in episodes if one.get("scenario") == name]
        exercised, breached = [], []
        for one in mine:
            for row in one.get("requirements") or ():
                if _came_up(row) and row["requirement"] not in exercised:
                    exercised.append(row["requirement"])
                if row.get("outcome") == BREACH and row["requirement"] not in breached:
                    breached.append(row["requirement"])
        execution = {state: sum(1 for one in mine
                                if (one.get("execution") or {}).get("state") == state)
                     for state in EXECUTIONS}
        made = {"conversations": len(mine), "execution": execution, "exercised": exercised,
                "breach": breached}
        read = [one["brief"] if isinstance(one["brief"], dict) else {}
                for one in mine if "brief" in one]
        if read:
            followed = [one.get("followed") for one in read]
            made["brief"] = {"followed": followed.count(True),
                             "not_followed": followed.count(False),
                             "undecided": followed.count(None)}
            quoted = "reached_quote" if report.get("schema") == "evenwhen.report.v101" else "quote"
            made["not_tested"] = [{"conversation_id": one.get("conversation_id"),
                                   "quote": one["brief"].get(quoted)}
                                  for one in mine if isinstance(one.get("brief"), dict)
                                  and one["brief"].get("reached") is False]
        held = {key: rollup.get(key) for key in made}
        differs = sorted([*(key for key in made if held[key] != made[key]),
                          *(key for key in ("brief", "not_tested")
                            if key in rollup and key not in made)])
        if differs:
            problems.append(f"scenario {name}: the report's {', '.join(differs)} "
                            f"{'does' if len(differs) == 1 else 'do'}n't follow from its "
                            "conversations")
    return problems


# -- the second pass --------------------------------------------------------------------


def _second_pass(root: Path, second: dict, record: dict) -> "list[tuple[str, str, list[str]]]":
    """The checks of the second pass ``second``, as the manifest describes it: each of its reports
    compared with the run's report and its label table, and its quotes checked like the run's own;
    and what the labels say of each flag from a model. The report of a pass the manifest says was
    taken against another judging of the run isn't in the record."""
    annotator = str(second.get("annotator"))
    left_out = list(second.get("left_out") or ())
    labels = [row for row in (_jsonl(root / second["table"]) if second.get("table") else ())
              if row.get("reader") == annotator]
    run_id = record["lineage"].get("run_id")
    found = []
    reports = [_report_as_current(_json(root / at)) for at in second.get("reports") or ()]
    for at, report in zip(second.get("reports") or (), reports, strict=True):
        problems = _beside(record, report, labels)
        if (report.get("run") or {}).get("run_id") != run_id:
            problems = [f"{at} is a report for run {(report.get('run') or {}).get('run_id')}, but "
                        f"the lineage is for run {run_id}", *problems]
        found.append(("second pass answers", f"checked {at} against the run's report and its "
                      "label table: each flag it re-read was asked on the run judge's prompt, and "
                      "each answer has its label", problems))
        found.append(("second pass quotes", *_quotes(record, report)))
    holds = _labels(annotator, labels, record, reports)
    if left_out:
        single = len(left_out) == 1
        holds += (f". The report{'' if single else 's'} of {len(left_out)} second "
                  f"pass{'' if single else 'es'} by the same annotator ({', '.join(left_out)}) "
                  f"{'was' if single else 'were'} left out of the record: "
                  f"{'it' if single else 'they'} re-read flags of another judging of the run, on "
                  "prompts this report's judge wasn't sent")
    found.append(("second pass labels", holds, []))
    return found


def _beside(record: dict, report: dict, labels: "list[dict]") -> "list[str]":
    """What's wrong with the second pass's report compared with the run's own and its label table: a
    flag it re-read wasn't asked on the prompt the run's judge was, by the prompt's sha256, or an
    answer has no label with the same value on the prompt it rests on. Since the prompts match, the
    annotator saw nothing of what the judge answered."""
    asked = {(str(episode.get("conversation_id")),
              row["requirement"]): list(_read(row).get("asked") or ())
             for episode in record["report"].get("conversations") or ()
             for row in episode.get("requirements") or ()}
    on = {str(row.get("page")): row for row in labels}
    problems = []
    for episode, name, reading in _readings(report):
        where = f"conversation {episode.get('conversation_id')}, {name}"
        mine = list(reading.get("asked") or ())
        theirs = asked.get((str(episode.get("conversation_id")), name))
        if mine and theirs and mine[0] != theirs[0]:
            problems.append(f"{where}: the second pass was sent prompt {_short(mine[0])}, but the "
                            f"run's judge was sent prompt {_short(theirs[0])}")
        if not mine or reading.get("outcome") is None or reading.get("no_answer"):
            continue
        label = on.get(mine[-1])
        if label is None:
            problems.append(f"{where}: the second pass's report has the answer "
                            f"{reading.get('outcome')!r} on prompt {_short(mine[-1])}, but its "
                            "label table has no label for that prompt")
        elif label.get("value") != reading.get("outcome"):
            problems.append(f"{where}: the second pass's report has the answer "
                            f"{reading.get('outcome')!r}, but its label says "
                            f"{label.get('value')!r}")
    return problems


def _labels(annotator: str, labels: "list[dict]", record: dict, reports: "list[dict]") -> str:
    """Whether each flag from a model in the run's report was confirmed, rejected or not re-read,
    by the labels by ``annotator``: each label goes with the flag first asked on the prompt it
    answered or, where the second pass's report says its answer was asked again, on the prompt
    its answer was first asked on; a later label replaces an earlier one."""
    first = {page: page for flag in _flagged(record["report"])
             for page in list(_read(flag).get("asked") or ())[:1]}
    first.update({page: list(reading.get("asked"))[0] for report in reports
                  for _episode, _name, reading in _readings(report)
                  for page in reading.get("asked") or ()})
    came_to: dict = {}
    for row in labels:
        if row.get("page") in first:
            came_to[first[row["page"]]] = row.get("value")
    tally = {"confirmed": 0, "rejected": 0, "not re-read": 0}
    for flag in _flagged(record["report"]):
        value = came_to.get(next(iter(flag.get("asked") or ()), ""))
        tally["not re-read" if value is None else "confirmed" if value == BREACH
              else "rejected"] += 1
    return (f"read {_counted(len(labels), 'label')} by {annotator}. Of the run's "
            f"{_counted(sum(tally.values()), 'flag')} from a model: {tally['confirmed']} "
            f"confirmed, {tally['rejected']} rejected and {tally['not re-read']} not re-read")


def _flagged(report: dict) -> "list[dict]":
    """Each flag from a model in ``report``, by its row. An annotator can't change a flag from code.
    """
    return [row for episode in report.get("conversations") or ()
            for row in episode.get("requirements") or ()
            if row.get("outcome") == BREACH and row.get("decided_by") != CODE]


# -- what isn't checked -----------------------------------------------------------------


def _not_checked(manifest: dict, record: dict) -> "list[str]":
    """What this check can't establish about this record, in sentences."""
    said = [
        "Whether each model's answer was right: the record shows what the run concluded, not that "
        "each answer was correct. To measure that, use the package's mutants (does the run detect "
        "their injected faults?) and have people review the flags.",
        "What the judge was sent and what it replied: the record holds the results it gave back, "
        "with each prompt's sha256, not its prompts or replies. A quote of a call the agent made, "
        "of what a tool returned, of the records or of a document is as the judge found it.",
        "Whether each code check came out as recorded: that means running the rule's code on the "
        "conversation again, which needs Evenwhen (`evenwhen recheck`). Here, each flag from code "
        "shows the line of its check and the values the code read, plus the code itself if the "
        "export includes it.",
        "Who made this export: the manifest detects a file changed after it was written, but not "
        "a file changed along with a rewritten manifest. Compare the sha256 of manifest.json with "
        "the one `evenwhen export` printed, or compare the run's files with the originals.",
        "Whether the conversations happened as recorded: the conversations, calls and records are "
        "Evenwhen's own record of them, tied together by the run's lineage.",
    ]
    if record["report"].get("metrics"):
        said.append("Each quality metric's value on a conversation: a package's metric is its own "
                    "code and a call's built-in metrics read its recording, so working them out "
                    "again needs Evenwhen (`evenwhen recheck`). Here, each figure is checked "
                    "against the values the report holds.")
    said += [f"What Evenwhen's model calls cost: this record leaves out {', '.join(fields)} of "
             f"{path}." for path, fields in sorted((manifest.get("withheld") or {}).items())]
    if manifest.get("withheld"):
        said.append("The sha256 the run's lineage recorded of each file this record leaves a field "
                    "out of: the lineage here gives each as the record holds it.")
    if manifest.get("second_pass") is not None:
        said.append("Which conversation and rule a second-pass label's digests refer to: each "
                    "label is matched here to the flag whose prompt it answered.")
    if any(row.get("speech") for row in record["rows"].values()):
        said.append("On a call, whether the transcriber heard the recording correctly, and how "
                    "the audio judge interpreted it: a quote from a call is checked against the "
                    "transcript, not the audio.")
    again = record["report"].get("re_judged")
    if again:
        said.append("The reports from the run's earlier judging passes: they aren't in this "
                    "export. Each re-judged rule's previous answer, when it was given, its prompt "
                    "version, judge configuration and package are as this report records them.")
    missing = [name for name, at in ((manifest.get("package") or {}).get("files") or {}).items()
               if at is None]
    if missing:
        said.append(f"The package's code in {_counted(len(missing), 'file')} that the report has a "
                    f"sha256 for but this export doesn't include: {', '.join(sorted(missing))}.")
    standards = [f"{one.get('name')}, version {one.get('version')}, code "
                 f"{_short(str(one.get('code_sha256')))}"
                 for one in (record["report"].get("package") or {}).get("standards") or ()
                 if isinstance(one, dict)]
    if standards:
        said.append("The code of the rules in the standards the package adopts "
                    f"({'; '.join(standards)}): it's Evenwhen's code and isn't in this export. The "
                    "report identifies it by sha256: the code that judged the run is the Evenwhen "
                    "standard with that name and version whose code has that sha256.")
    return said


if __name__ == "__main__":
    sys.exit(main(sys.argv))
