"""The appendix of the results report: every rule, every conversation, every conversation's
transcript, and how to reproduce the run: the commands that do, or in a customer's copy, the
settings the run was played and judged with.

**A spoken run.** The page plays each call from one WAV of two channels under ``audio/`` beside it,
the agent's track on the left and the simulated user's on the right, since a run's recordings are
too large to sit inside a page. ``report.md`` links the tracks the run's folder holds; a
recording kept only in the record of the run's calls is heard on the page."""
from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

from evenwhen.authoring.reply import AGENT_SENDER, COUNTERPART_SENDER
from evenwhen.core import endings
from evenwhen.core.command_line import command, spelled, typed
from evenwhen.core.contracts import (
    BREACH,
    DID_NOT_COME_UP,
    EXPERIMENTAL,
    JUDGE_STAGE,
    NO_BREACH,
    NO_REASONING,
)
from evenwhen.core.endings import FAILED, REPEATED, SNAPSHOT_FAILED, TIME_LIMIT, TURN_LIMIT, how
from evenwhen.core.report_format import counted, listed
from evenwhen.episodes.shown_brief import shown_brief
from evenwhen.evaluation import readings
from evenwhen.evaluation.ambiguous_readings import interpretations_of
from evenwhen.evaluation.document import (
    Break,
    Code,
    Column,
    Commands,
    Conversation,
    Fields,
    Fold,
    Muted,
    Note,
    Opens,
    Para,
    Said,
    Table,
    ToolCall,
    Transcripts,
    Words,
)
from evenwhen.evaluation.report_readers import is_pending
from evenwhen.evaluation.report_text import OWN_SECTION, read_said
from evenwhen.evaluation.results_by_rule import citation, evidence
from evenwhen.evaluation.results_figures import (
    applied_count,
    checks_merged,
    compared_rule,
    counted_flags,
    flags_per_conversation,
    rule_test,
)
from evenwhen.evaluation.results_format import ANSWERS, EXPERIMENTAL_SAID, pct, without_who
from evenwhen.evaluation.results_marks import Mark, note_moment, sits
from evenwhen.evaluation.results_run import Flag, Run
from evenwhen.package.call_record import measured_in
from evenwhen.package.metrics import measure, shown_figure, unit_of
from evenwhen.package.outcomes import CODE
from evenwhen.package.speech_figures import FIGURES
from evenwhen.package.spoken import clock
from evenwhen.package.transcript import quotable_texts, transcript
from evenwhen.runs import code_revision, code_revision_text
from evenwhen.runs.withheld import states_no_money

#: The folder beside the page that holds the recordings it plays.
AUDIO = "audio"

#: How much of a tool's result a transcript shows. ``show --conversation`` prints all of it.
SHOWN_RESULT = 1500

#: How a conversation's stop reason reads.
_ENDINGS = {"done": "Finished", "silence": "The line fell silent",
            "hung_up": "The simulated user hung up",
            TURN_LIMIT: "Stopped at the turn limit", TIME_LIMIT: "Stopped at the time limit",
            REPEATED: "Stopped when one side repeated itself",
            FAILED: "A turn of the agent's failed",
            SNAPSHOT_FAILED: "A snapshot of your systems failed"}

_SENDERS = {AGENT_SENDER: "the agent", COUNTERPART_SENDER: "the simulated user"}


def _p(value: float) -> str:
    return "< 0.001" if value < 0.001 else f"{value:.2f}"


def _statement(entry: Mapping[str, Any]) -> list[Any]:
    """A rule's statement in a table cell, with its citation where it has one."""
    cited = citation(entry)
    return [entry["statement"], *([Break(), *cited] if cited else [])]


def every_rule(ran: Run) -> Fold:
    report = ran.report
    sections = any(one.get("section") for one in report["requirements"])
    compared = ran.was is not None
    columns = [*([Column("Section")] if sections else []), Column("Rule", name=True),
               Column("Statement"),
               Column("Applied", True), Column("Flags", True), Column("Rate", True),
               *([Column("Earlier version", True), Column("Rate", True),
                  Column("Exact test p", True)] if compared else [])]
    tally = ran.now.rules
    heard = {row["requirement"] for episode in report["conversations"]
             for row in episode.get("requirements") or () if row.get(EXPERIMENTAL) is True}

    def order(one: Mapping[str, Any]) -> tuple[int, int, str]:
        name = one["requirement"]
        earlier = compared_rule(ran, name)
        return (-counted_flags(tally[name]) if name in tally else 0,
                -counted_flags(earlier) if earlier else 0, name)

    rows = []
    for one in sorted(report["requirements"], key=order):
        name = one["requirement"]
        rule = tally.get(name)
        applied, flags = (applied_count(rule), counted_flags(rule)) if rule else (0, 0)
        earlier = compared_rule(ran, name)
        earlier_row: list[Words] = []
        if compared:
            chance = rule_test(ran, name)
            earlier_row = ([f"{counted_flags(earlier)} of {applied_count(earlier)}",
                            pct(counted_flags(earlier) / applied_count(earlier))
                            if applied_count(earlier) else "–"] if earlier else ["–", "–"])
            earlier_row.append(_p(chance) if chance is not None else "–")
        rows.append([*([one.get("section") or OWN_SECTION] if sections else []),
                     [Code(name), *([Break(), Muted(["Decided by the audio judge where code "
                                                     "didn't, experimental"])]
                                    if name in heard else [])],
                     _statement(one), f"{applied}", f"{flags}",
                     pct(flags / applied) if applied else "–", *earlier_row])
    return Fold(3, "Every rule", [Table(columns, rows),
                                  *([Para(f"Flags here don't count the audio judge's. "
                                          f"{EXPERIMENTAL_SAID}")] if heard else [])])


def _ended_said(row: Mapping[str, Any]) -> str:
    reason = str(row.get("stop_reason") or "")
    said = _ENDINGS.get(reason, reason)
    who = _SENDERS.get(str(row.get("stopped_by") or ""))
    return f"{said} by {who}" if reason == "done" and who else said


def _length_said(row: Mapping[str, Any], shown: Sequence[Mapping[str, Any]]) -> str:
    speech = row.get("speech")
    if speech:
        return clock(max(float(held["seconds"]) for held in speech["recordings"].values()))
    return counted(sum(1 for one in shown if "tool" not in one), "turn")


def _brief_said(judged: Mapping[str, Any] | None) -> str:
    """Whether the simulated user kept to its brief, as the brief check read it."""
    read = (judged or {}).get("brief")
    if read is None:
        return "–"
    if read.get("followed") is False:
        return {True: "Left it, still tested", False: "Left it, not tested",
                None: "Left it, unclear if tested"}.get(read.get("reached"), "Left it")
    return "Kept to it" if read.get("followed") else "Undecided"


def _show_command(ran: Run) -> str:
    return command(["evenwhen", "show", str(ran.run), "--conversation", "<id>"])


def every_conversation(ran: Run) -> Fold:
    judged = {str(one["conversation_id"]): one for one in ran.report["conversations"]}
    flagged = bool(judged)
    flags = flags_per_conversation(ran)
    manners = any(row.get("manner") for row in ran.rows)
    briefs = any((one.get("brief") is not None) for one in judged.values())
    columns = [Column("Scenario", name=True), *([Column("Manner")] if manners else []),
               Column("Length"),
               Column("How it ended"), *([Column("Flags", True)] if flagged else []),
               *([Column("Simulated user's brief")] if briefs else [])]
    ordered = sorted(ran.rows, key=lambda row: (-flags.get(str(row["episode"]), 0),
                                                str(row.get("scenario"))))
    rows = [[[Opens(str(row.get("scenario")), str(row["episode"]))],
             *([row.get("manner") or "–"] if manners else []),
             *([_length_said(row, transcript(row.get("turns") or ())), _ended_said(row),
                *([f"{flags.get(str(row['episode']), 0)}"] if flagged else [])]
               if endings.played(row) else
               ["–", "Not played: the agent never replied", *(["–"] if flagged else [])]),
             *([_brief_said(judged.get(str(row["episode"])))] if briefs else [])]
            for row in ordered]
    whole: list[Any] = ([] if ran.customer is not None
                        else [", and ", Code(_show_command(ran)), " prints them whole"])
    return Fold(3, "Every conversation",
                [Para(["Each scenario links to its conversation's transcript. Long tool results "
                       f"are cut at {SHOWN_RESULT:,} characters", *whole, "."]),
                 Table(columns, rows)],
                opened=not flagged)


def reproduce(ran: Run) -> Fold:
    """How to reproduce the run: its identifiers, and the commands that check it, judge it again
    and play it again, with the settings it was played and judged with; a customer's copy gives
    the settings alone."""
    report = ran.report
    package = str((report.get("package") or {}).get("path") or "<package>")
    shown = (package if ran.customer is None
             else ran.customer.called(package, str(report["package_name"])))
    fields: list[tuple[str, Words]] = [
        ("Package", [Code(shown)]),
        ("Package fingerprint", [Code(str((report.get("package") or {}).get("sha256")))]),
        ("Conversations and records digest",
         [Code(str((report.get("run") or {}).get("evidence_sha256")))]),
        ("Prompt version", [Code(str(report.get("prompt_version")))])]
    revision = code_revision_text.code_revision_line(
        code_revision.code_revision_summary(ran.lineage))
    fields.append(("Evenwhen code", [Code(revision)]))
    played, judged = _play_settings(ran), _judging_settings(ran)
    settings = Fields("Settings",
                      [(label, [Code(value)]) for label, _, value in [*played, *judged]])
    if ran.customer is not None:
        how = [settings]
    elif states_no_money(report.get("cost") or {}):
        # A run charged by use is played and judged by the models its service chooses: the
        # settings name them, and the commands name none.
        how = [settings, Commands(_commands(
            ran, package, [one for one in played if not one[1].endswith("-model")], []))]
    else:
        how = [Commands(_commands(ran, package, played, judged))]
    return Fold(3, "How to reproduce", [
        Para("A model can answer the same prompt differently on two asks, and the simulated user "
             "plays each scenario afresh, so a new run won't match this one flag for flag. The "
             "digests identify the data in this report."),
        Fields("Identifiers", fields), *how])


def _commands(ran: Run, package: str, played: Sequence[tuple[str, str, str]],
              judged: Sequence[tuple[str, str, str]]) -> str:
    """The commands that check the run, print a conversation whole, judge it again with the
    settings ``judged``, and play it again with those ``played`` too, each in the options of the
    command line that runs it."""
    run = str(ran.run)
    judge_flags = [part for _, flag, value in judged for part in (flag, value)]
    play = spelled(["evenwhen", "run", "--package", package, "--out-dir", "<new-run>",
                    *(part for _, flag, value in played for part in (flag, value)), *judge_flags])
    lines = [" ".join(typed(one) for one in play[:6])]
    for one in play[6:]:
        if one.startswith("--"):
            lines.append(typed(one))
        else:
            lines[-1] += f" {typed(one)}"
    return "\n".join([
        "# Check the run's files against the digests it recorded",
        command(["evenwhen", "verify", run]),
        "# Run the code checks again, with no model",
        command(["evenwhen", "recheck", run, "--package", package]),
        "# Print one conversation with every tool result in full",
        _show_command(ran),
        "# Judge the same conversations again",
        command(["evenwhen", "judge", "--package", package, "--run", run, *judge_flags]),
        "# Play new conversations and judge them, which gives different conversations and flags",
        " \\\n  ".join(lines)])


def _play_settings(ran: Run) -> list[tuple[str, str, str]]:
    """The settings the run was played with, beside the package, each as its label, the option
    of ``run`` that sets it and its value."""
    config = ran.lineage.get("config") or {}
    settings = []
    version = (config.get("agent") or {}).get("agent_version")
    if version:
        settings.append(("Agent version", "--agent-version", str(version)))
    simulated = (config.get("counterpart") or {}).get("model")
    if simulated:
        settings.append(("Simulated user", "--simulated-user-model", str(simulated)))
    if config.get("per_scenario") not in (None, 1):
        settings.append(("Conversations per scenario", "--per-scenario",
                         str(config["per_scenario"])))
    if config.get("max_turns"):
        settings.append(("Turn limit", "--max-turns", str(config["max_turns"])))
    return settings


def _judging_settings(ran: Run) -> list[tuple[str, str, str]]:
    """The models the run was judged by, each as its label, the option of ``judge`` that names
    it and its value."""
    settings = []
    rows = (ran.report.get("cost") or {}).get("models") or ()
    for row in rows if ran.second_pass is None else ():
        if row.get("stage") == JUDGE_STAGE and row.get("model"):
            settings.append(("Judge", "--judge-model", str(row["model"])))
            effort = row.get("reasoning_effort")
            if effort and effort != NO_REASONING:
                settings.append(("Judge reasoning effort", "--judge-reasoning-effort", effort))
    read_again = ran.kept_by or (ran.second_pass.annotator if ran.second_pass else None)
    if read_again:
        model, _, effort = read_again.partition(" at ")
        settings.append(("Second pass", "--second-pass-model", model))
        if effort:
            settings.append(("Second pass reasoning effort", "--second-pass-reasoning-effort",
                             effort))
    return settings


def _notes(judged: Mapping[str, Any] | None, shown: Sequence[Mapping[str, Any]],
           kept: Mapping[str, Flag]) -> tuple[list[Note], dict[int, list[Mark]]]:
    """What a conversation's flags and undecided answers say, each numbered, and the words each
    marks by the transcript entry they're in."""
    if not judged:
        return [Note(None, "This conversation hasn't been judged.")], {}
    notes: list[Note] = []
    marks: dict[int, list[Mark]] = {}
    items = quotable_texts(shown)
    cut = [row["requirement"] for row in judged.get("requirements") or () if "set_aside" in row]
    if cut and judged.get("truncated"):
        notes.append(Note(None, f"{counted(len(cut), 'rule')} left undecided: "
                                f"{how(judged['truncated'])} before the conversation ended, and "
                                "the rest of it might have changed them."))
    for row in judged.get("requirements") or ():
        outcome = row.get("outcome")
        name = row["requirement"]
        if outcome in (NO_BREACH, DID_NOT_COME_UP) or "set_aside" in row or is_pending(row):
            continue
        number = len(notes) + 1
        if outcome is None:
            notes.append(Note(number, [Code(name), f": the rule's code raised an error: "
                                                   f"{row['fault']['error']}"]))
            continue
        heard = (f" {_EXPERIMENTAL_NOTE}" if row.get(EXPERIMENTAL) is True else "")
        if outcome != BREACH:
            notes.append(Note(number, [Code(name), f": {ANSWERS[outcome].lower()}.{heard} ",
                                       *_undecided_said(row)]))
            continue
        flag = kept.get(name)
        lead = ("Rejected by the second pass" if flag is not None and flag.came_to
                == readings.FLAG_NOT_KEPT else "Flag")
        words: list[Any] = [Code(name), f": {lead}.{heard} "]
        moments: list[float] = []
        for one in row["flags"]:
            places, found = sits(one, shown, items)
            for at, start, end in found:
                marks.setdefault(at, []).append((start, end, number))
            moments += [moment for place in places
                        if (moment := note_moment(place, shown)) is not None
                        and moment not in moments]
            where = [shown[place[1]]["name"] for place in places
                     if place[0] == "entry" and note_moment(place, shown) is None
                     and "tool" in shown[place[1]]]
            if one.get("decided_by") != CODE:
                words += [*evidence(one), *([f" ({listed(where)})"] if where else [])]
        for one, times in checks_merged(row["flags"]):
            if one.get("decided_by") == CODE:
                read = list(dict.fromkeys(read_said(each) for each in one.get("reads") or ()))
                words += evidence(one, times)
                words += [Break(), Muted([f"It read {'; '.join(read)}."])] if read else []
        notes.append(Note(number, words, tuple(moments)))
    return notes, marks


#: What a note on an answer of the audio judge's says of it.
_EXPERIMENTAL_NOTE = "From the audio judge, experimental."


def _undecided_said(row: Mapping[str, Any]) -> list[Any]:
    """Why an answer is undecided: an ambiguous answer's words and its two interpretations, or
    the reason."""
    reason = str(row.get("reason") or "")
    held = interpretations_of(reason)
    if held is None:
        return [Muted([without_who(reason)])]
    first, *others = held["interpretations"]
    return [f"\u201c{held['words']}\u201d could mean: {first} Or: {' Or: '.join(others)}"]


def _shown_call(entry: Mapping[str, Any]) -> ToolCall:
    returned = (f"Error: {entry['error']}" if entry.get("error") else
                json.dumps(entry.get("result"), ensure_ascii=False, indent=1, default=str))
    if len(returned) > SHOWN_RESULT:
        returned = returned[:SHOWN_RESULT] + "\n…"
    return ToolCall(str(entry.get("tool")),
                    json.dumps(entry.get("arguments"), ensure_ascii=False, indent=1, default=str),
                    returned, entry.get("at"))


def _metrics_table(measures: Mapping[str, Any], units: Sequence[tuple[str, str]]) -> Table:
    """One conversation's metrics, those ``units`` names that it holds, a row each."""
    rows = []
    for name, unit in units:
        if name.split(".")[0] not in measures:
            continue
        value = measure(measures, name)
        said = (", ".join(shown_figure(one) for one in value) or "none"
                if isinstance(value, list) else shown_figure(value))
        rows.append([[Code(name)], said, unit])
    return Table([Column("Metric"), Column("Value", True), Column("Unit")], rows)


def _conversation(ran: Run, row: Mapping[str, Any],
                  judged: Mapping[str, Any] | None) -> Conversation:
    episode = str(row["episode"])
    shown = transcript(row.get("turns") or ())
    kept = {one.rule: one for one in ran.flags if one.episode == episode}
    notes, marks = _notes(judged, shown, kept)
    entries: list[Any] = []
    for at, entry in enumerate(shown):
        if "tool" in entry:
            entries.append(_shown_call(entry))
            continue
        who = "Simulated user" if entry["name"].startswith("message ") else "Agent"
        entries.append(Said(who, str(entry.get("text") or ""), tuple(marks.get(at, ())),
                            entry.get("started"), entry.get("ended")))
    facts = [f"Conversation {episode}. {_ended_said(row)}."]
    if row.get("manner"):
        facts.append(f"Manner: {str(row['manner']).rstrip('.')}.")
    for turn in row.get("turns") or ():
        if turn.get("status") != "accepted":
            facts.append(f"{turn.get('reason') or 'A turn failed'}, attributed to "
                         f"{turn.get('charged_to')}.")
            break
    if row.get("stop_reason") == SNAPSHOT_FAILED and row.get("reason"):
        facts.append(f"{row['reason']}.")
    brief = (judged or {}).get("brief")
    if brief is not None:
        facts.append(f"Brief check: {_brief_said(judged).lower()}."
                     + (f" {brief.get('why')}" if brief.get("why") else ""))
    speech = row.get("speech")
    measures = (judged or {}).get("metrics") or (measured_in(ran.run, speech)
                                                   if speech else None)
    units = [(one["metric"], unit_of(one))
             for one in (ran.report.get("metrics") or {}).get("figures") or ()] or FIGURES
    tracks: tuple[tuple[str, str], ...] = ()
    if speech:
        held = speech["recordings"]
        tracks = tuple((name, held[speaker]["path"]) for name, speaker in (
            ("Agent's track", AGENT_SENDER), ("Simulated user's track", COUNTERPART_SENDER))
                       if (ran.run / held[speaker]["path"]).is_file())
    run_id = (ran.report.get("run") or {}).get("run_id") or ran.lineage.get("run_id")
    return Conversation(
        key=episode, title=str(row.get("scenario") or ""), facts=" ".join(facts),
        brief=shown_brief(row.get("brief")) or "", notes=notes, entries=entries,
        audio=f"{AUDIO}/{run_id}.{episode}.wav" if speech else None, tracks=tracks,
        metrics=_metrics_table(measures, units) if measures else None)


def transcripts(ran: Run) -> Transcripts:
    judged = {str(one["conversation_id"]): one for one in ran.report["conversations"]}
    return Transcripts(3, "Every conversation's transcript",
                       [_conversation(ran, row, judged.get(str(row["episode"])))
                        for row in ran.rows])
