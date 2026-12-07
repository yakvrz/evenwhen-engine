"""The README of an exported run: what the record is for, what's in it, how to check it, what a
check can't establish and, of a customer's copy, what it leaves out."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from evenwhen.core.report_format import counted


def _left_out(ids: Sequence[str]) -> str:
    """What the README says of the second passes whose reports were left out of the record."""
    single = len(ids) == 1
    named = ", ".join(f"`{one}`" for one in ids)
    return (f"The report{'' if single else 's'} of "
            f"{counted(len(ids), 'second pass', 'second passes')} by the same annotator ({named}) "
            f"{'was' if single else 'were'} left out: {'it' if single else 'they'} re-read flags "
            "of another judging of the run, on prompts other than those this report's judge was "
            "sent. A label in the table counts for this report only where it answered the prompt "
            "this report's judge was sent.")


def rendered_name(name: str) -> str:
    """The rendering of the report named ``name``, in the same folder."""
    return f"{name[:-len('.json')]}.md" if name.endswith(".json") else f"{name}.md"


def readme(report: Mapping[str, Any], report_name: str, rows: Sequence[Mapping[str, Any]],
           files: Mapping[str, str | None], second_pass: Mapping[str, Any] | None = None,
           withheld: Mapping[str, Sequence[str]] | None = None, *,
           recordings: bool = False) -> str:
    """The export's README: what the record is for, what's in it, how to check it, what a check
    can't establish and, of a copy that leaves out what the run's model calls cost
    (``withheld``, as its manifest lists it), that it does; the calls' ``recordings`` among
    what's in it where it holds them."""
    spoken = any(row.get("speech") for row in rows)
    again = report.get("re_judged")
    return "\n".join([*_readme_summary(report, rows, spoken, second_pass),
                      *_readme_checks(spoken, again, second_pass),
                      *_readme_limits(report, files, spoken, again, second_pass,
                                      customer=withheld is not None, recordings=recordings),
                      *(_readme_withheld(withheld) if withheld is not None else []),
                      *_readme_citations(report),
                      *_readme_contents(report_name, spoken, second_pass, recordings)])


def _readme_withheld(withheld: Mapping[str, Sequence[str]]) -> list[str]:
    """What the README says this copy leaves out."""
    fields = sum(len(one) for one in withheld.values())
    return ["", "## What this copy leaves out", "",
            f"What Evenwhen's model calls cost isn't in this copy: {counted(fields, 'field')} of "
            f"{counted(len(withheld), 'file')}, each listed under `withheld` in `manifest.json`. "
            "The lineage here gives the sha256 of each of those files as this copy holds it, so "
            "`check.py` checks them against it, not against the files as the run recorded them."]


def _readme_summary(report: Mapping[str, Any], rows: Sequence[Mapping[str, Any]], spoken: bool,
                    second_pass: Mapping[str, Any] | None) -> list[str]:
    """The README's title and what the run played and judged."""
    episodes = report.get("conversations") or ()
    run_id = (report.get("run") or {}).get("run_id")
    truncated = sum(1 for one in episodes if one.get("truncated") is not None)
    return [
        f"# Run record: {report.get('package_name')}, run {run_id}",
        "",
        f"This run played {counted(len(rows), 'conversation')}{' on calls' if spoken else ''} and "
        f"judged {sum(1 for one in episodes if one.get('requirements'))} of them against "
        f"{counted(len(report.get('requirements') or ()), 'rule')}, using prompt version "
        f"{report.get('prompt_version')}."
        + (f" Truncated conversations ({truncated}) were judged on what came before the test "
           "stopped them." if truncated else "")
        + (f" The annotator {second_pass['annotator']} re-read its flags in a second pass, which "
           "is also in this record." if second_pass is not None else "")
        + (f" {_left_out(second_pass['left_out'])}"
           if second_pass is not None and second_pass["left_out"] else "")
        + " You can check everything below with Python 3 and nothing else.",
        "",
    ]


def _readme_checks(spoken: bool, again: Any, second_pass: Mapping[str, Any] | None) -> list[str]:
    """How to run the README's check, and what it checks."""
    return [
        "## Check it",
        "",
        "```",
        "python3 check.py",
        "```",
        "",
        "It prints one line for each check and exits 0 if they all pass. If one fails, it lists "
        "each problem and exits 1. It checks that:",
        "",
        "- every file matches its sha256 in `manifest.json`, and the folder has no other files;",
        "- each file under `run/` matches the run's lineage, and each file under `package/` "
        "matches its sha256 in the report;",
        "- each standard the package adopts is identified by the sha256 of its text and code, "
        "the package's sha256 covers those, and every rule the report judges from a standard "
        "belongs to one of them;",
        "- every quote of the conversation behind a flag appears word for word in the turns of "
        "whoever the report says said it"
        + (", and a quote of a call's recording is among the transcript's words at the times "
           "given" if spoken else "")
        + "; a quote of a call the agent made, of what a tool returned, of the records or of a "
        "document is counted as the judge found it;",
        "- every result from a code check follows from what the code recorded: no prompt was "
        "sent, and there's a flag for each failed check, with the check's line and the values the "
        "code read;",
        "- each conversation is judged according to how it ended: a truncated conversation is "
        "judged on what came before the stop, and each answer on it counts or is undecided as "
        "`endings.py` decides;",
        *(["- each rule re-judged on a conversation has an outcome on it and the last answer the "
           "report records for it;"] if again else []),
        "- what the report leaves undecided and its counts follow from its conversations and "
        "their answers, including each scenario's brief check answers and the conversations it "
        "wasn't tested on, and the scenarios that cover each rule follow from what the report "
        "says each scenario covers;",
        "- each quality metric's figures follow from the values its conversations hold.",
        *(["- each flag the second pass re-read was asked on the prompt the run's judge was "
           "asked, by the prompt's sha256, each of its answers has the same value in its label "
           "table, and every quote behind it appears where the report says, the same as the "
           "run's own; its labels tell whether each flag from a model was confirmed, rejected or "
           "not re-read."] if second_pass is not None else []),
        "",
    ]


def _readme_limits(report: Mapping[str, Any], files: Mapping[str, str | None], spoken: bool,
                   again: Any, second_pass: Mapping[str, Any] | None, *,
                   customer: bool = False, recordings: bool = False) -> list[str]:
    """What the README's check can't establish, and which package version judged the run if it
    isn't the one that played; for a ``customer``, naming no command; where the export holds
    the calls' ``recordings``, that they're there to listen to."""
    recheck = "" if customer else ": `evenwhen recheck <run> --package <package>`"
    given = ("the one given when the export was made" if customer
             else "the one `evenwhen export` printed")
    left_out = sorted(name for name, at in files.items() if at is None)
    standards = [f"{one.get('name')}, version {one.get('version')}, code "
                 f"`{str(one.get('code_sha256'))[:12]}`"
                 for one in (report.get("package") or {}).get("standards") or ()]
    judged_under = (report.get("package") or {}).get("sha256")
    played = (report.get("run") or {}).get("package_sha256")
    lines = [
        "## What it can't check",
        "",
        "- **Whether a model's answer was right.** The record shows what the run concluded, not "
        "that each answer was correct. To measure that, use the package's mutants (does the run "
        "detect their injected faults?) and have people review the flags.",
        "- **What the judge was sent and what it replied.** The record holds the results it gave "
        "back, with each prompt's sha256, not its prompts or replies, so a quote of a call the "
        "agent made, of what a tool returned, of the records or of a document is as the judge "
        "found it.",
        "- **Whether each code check came out as recorded.** That means running the rule's code "
        f"on the conversation again, which needs Evenwhen{recheck}. Here, a flag from code shows "
        "the line of its check and every value the code read along the way.",
        "- **Each quality metric's value on a conversation.** A package's metric is its own code, "
        "and a call's built-in metrics read its recording, so working them out again needs "
        f"Evenwhen{recheck}.",
        "- **Who made this export.** The manifest detects a file changed after it was written, "
        f"but not a file changed along with a rewritten manifest. Compare the sha256 of "
        f"`manifest.json` with {given}.",
        "- **Whether the conversations happened as recorded.** The conversations, calls and "
        "records are Evenwhen's own record of them.",
    ]
    if again:
        lines.append("- **The run's earlier judging passes.** The reports they wrote aren't in "
                     "this export, so each re-judged rule's previous answer, when it was given, "
                     "its prompt version, judge configuration and package are as this report "
                     "records them.")
    if second_pass is not None:
        lines.append("- **Which conversation and rule a label's digests refer to.** Each label is "
                     "matched to the flag whose prompt it answered, not by its digests.")
    if second_pass is not None and second_pass["left_out"]:
        lines.append("- **Why a second pass's report was left out.** It isn't in this export, "
                     "so the check takes the manifest's word that it re-read another judging. "
                     "Its labels are in the table.")
    if spoken:
        lines.append("- **Whether the transcriber heard each call correctly.** A quote from a "
                     "call is checked against the transcript, not the audio."
                     + (" The recordings are here to listen to." if recordings else ""))
    if standards:
        lines.append(f"- **The code of the standards' rules** ({'; '.join(standards)}). It's "
                     "Evenwhen's code and isn't in this export. The report identifies it by "
                     "sha256, `code_sha256` under `package.standards`: the code that judged this "
                     "run is the Evenwhen standard with that name and version whose code has that "
                     "sha256.")
    if left_out:
        lines.append(f"- **The package's code in {counted(len(left_out), 'file')}** that the "
                     f"report has a sha256 for: {', '.join(f'`{one}`' for one in left_out)}. "
                     "Nothing matching those sha256s was found where the package was read from, "
                     "and a run keeps only its package's sha256s, not its files.")
    if judged_under != played:
        lines += ["", f"This run was judged with package version {str(judged_under)[:12]}, but it "
                  f"played version {str(played)[:12]}. `package/` has the files it was judged "
                  "with, and `run/package_snapshot.json` has the package as played."]
    return lines


def _readme_citations(report: Mapping[str, Any]) -> list[str]:
    """Where each cited rule comes from, if any rule is cited."""
    cited = [one for one in report.get("requirements") or () if one.get("citation")]
    if not cited:
        return []
    bar = "\\|"
    return ["", "## Citations", "",
            "Where each cited rule comes from, as the package said when the report was written. "
            "Citations aren't part of what was judged: no prompt includes them, and no sha256 "
            "covers them.", "",
            "| Rule | Document | Passage |", "| --- | --- | --- |",
            *(f"| `{one['requirement']}` | {one['citation']['document']} | "
              f"{one['citation']['passage'].replace('|', bar)} |"
              for one in cited)]


def _readme_contents(report_name: str, spoken: bool, second_pass: Mapping[str, Any] | None,
                     recordings: bool) -> list[str]:
    """What the README says each rule is judged on, and what each file in the record holds."""
    lines = [
        "",
        "Each rule is judged on its statement, which is in `run/package_snapshot.json` and the "
        "report, and on the references each prompt gives in full, which are in the report under "
        "`references`. The run doesn't record a passage of a reference for a rule, because a "
        "prompt gives the whole reference.",
        "",
        "## What's here",
        "",
        "| Path | What's in it |",
        "| --- | --- |",
        f"| `run/{report_name}` | The report: what's undecided, each conversation's outcome for "
        "each rule, who decided it and the evidence: a model's quote, where it is and the sha256 "
        "of its prompt, or a check's line and the values it read |",
        f"| `run/{rendered_name(report_name)}` | The same report, formatted to read |",
        "| `run/episodes.jsonl` | Each conversation as it was played: every message, response and "
        "call in order" + (", and for a call its timing and transcript" if spoken else "") + " |",
        "| `run/snapshots.jsonl` | The records at the start, after each response and at the "
        "end |",
        "| `run/package_snapshot.json` | The package as the run played it: each file's sha256, "
        "each adopted standard's sha256s for its text and code, each rule's statement, each "
        "scenario and the references |",
        "| `run/lineage.json` | The run: its package, models, judge configuration and the sha256 "
        "of every file it recorded |",
        "| `run/planned_episodes.jsonl`, `run/failed_to_run.jsonl` | The conversations planned, "
        "and those that failed to run |",
    ]
    if recordings:
        lines.append("| `run/recordings/` | Each call's recording, with a track for each side |")
    if second_pass is not None:
        lines.append(f"| {', '.join(f'`{one}`' for one in second_pass['reports']) or 'No report'}"
                     " | The second pass's report, which lists the sample it read. There's none "
                     "if the pass stopped before finishing |")
        lines.append("| `run/labels.jsonl`, `run/samples.jsonl` | The second pass's label "
                     "table, each label giving the last prompt its model answered, and the sample "
                     "of flags it read |")
    lines += [
        "| `package/` | The package's files as the run was judged with them: its rules' code, "
        "scenarios, agent, environment and references |",
        "| `manifest.json` | The sha256 of every other file, the run's files the record leaves "
        "out (`files_left_out`: the record of each model call, with the judge's prompts and "
        "replies), where each package file is, and the sha256s of each standard the package "
        "adopts |",
        "| `check.py` | The check, using only Python's standard library |",
        "| `quotes.py` | How Evenwhen finds a quote in a text, used by `check.py`: the same code "
        "the judge's quotes were checked with |",
        "| `endings.py` | How a conversation's ending affects its judging, used by `check.py`: "
        "the same code the run judged each conversation with |",
        "",
    ]
    return lines
