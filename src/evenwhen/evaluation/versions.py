"""Which version of Evenwhen played a run and judged it, and the refusal of
figures that would combine more than one.

Figures stated together come from one version of Evenwhen. A run has two
sides, and both must match across the runs combined. A commit is compared by
the last change to the engine's code at or before it (:data:`ENGINE_PATHS`), so
a commit that changes only the notes kept beside the code is the same version.

**How it was played:** the commit that played its conversations, the schema
they were recorded under, and the simulated user's model and settings, and on a
spoken run the transcriber's model. A run carried from a recording
(`evaluation/carried.py`) was played by what played its source, as its lineage
records it (:func:`~evenwhen.runs.lineage.played_identity`), whatever commit
carried it; a copy whose lineage records nothing of that can't say what played
it.

**How it was judged:** the commit that judged it, the judge's prompt version,
the package version it was judged under, and the model and reasoning effort of
each stage: the judge, the brief check, the audio judge and the run's second
pass. Where no commit is recorded, as of an installed Evenwhen, its version
names the code. Where a model is reached and the key it is reached with are
left out.

A side played or judged from a tree with uncommitted changes, or one that
records neither a commit nor a version, can't be told apart from another
version, and neither can a report whose rows come from judgings of different
versions: such a run is never combined with another. One run on its own is
still read.

:func:`refuse_mixed` refuses runs that differ, naming every difference, each
side's value, and what to do. Nothing overrides it. :func:`why_not_built_on`
says why a judging can't build on an earlier report's rows.
"""
from __future__ import annotations

import functools
import json
import subprocess
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, NamedTuple

from evenwhen.core.command_line import command
from evenwhen.core.contracts import NO_REASONING
from evenwhen.core.data import read_jsonl
from evenwhen.core.judge_protocol import PROTOCOL_VERSION
from evenwhen.core.refusal import RefusedValue
from evenwhen.core.report_format import listed
from evenwhen.evaluation.judge_names import judge_name
from evenwhen.evaluation.judged_pairs import flags_by_a_model, judged_pairs
from evenwhen.evaluation.second_passes import second_pass_selections, second_passes_against
from evenwhen.evaluation.selections import ANNOTATOR
from evenwhen.runs import artifacts as run_artifacts
from evenwhen.runs import code_revision, lineage, lineage_schema

#: What a played run's version is told apart by, as a message names each part.
PLAYED_BY = "the commit that played it"
EPISODE_SCHEMA = "the episode schema"
SIMULATED_USER = "the simulated user's"
TRANSCRIBER = "the transcriber's model"
#: What a judging's version is told apart by.
JUDGED_BY = "the commit that judged it"
PROMPT_VERSION = "the judge's prompt version"
PACKAGE = "the package version it was judged under"
JUDGE = "the judge"
BRIEF_CHECK = "the brief check"
AUDIO_JUDGE = "the audio judge"
SECOND_PASS = "the second pass"
#: The models a judging asks, each with the effort it reasons at.
STAGES = (JUDGE, BRIEF_CHECK, AUDIO_JUDGE, SECOND_PASS)

#: The two sides of a version.
PLAYED, JUDGED = "played", "judged"

#: What a simulated user's recorded settings hold that says where and how its
#: model is reached, and not what it says.
_ROUTE = frozenset({"model", "base_url", "api_key_env", "timeout_seconds"})

#: What a part of a version reads as where it records none.
NONE = "none"
NOT_RECORDED = "not recorded"

#: Why a side can't be told apart from another version, as a sentence ends it.
_CANT_TELL = "so it can't be told apart from another version"

#: What a part of a version is compared as where it matches any other: the second pass of a
#: report with no flag a model decided, which no second pass would change, or of a sample's
#: report, which no second pass reads.
ANY = "any"


class Unknown(NamedTuple):
    """Why one side of a run's version can't be told apart from another: the ``side``, the
    ``why``, a sentence that follows the run's name, and what to do, ``fix``; or, of a copy
    whose lineage records nothing of what played its source, that source, ``copy_from``, which
    the fix copies forward again. ``cli_why`` is the ``why`` as the command line words it, where
    that names a command."""

    side: str
    why: str
    fix: str = ""
    copy_from: str | None = None
    cli_why: str = ""


class Version(NamedTuple):
    """One run's version, or one report's of it: ``name``, how a message names it, the run's
    directory or the report beside it; ``run``, its directory; ``played`` and ``judged``, each
    part by what a message calls it, as ``(compared, shown)``; ``unknown``, each
    :class:`Unknown`; ``stages``, each model of the judging, ``(model, effort)`` or None; and
    ``package``, the package's directory as the run or report records it."""

    name: str
    run: Path
    played: dict[str, tuple[Any, str]]
    judged: dict[str, tuple[Any, str]]
    unknown: list[Unknown]
    stages: dict[str, tuple[str, str] | None]
    package: str | None


def _part(value: Any) -> tuple[Any, str]:
    """A part of a version as it is compared and as a message shows it."""
    if value is None:
        return None, NONE
    shown = json.dumps(value, sort_keys=True) if isinstance(value, (dict, list)) else str(value)
    return json.dumps(value, sort_keys=True), shown


def _code(revision: Any, version: Any) -> tuple[tuple[Any, str], str | None]:
    """The code a side ran, as ``(compared, shown)``: its commit, or where it records none, the
    version of an installed Evenwhen; and why it can't be told apart from another version, or
    None. A commit from a tree with uncommitted changes names no one version, and neither does a
    side that records nothing."""
    revision = revision if isinstance(revision, Mapping) else {}
    sha = revision.get("git_sha") if revision.get("vcs") == "git" else None
    if isinstance(sha, str) and sha:
        dirty = revision.get("dirty") is not False
        code = _engine_commit(sha)
        return (code, code[:12]), "from a tree with uncommitted changes" if dirty else None
    if isinstance(version, str) and version and code_revision.SOURCE_TREE not in version \
            and version not in ("unavailable", "unknown"):
        return (f"evenwhen {version}", f"Evenwhen {version}"), None
    return (None, NOT_RECORDED), "with no commit or version recorded"


#: What decides how Evenwhen behaves, relative to the repository root: a commit that
#: changes none of it, such as one to the working notes beside the code, is the same version.
ENGINE_PATHS = ("src", "pyproject.toml", "uv.lock")
_ROOT = Path(__file__).resolve().parents[3]


@functools.lru_cache(maxsize=256)
def _engine_commit(sha: str) -> str:
    """The last commit at or before ``sha`` that changed the engine's code
    (:data:`ENGINE_PATHS`), in the repository this module is in: two commits
    with the same engine code name the same version. ``sha`` itself where git
    can't say, as for a commit this repository doesn't hold."""
    try:
        found = subprocess.run(["git", "-C", str(_ROOT), "rev-list", "-n", "1", sha, "--",
                                *ENGINE_PATHS], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return sha
    code = found.stdout.strip()
    return code if found.returncode == 0 and code else sha


def _episode_schema(run: Path) -> str | None:
    """The schema of the first conversation the run recorded, None where it recorded none."""
    path = run / run_artifacts.EPISODES
    if not path.is_file():
        return None
    for row in read_jsonl(path):
        return row.get("schema")
    return None


def _lineage(run: Path) -> dict[str, Any] | None:
    """The run's lineage, of any schema a reader reads."""
    return lineage_schema.load_lineage(run, schemas=lineage_schema.READABLE_LINEAGE_SCHEMAS)


def played(run: str | Path, held: Mapping[str, Any] | None = None,
           name: str | None = None) -> Version:
    """The version that played the run at ``run``, from its lineage, ``held`` where it is read
    already; ``name`` is how a message names it, the run by default."""
    run = Path(run)
    name = name or str(run)
    held = held if held is not None else _lineage(run)
    if held is None:
        return Version(name, run, {}, {}, [Unknown(
            PLAYED, f"has no {run_artifacts.LINEAGE}, so nothing records what played it",
            f"play {name} again")], {}, None)
    package = (held.get("package") or {}).get("path")
    version = Version(name, run, {}, {}, [], {}, str(package) if package else None)
    identity = lineage.played_identity(held, _episode_schema(run))
    if identity is None:
        recorded = ("by a version that didn't record what played its source, so it can't show "
                    "what played it")
        version.unknown.append(Unknown(
            PLAYED, f"was copied forward {recorded}",
            copy_from=str((held.get("carried") or {}).get("from") or "<recorded run>"),
            cli_why=f"was copied forward with `judge --into` {recorded}"))
        return version
    code, why = _code(identity.get("code_revision"), identity.get("evenwhen"))
    version.played[PLAYED_BY] = code
    if why is not None:
        version.unknown.append(Unknown(
            PLAYED, f"was played {why}, {_CANT_TELL}",
            f"commit the changes and play {name} again" if code[0] else f"play {name} again"))
    version.played[EPISODE_SCHEMA] = _part(identity.get("episode_schema"))
    simulated = identity.get("simulated_user") or {}
    version.played[f"{SIMULATED_USER} model"] = _part(simulated.get("model"))
    for key, value in sorted((simulated.get("provider") or {}).items()):
        if key not in _ROUTE:
            version.played[f"{SIMULATED_USER} {key.replace('_', ' ')}"] = _part(value)
    version.played[TRANSCRIBER] = _part((identity.get("transcriber") or {}).get("model"))
    return version


def _named_stage(said: Any) -> tuple[str, str] | None:
    """A model as a report names it, :func:`~evenwhen.evaluation.judge_names.judge_name`, or as the
    label table names an annotator, ``model at effort``, read back as ``(model, effort)``."""
    if not said:
        return None
    for between in (" reasoning at ", " at "):
        model, found, effort = str(said).partition(between)
        if found:
            return model, effort
    return str(said), NO_REASONING


def _stage(model: Any, effort: Any) -> tuple[str, str] | None:
    return (str(model), str(effort or NO_REASONING)) if model else None


def _stage_part(stage: tuple[str, str] | None) -> tuple[Any, str]:
    return (stage, judge_name(*stage)) if stage is not None else (None, NONE)


def _judging(judging: Mapping[str, Any], held: Mapping[str, Any]
             ) -> tuple[dict[str, tuple[Any, str]], str | None]:
    """The parts of one judging a report records, with the commit the run's lineage ``held``
    records of it; and how it was judged where that can't be told apart from another version,
    as a sentence ends ``was judged``, or None."""
    entry = next((one for one in held.get("judgings") or ()
                  if one.get("judged_at") == judging.get("judged_at")), None)
    if entry is None:
        code, why = (None, NOT_RECORDED), f"with no record of it in its {run_artifacts.LINEAGE}"
    else:
        code, why = _code(entry.get("code_revision"), entry.get("evenwhen"))
    sha = judging.get("package_sha256")
    return {JUDGED_BY: code, PROMPT_VERSION: _part(judging.get("prompt_version")),
            PACKAGE: (sha, str(sha)[:12]) if sha else (None, NOT_RECORDED),
            JUDGE: _stage_part(_stage(judging.get("judge_model"),
                                      judging.get("judge_reasoning_effort"))),
            AUDIO_JUDGE: _stage_part(_stage(judging.get("audio_judge_model"),
                                            judging.get("audio_judge_reasoning_effort")))}, why


def _second_pass(run: Path, report: Mapping[str, Any], held: Mapping[str, Any],
                 judged_by: tuple[Any, str]) -> tuple[list[str], list[str]]:
    """Who the run's second passes of ``report``'s judging were asked of, each that has not
    been asked against another judging of the run; and why they make the run's judging more
    than one version: one judged by another commit than ``judged_by``, or one whose commit
    can't be told apart from another version."""
    if report.get("sample"):
        return [], []
    selections = second_pass_selections(run)
    named: list[str] = []
    problems: list[str] = []
    for annotator in sorted({one["chosen"][ANNOTATOR] for one in selections}):
        against, other = second_passes_against(run, report, annotator)
        if all(one["id"] in other for one in selections
               if one["chosen"][ANNOTATOR] == annotator):
            continue
        named.append(annotator)
        for path in run_artifacts.reports(run):
            one = json.loads(path.read_text(encoding="utf-8"))
            if one.get("sample") not in against:
                continue
            for judging in one.get("judgings") or ():
                parts, why = _judging(judging, held)
                if why is not None:
                    problems.append(f"has a second pass by {annotator} judged {why}, {_CANT_TELL}")
                elif parts[JUDGED_BY][0] != judged_by[0]:
                    problems.append(f"has a second pass by {annotator} judged by commit "
                                    f"{parts[JUDGED_BY][1]}, and a report judged by "
                                    f"{judged_by[1]}")
    return named, list(dict.fromkeys(problems))


def judged(run: str | Path, report: Mapping[str, Any], *, name: str | None = None,
           held: Mapping[str, Any] | None = None, second_pass: bool = True) -> Version:
    """The version that played the run at ``run`` and judged ``report`` of it: the parts of the
    judgings its rows stand from, each with the commit the lineage records of it, the brief
    check the report names, and, where ``second_pass``, the second pass the run holds of it
    (:func:`_second_pass`). A report whose judgings differ in any part holds rows of more than
    one version."""
    run = Path(run)
    held = held if held is not None else _lineage(run)
    version = played(run, held, name)
    package = (report.get("package") or {}).get("path")
    if package:
        version = version._replace(package=str(package))
    again = f"judge {version.name} again"
    judgings = [one for one in report.get("judgings") or () if isinstance(one, Mapping)]
    if not judgings or held is None:
        version.unknown.append(Unknown(JUDGED, "has a report that doesn't record how it was "
                                       "judged", again))
        return version
    each = [_judging(one, held) for one in judgings]
    parts = each[-1][0]
    for why in dict.fromkeys(why for _, why in each if why is not None):
        version.unknown.append(Unknown(
            JUDGED, f"was judged {why}, {_CANT_TELL}",
            f"commit the changes and {again}" if "uncommitted" in why else again))
    differ = [label for label in parts if len({one[label][0] for one, _ in each}) > 1]
    if differ:
        version.unknown.append(Unknown(
            JUDGED, "has a report built on rows judged under another version: " + "; ".join(
                f"{label}, {listed(list(dict.fromkeys(one[label][1] for one, _ in each)))}"
                for label in differ), f"{again} in full"))
    brief = _named_stage((report.get("brief_check") or {}).get("model"))
    version.judged.update(parts)
    version.judged[BRIEF_CHECK] = _stage_part(brief)
    version.stages.update({JUDGE: parts[JUDGE][0], BRIEF_CHECK: brief,
                           AUDIO_JUDGE: parts[AUDIO_JUDGE][0], SECOND_PASS: None})
    if second_pass:
        named, problems = _second_pass(run, report, held, parts[JUDGED_BY])
        version.judged[SECOND_PASS] = (
            (tuple(named), listed(named)) if named
            else (ANY, "none, with nothing to re-read")
            if report.get("sample") or not flags_by_a_model(judged_pairs(run, report))
            else (None, NONE))
        version.stages[SECOND_PASS] = _named_stage(named[0]) if len(named) == 1 else None
        version.unknown.extend(Unknown(JUDGED, problem, f"{again} with its second pass")
                               for problem in problems)
    return version


def report_named(run: Path, path: Path | None) -> str:
    """How a message names a report of ``run``: the run, where it is the run's own report, and
    otherwise the report itself."""
    if path is None or Path(path).name == run_artifacts.REPORT:
        return str(run)
    return str(path)


def _this_code() -> tuple[tuple[Any, str], str | None]:
    """The code running now, as a judging's commit is compared and shown, and why a judging by
    it can't be told apart from another version, or None."""
    return _code(code_revision.capture_code_revision(),
                 code_revision.capture_environment()["evenwhen"])


def _judge_command(version: Version, package: str | None,
                   stages: Mapping[str, tuple[str, str] | None]) -> str:
    """The command that judges ``version``'s run again under this version, with the models of
    ``stages``: the judge and the audio judge only where the run was judged with another, since
    a judging takes them from the run, and the audio judge only for a spoken run, since a written
    one has nothing to hear."""
    argv = ["evenwhen", "judge", "--package", package or version.package or "<package>",
            "--run", str(version.run)]
    spoken = version.played.get(TRANSCRIBER, (None, NONE))[0] is not None
    for stage, flag in ((JUDGE, "judge"), (BRIEF_CHECK, "brief-check"),
                        (AUDIO_JUDGE, "audio-judge"), (SECOND_PASS, "second-pass")):
        model = stages.get(stage)
        if stage in (JUDGE, AUDIO_JUDGE) and (model == version.stages.get(stage)
                                              or (stage == AUDIO_JUDGE and not spoken)):
            continue
        if model is not None:
            argv += [f"--{flag}-model", model[0], f"--{flag}-reasoning-effort", model[1]]
        elif stage in (BRIEF_CHECK, SECOND_PASS):
            argv += [f"--{flag}-model", NONE]
    return command(argv)


def _differences(versions: Sequence[Version], side: str,
                 within: Callable[[Version], Any] | None) -> list[str]:
    """Each part of ``side`` the versions differ in, as a line naming each value and the runs
    that hold it; a model of the judging compared only among the versions ``within`` puts
    together, where it is given."""
    lines = []
    for label in dict.fromkeys(label for one in versions for label in getattr(one, side)):
        groups: dict[Any, list[Version]] = {}
        for one in versions:
            if getattr(one, side):
                key = within(one) if within is not None and label in STAGES else None
                groups.setdefault(key, []).append(one)
        for group in groups.values():
            values: dict[Any, tuple[str, list[str]]] = {}
            for one in group:
                compared, shown = getattr(one, side).get(label, (None, NONE))
                if compared != ANY:
                    values.setdefault(compared, (shown, []))[1].append(one.name)
            if len(values) > 1:
                lines.append(f"- {label}: " + "; ".join(
                    f"{shown} for {listed(list(dict.fromkeys(names)))}"
                    for shown, names in values.values()))
    return lines


def _judged_again(versions: Sequence[Version], package: str | None,
                  within: Callable[[Version], Any] | None) -> dict[Path, str]:
    """The command that judges each run again whose judging differs from this version's, by the
    run's directory, with the models of the first of the versions ``within`` puts together, each
    stage it judged with nothing to compare taken from the next that did, and each stage it was
    judged without taken from the first that was judged with it, so judging again never leaves a
    stage out; and the package of the first of all, or that can't be told apart from another
    version: once a run. A second pass
    taken so that would be the judge is none, since the judge can't be its own second pass."""
    code, _ = _this_code()
    groups: dict[Any, list[Version]] = {}
    for one in versions:
        groups.setdefault(within(one) if within is not None else None, []).append(one)
    commands: dict[Path, str] = {}
    for group in groups.values():
        target: dict[str, Any] = {JUDGED_BY: code[0], PROMPT_VERSION: _part(PROTOCOL_VERSION)[0],
                                  PACKAGE: versions[0].judged.get(PACKAGE, (None, ""))[0]}
        stages: dict[str, tuple[str, str] | None] = {}
        for stage in STAGES:
            first = next((one for one in group
                          if one.judged.get(stage, (None, ""))[0] not in (ANY, None)),
                         next((one for one in group
                               if one.judged.get(stage, (None, ""))[0] != ANY), group[0]))
            target[stage], stages[stage] = first.judged.get(stage, (None, ""))[0], \
                first.stages.get(stage)
        if stages[SECOND_PASS] is not None and stages[SECOND_PASS] == stages[JUDGE]:
            target[SECOND_PASS], stages[SECOND_PASS] = None, None
        for one in group:
            if one.judged and (any(one.judged.get(label, (None, ""))[0] not in (value, ANY)
                                   for label, value in target.items() if value != ANY)
                               or any(unknown.side == JUDGED for unknown in one.unknown)):
                commands.setdefault(one.run, f"  {_judge_command(one, package, stages)}")
    return commands


def refuse_mixed(versions: Sequence[Version], *, package: str | None = None,
                 within: Callable[[Version], Any] | None = None) -> None:
    """Refuse ``versions`` unless every one was played, and every one judged, by the same
    version of Evenwhen, naming each part they differ in with each side's value, each that
    can't be told apart from another version, and what to do: for how they were played, play
    them again or copy them forward again; for how they were judged, which runs weren't judged
    under this version with the same models, and, in the command line's advice, the exact command
    that judges each again so, under the package ``package`` names where it is given, or else the
    one each records. Where ``within`` is given, the models of
    the judging are compared only among the versions it puts together, as a calibration
    compares judge configurations. A single version is never refused."""
    if len(versions) < 2:
        return
    played_apart = _differences(versions, PLAYED, within)
    judged_apart = _differences(versions, JUDGED, within)
    unknown = [one for version in versions for one in version.unknown]
    if not (played_apart or judged_apart or unknown):
        return
    models_alone = not unknown and all(_of_a_model(line) for line in played_apart + judged_apart)
    head = ["These runs ran on different models, so they aren't like for like and can't be "
            "combined:" if models_alone else "These runs weren't played and judged by one version "
            "of Evenwhen, so they can't be combined:", *played_apart, *judged_apart]
    whys = [(one.why, one.cli_why or one.why, version.name) for version in versions
            for one in version.unknown]
    lines = [*head, *(f"- {name} {why}" for why, _, name in whys)]
    cli_lines = [*head, *(f"- {name} {why}" for _, why, name in whys)]
    if played_apart:
        lines.append("Judging a run again doesn't change how it was played: play them again "
                     + ("with the same simulated user." if all(map(_of_a_model, played_apart))
                        else "under one version of Evenwhen, with the same simulated user."))
        cli_lines.append(lines[-1])
    for fix, cli_fix in dict.fromkeys(_fixes(versions, package)):
        lines.append(f"{fix[0].upper()}{fix[1:]}.")
        cli_lines.append(f"{cli_fix[0].upper()}{cli_fix[1:]}.")
    commands = _judged_again(versions, package, within)
    advice = ""
    if commands:
        _, dirty = _this_code()
        apart = [str(run) for run in commands]
        weren_t = "wasn't" if len(apart) == 1 else "weren't"
        lines.append(f"{listed(apart)} {weren_t} judged under this version of Evenwhen with the "
                     "same models.")
        if dirty is not None:
            lines.append("This checkout has uncommitted changes, so a judging from it can't be "
                         "combined either.")
        judge = ("This checkout has uncommitted changes, and a judging from it can't be combined "
                 "either: commit them, then judge " if dirty is not None else "Judge ")
        again = "these runs again under this version, with the same models:"
        advice = "\n" + "\n".join([f"{judge}{again}", *commands.values()])
    raise RefusedValue("\n".join(lines), advice, cli_statement="\n".join(cli_lines))


def _of_a_model(line: str) -> bool:
    """Whether a line of :func:`_differences` names a part of a version that is a model or its
    settings, not the code or what it was judged under."""
    return line.startswith(tuple(f"- {part}" for part in (SIMULATED_USER, TRANSCRIBER, *STAGES)))


def _fixes(versions: Sequence[Version], package: str | None) -> list[tuple[str, str]]:
    """What to do about each side of how the runs were played that can't be told apart, each
    said without a command and as the command line says it."""
    fixes = []
    for version in versions:
        for one in version.unknown:
            if one.side != PLAYED:
                continue
            if one.copy_from is None:
                fixes.append((one.fix, one.fix))
                continue
            again = f"copy {version.name} forward again, which records what played it"
            fixes.append((again, f"{again}: `" + command([
                "evenwhen", "judge", "--package", package or version.package or "<package>",
                "--run", one.copy_from, "--into", "<new directory>"]) + "`"))
    return fixes


def why_not_built_on(run: str | Path, report: Mapping[str, Any], *, package_sha256: str,
                     judge: tuple[str, str], brief_check: tuple[str, str] | None,
                     audio_judge: tuple[str, str] | None) -> str | None:
    """Why a judging now, by the code running, under the package ``package_sha256`` names and
    with these models, can't build on the rows of ``report``, a report of the run at ``run``, as
    a sentence ends ``because``; None where it can: it was judged under this same version."""
    code, dirty = _this_code()
    if dirty is not None:
        return ("this checkout has uncommitted changes, so a judging from it can't be told apart "
                "from another version")
    version = judged(run, report, second_pass=False)
    for one in version.unknown:
        if one.side == JUDGED:
            return f"it {one.why}"
    now = {JUDGED_BY: code, PROMPT_VERSION: _part(PROTOCOL_VERSION),
           PACKAGE: (package_sha256, package_sha256[:12]), JUDGE: _stage_part(judge),
           BRIEF_CHECK: _stage_part(brief_check), AUDIO_JUDGE: _stage_part(audio_judge)}
    differ = [f"{label}, {version.judged.get(label, (None, NONE))[1]} against {value[1]} now"
              for label, value in now.items()
              if version.judged.get(label, (None, NONE))[0] != value[0]]
    if differ:
        return "it was judged under another version of Evenwhen: " + "; ".join(differ)
    return None
