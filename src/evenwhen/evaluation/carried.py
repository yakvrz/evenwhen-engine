"""A recorded conversation carried into a run of its own, to be judged under
the engine and the package as they stand, playing nothing.

A conversation's turns and its snapshots are facts: what the two sides said,
what the agent called, and what the records held. They do not go stale when a
report's schema moves, and judging asks nothing more of them. So a recorded run,
whatever schema its lineage and reports are written in, is carried by reading
those facts and writing them, in today's shape, to a directory of its own, where
the run is judged like any other. A turn that wrote its tools into its
instructions has them parted (:func:`told_apart`). The source is only read: it
takes no lock and no file. No report, answer or call log comes across, since a
carried run's results are this engine's, and it holds no spend.

The carried run has an identity of its own and its lineage says where it came
from, ``carried``: the source's directory, run id and episode schema, the
fingerprint of each file the facts were read from, how many episodes were
taken, and what played them, ``played``: the commit and Evenwhen version that
played the source, the schema its episodes were recorded under, and the
simulated user's and transcriber's models and settings. A carried run is
played by what played its source, whatever commit carried it. Its run summary
says what this run holds, whatever the source's says of the run it was
recorded from (:func:`_receipt`). Carrying again into the same
directory finds it done, so a pass stopped part way resumes and pays only for
the pages not answered yet. A recording that
holds a planted fault and does not say so is declared a mutant as it is carried,
in the carried run's own lineage.

A spoken conversation recorded under an earlier episode schema has its
timing read again from its recording, as the player reads it when a call
ends (:func:`~evenwhen.evaluation.read_again.read_again`): its utterances, with the voice endpoint's
``turn_silence``; the words its turns read, from the words the transcriber
gave when it was played, what the simulated user's session said and its
recording; and its turns, with the calls and instructions the agent reported
and its spans as they were recorded. Nothing is sent to the transcriber, so
speech none of the recorded words cover is marked as speech no word was heard
for. One recorded under today's schema is carried as it stands. One recorded
before its speech kept the pauses put into the simulated user's speech had
none put in, and is carried with none (:func:`_with_pauses`). The ``line`` a spoken
conversation's speech or the run's configuration may keep is not carried,
since neither the episode schema nor a run's configuration holds one.

What a page needs and a recording does not hold is refused by name
(:func:`missing`), and so is what reading a spoken conversation's timing
again needs and its recording does not hold (:func:`unreadable`).
"""
from __future__ import annotations

import re
import shutil
from collections.abc import Collection, Mapping, Sequence
from pathlib import Path
from typing import Any

from evenwhen.authoring.reply import AGENT_SENDER, COUNTERPART_SENDER
from evenwhen.core.contracts import (
    EPISODE_SCHEMA,
    EPISODE_SCHEMAS_READ,
    FAILED_TO_RUN_SCHEMA,
    PLANNED_EPISODE_SCHEMA,
    SNAPSHOT_ROW_SCHEMA,
    tool_written,
)
from evenwhen.core.data import read_jsonl, sha256_file, write_jsonl
from evenwhen.core.json_contracts import load_json_object
from evenwhen.core.observer import Message
from evenwhen.core.refusal import RefusedValue
from evenwhen.core.report_format import counted
from evenwhen.package.call_record import call_record
from evenwhen.runs import artifacts as run_artifacts
from evenwhen.runs import lineage, lineage_schema
from evenwhen.runs.evidence import read_snapshots

#: What a turn of the agent's records for a page given the operator's
#: instructions: what it was told, and the tools it was given.
TOLD = ("instructions", "tools")
#: Whose failure an attempt was, of a recording that did not keep it.
NOT_RECORDED = "not recorded"

_TOOL = re.compile(r"Tool (?P<name>[^\s:]+)(?:: (?P<description>[^\n]*))?"
                   r"(?P<parameters>(?:\n- [^\s:]+(?:: [^\n]*)?)*)")
_PARAMETER = re.compile(r"- (?P<name>[^\s:]+)(?:: (?P<description>[^\n]*))?")


def _tool(written: str) -> dict[str, Any] | None:
    """A tool as ``tool_written`` writes it, read back; None where the text
    is not one."""
    found = _TOOL.fullmatch(written)
    if found is None:
        return None
    parameters = [_PARAMETER.fullmatch(line) for line in found["parameters"].split("\n")[1:]]
    return {"name": found["name"], "description": found["description"] or "",
            "parameters": [{"name": one["name"], "description": one["description"] or ""}
                           for one in parameters]}


def told_apart(instructions: str, where: str) -> tuple[str, list[dict[str, Any]]]:
    """A span's instructions written whole, its texts then each tool as
    ``tool_written`` writes it, all joined by a blank line, parted into the
    operator's words and the tools. The tools are the longest run of paragraphs
    at the end that each read as a tool. Refused, naming ``where``, unless the
    engine's own composition of the two is the text it was given byte for byte
    and no tool is left among the words."""
    if not instructions:
        return "", []
    tools: list[dict[str, Any]] = []
    told = instructions
    for found in re.finditer(r"(?:\A|\n\n)Tool ", instructions):
        read = [_tool(part) for part in instructions[found.end() - 5:].split("\n\n")]
        if all(read):
            told, tools = instructions[:found.start()], read
            break
    if re.search(r"(?:\A|\n)Tool [^\s:]+: ", told):
        raise RefusedValue(f"{where}: a tool appears inside the instructions' text")
    composed = "\n\n".join(part for part in (told, *map(tool_written, tools)) if part.strip())
    if composed != instructions:
        raise RefusedValue(f"{where}: the instructions can't be split into text and tools")
    return told, tools


def _parted(row: Mapping[str, Any], source: Path) -> dict[str, Any]:
    """An episode's row with each turn of the agent's that keeps its
    instructions and no tools given them apart."""
    turns = []
    for number, turn in enumerate(row.get("turns") or (), 1):
        if turn.get("sender") == "agent" and "instructions" in turn and "tools" not in turn:
            told, tools = told_apart(turn["instructions"],
                                     f"{source}: conversation {row['episode']} turn {number}")
            turn = {**turn, "instructions": told, "tools": tools}
        turns.append(turn)
    return {**row, "turns": turns}


def _with_pauses(row: Mapping[str, Any]) -> dict[str, Any]:
    """A spoken episode's row with the pauses put into the simulated user's
    speech, ``[]`` where it keeps none: it was played before any was put in."""
    speech = row.get("speech")
    if not speech or "pauses" in speech:
        return dict(row)
    return {**row, "speech": {**speech, "pauses": []}}


def unreadable(rows: Sequence[Mapping[str, Any]], turn_silence: float | None) -> str | None:
    """What reading the timing of these recorded episodes again lacks, in words; None where it
    lacks nothing, or none is read again. Each spoken one recorded under an earlier schema is read
    again (:func:`~evenwhen.evaluation.read_again.read_again`): from its two tracks, which
    :func:`carry` refuses where either is gone, with the voice endpoint's ``turn_silence``, and
    from the words the transcriber gave and what the simulated user's session said."""
    stale = [row for row in rows if row.get("speech")
             and row.get("schema") not in EPISODE_SCHEMAS_READ]
    if stale and turn_silence is None:
        return (f"conversation {stale[0]['episode']} was recorded as {stale[0].get('schema')}, so "
                "its timing is read again from its recording, and the package declares no voice "
                "endpoint to read it with")
    for row in stale:
        speech = row["speech"]
        lacking = [name for name, held in (
            ("transcriber's words", "words" in (speech.get("transcript") or {})),
            ("simulated user's own transcript", "said" in speech),
            ("recording of each side", set(speech.get("recordings") or ()) >= {
                AGENT_SENDER, COUNTERPART_SENDER})) if not held]
        if lacking:
            return (f"conversation {row['episode']} was recorded as {row.get('schema')}, so its "
                    "timing is read again from its recording, and its speech record has no "
                    f"{' and no '.join(lacking)}")
    return None


def _current(row: Mapping[str, Any], source: Path, turn_silence: float | None
             ) -> dict[str, Any]:
    """An episode's row, a spoken one recorded under an earlier schema with its timing read
    again (:func:`~evenwhen.evaluation.read_again.read_again`)."""
    if not row.get("speech") or row.get("schema") in EPISODE_SCHEMAS_READ:
        return dict(row)
    record, run_id = call_record(source)
    return record.read_again(run_id, row, turn_silence)


def _without_line(row: Mapping[str, Any]) -> dict[str, Any]:
    """An episode's row without the ``line`` a spoken one's speech may keep,
    which :data:`~evenwhen.core.contracts.EPISODE_SCHEMA` does not hold."""
    speech = row.get("speech")
    if not speech or "line" not in speech:
        return dict(row)
    return {**row, "speech": {key: value for key, value in speech.items() if key != "line"}}


def carried_from(run: str | Path) -> Path | None:
    """The recorded run ``run`` was carried from, where it was carried and
    the source is still there."""
    held = lineage_schema.load_lineage(run)
    source = Path(((held or {}).get("carried") or {}).get("from") or "")
    return source if held and held.get("carried") and source.is_dir() else None


def recorded_rows(source: Path, episodes: int | None = None) -> list[dict[str, Any]]:
    """The episodes the run at ``source`` recorded, in the order it played
    them, each turn's tools apart from its instructions (:func:`told_apart`),
    the first ``episodes`` of them where that is given."""
    path = source / run_artifacts.EPISODES
    if not path.is_file():
        raise RefusedValue(f"{source} has no {run_artifacts.EPISODES}, so there's no recorded "
                           "conversation to copy")
    rows = list(read_jsonl(path))
    return [_parted(row, source) for row in (rows if episodes is None else rows[:episodes])]


def missing(rows: Sequence[Mapping[str, Any]], told_to: Collection[str]) -> Message | None:
    """What these recorded episodes lack for the requirements ``told_to``,
    those given the operator's instructions, in words; None where they lack
    nothing. A page given them shows what the agent was told and the tools it
    was given, and a recording that kept neither would have the page say the
    operator told it nothing. A turn of the agent's that failed may hold none,
    and a page reads only those accepted, so what counts is that those hold
    them at all."""
    if not told_to:
        return None
    lacking: dict[str, int] = {}
    for row in rows:
        turns = [turn for turn in row.get("turns") or ()
                 if turn.get("sender") == "agent" and turn.get("status") == "accepted"]
        for field in TOLD if turns else ():
            if not any(field in turn for turn in turns):
                lacking[field] = lacking.get(field, 0) + 1
    if not lacking:
        return None
    said = " and ".join(f"{field} on {count} of its {counted(len(rows), 'conversation')}"
                        for field, count in lacking.items())
    lacks = (f"the recording doesn't have {said}, and the prompt for "
             f"{', '.join(sorted(told_to))} needs them")
    return Message(f"{lacks}, so only the other rules can be judged",
                   ": list the other rules with --requirements", cli_statement=lacks)


def _source_lineage(source: Path) -> Mapping[str, Any]:
    """The source's lineage as it stands, of whatever schema; a run with none
    has no package or agent to name, and is refused."""
    path = source / run_artifacts.LINEAGE
    if not path.is_file():
        raise RefusedValue(f"{source} has no {run_artifacts.LINEAGE}, so nothing records what "
                           "played its conversations")
    return lineage_schema.lineage_as_current(load_json_object(path, str(path)))


def recorded_agent(source: str | Path) -> Mapping[str, Any]:
    """The agent the recording at ``source`` says it played: its version, and
    the mutant it declares, where it does."""
    return (_source_lineage(Path(source)).get("config") or {}).get("agent") or {}


def _held(run: Path, source: Path, episodes: int | None,
          mutant: Mapping[str, Any] | None) -> bool:
    """Whether ``run`` is this source already carried, declaring ``mutant``;
    refused where it holds anything else."""
    if not any(one.name != run_artifacts.RUN_LOCK for one in run.iterdir()):
        return False
    held = lineage_schema.load_lineage(run) or {}
    carried = held.get("carried") or {}
    if (carried.get("from") != str(source) or carried.get("episodes") != episodes
            or ((held.get("config") or {}).get("agent") or {}).get("mutant") != mutant):
        raise RefusedValue(f"{run} already has something other than a copy of {source} with these "
                           "conversations and this mutant: name a new directory")
    return True


#: What the command line says of a copy named into the recorded run itself.
_NEW_DIRECTORY = "needs a new directory, and this is the recorded run itself"


def carry(source: str | Path, run: str | Path, *, episodes: int | None = None,
          mutant: Mapping[str, Any] | None = None, turn_silence: float | None = None) -> bool:
    """Write the recorded run at ``source`` into the empty directory ``run``,
    its first ``episodes`` episodes where that is given, its agent declared the
    mutant ``mutant``, ``{"of", "breaks"}``, where that is given; whether it wrote
    anything, since a directory holding this carry already is left as it
    stands. A spoken episode recorded under an earlier schema has its timing
    read again with ``turn_silence``, the voice endpoint's. A mutant other than
    one the recording declares is refused. An episode
    whose snapshots are short of the count its row closed
    with is refused, since a missing state is not an unchanged one, and so is
    what reading a spoken episode's timing again lacks (:func:`unreadable`).
    A spoken episode's recording isn't copied: it stays in the record of the
    source's calls, read through it under the source's identifier
    (:func:`~evenwhen.package.call_record.calls_run`)."""
    source, run = Path(source).resolve(), Path(run).resolve()
    if run == source:
        raise RefusedValue("the copy goes in a new directory, not the recorded run itself",
                           cli_statement=f"--into {_NEW_DIRECTORY}")
    declared = recorded_agent(source).get("mutant")
    if mutant is not None and declared not in (None, mutant):
        raise RefusedValue(f"{source} declares its agent a mutant of {declared['of']} that breaks "
                           f"{', '.join(declared['breaks'])}: copy it as declared")
    mutant = mutant or declared
    run.mkdir(parents=True, exist_ok=True)
    if _held(run, source, episodes, mutant):
        return False
    recorded = _source_lineage(source)
    rows = recorded_rows(source, episodes)
    taken: dict[str, list[dict[str, Any]]] = {}
    for one in read_snapshots(source / run_artifacts.SNAPSHOTS):
        taken.setdefault(str(one["episode_id"]), []).append(one)
    for row in rows:
        name = str(row["episode"])
        if len(taken.get(name, ())) != int(row.get("snapshots") or 0):
            raise RefusedValue(f"{source}: conversation {name} ended with "
                               f"{counted(int(row.get('snapshots') or 0), 'snapshot')}, but "
                               f"{run_artifacts.SNAPSHOTS} has {len(taken.get(name, ()))}")
    lacking = unreadable(rows, turn_silence)
    if lacking:
        raise RefusedValue(f"{source}: {lacking}")
    write_jsonl(run / run_artifacts.EPISODES,
                [{"manner": None, **_with_pauses(_current(_without_line(row), source,
                                                          turn_silence)),
                  "schema": EPISODE_SCHEMA} for row in rows])
    write_jsonl(run / run_artifacts.SNAPSHOTS,
                [{**one, "schema": SNAPSHOT_ROW_SCHEMA} for row in rows
                 for one in taken[str(row["episode"])]])
    planned = _planned(source, rows, episodes)
    write_jsonl(run / run_artifacts.PLANNED_EPISODES, planned)
    write_jsonl(run / run_artifacts.FAILED_TO_RUN, _failed(source, episodes))
    if (source / run_artifacts.PACKAGE_SNAPSHOT).is_file():
        shutil.copyfile(source / run_artifacts.PACKAGE_SNAPSHOT,
                        run / run_artifacts.PACKAGE_SNAPSHOT)
    config = {key: value for key, value in (recorded.get("config") or {}).items()
              if key != "line"}
    if mutant is not None:
        config = {**config, "agent": {**(config.get("agent") or {}), "mutant": dict(mutant)}}
    read_from = (run_artifacts.EPISODES, run_artifacts.SNAPSHOTS)
    lineage.record_run(
        out_dir=run, config=config, receipt=_receipt(recorded.get("receipt") or {}, rows, planned),
        package=recorded.get("package") or {},
        episodes=[str(row["episode"]) for row in rows],
        scenarios=sorted({str(row["scenario"]) for row in rows}),
        played=recorded.get("played") or {},
        carried={"from": str(source), "run_id": recorded.get("run_id"),
                 "episode_schema": rows[0].get("schema") if rows else None,
                 "episodes": episodes,
                 "files": {name: sha256_file(source / name) for name in read_from},
                 **_played(recorded, rows)})
    lineage.record_artifacts(run, run_artifacts.run_files(run))
    return True


def _played(recorded: Mapping[str, Any], rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """What played the source's conversations, as the carried run's lineage records it under
    ``played`` (:func:`~evenwhen.runs.lineage.played_identity`): nothing where the source is
    itself a copy that records none."""
    played = lineage.played_identity(recorded, rows[0].get("schema") if rows else None)
    return {"played": played} if played is not None else {}


def _planned(source: Path, rows: Sequence[Mapping[str, Any]],
             episodes: int | None) -> list[dict[str, Any]]:
    """The run's planned episodes in today's shape: those the recording
    planned, or, of part of a run, those taken."""
    path = source / run_artifacts.PLANNED_EPISODES
    planned = list(read_jsonl(path)) if path.is_file() else []
    numbers = {str(one.get("episode")): one.get("number") for one in planned}
    kept = (planned if episodes is None and planned else
            [{"episode": row["episode"], "scenario": row["scenario"]} for row in rows])
    return [{"schema": PLANNED_EPISODE_SCHEMA, "episode": one["episode"],
             "scenario": one["scenario"],
             "number": numbers.get(str(one["episode"])) or at + 1}
            for at, one in enumerate(kept)]


def _receipt(recorded: Mapping[str, Any], rows: Sequence[Mapping[str, Any]],
             planned: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """The carried run's receipt: what this run plans and plays, ``planned`` and ``rows``.
    A source's run summary may speak of more than its files hold, as a part of a run split off
    with its lineage does, so its counts stand only where it planned what this run plans,
    and a fault it names only of an episode this run plans. Where every episode this run
    plans is played, no deadline or unreachable agent left any unplayed."""
    plans = {str(one["episode"]) for one in planned}
    whole = recorded.get("planned") == len(planned)
    unfinished = plans - {str(row["episode"]) for row in rows}
    return {**{key: value for key, value in recorded.items()
               if unfinished or key not in ("deadline", "unreachable", "no_spans")},
            "requested": recorded.get("requested", len(planned)) if whole else len(planned),
            "planned": len(planned), "played": len(rows),
            "faults": [one for one in recorded.get("faults") or ()
                       if str(one["episode"]) in plans]}


def _failed(source: Path, episodes: int | None) -> list[dict[str, Any]]:
    """The episodes the recording says failed to run, in today's shape, each
    attempt saying whose failure it was only where the recording does; of part
    of a run, none, since only what was taken is planned."""
    path = source / run_artifacts.FAILED_TO_RUN
    if episodes is not None or not path.is_file():
        return []
    return [{**row, "schema": FAILED_TO_RUN_SCHEMA,
             "attempts": [{"charged_to": NOT_RECORDED, **attempt}
                          for attempt in row.get("attempts") or ()]}
            for row in read_jsonl(path)]
