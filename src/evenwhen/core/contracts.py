"""The layer-0 vocabulary two independently-written stages must agree on
byte-for-byte: the schema tags of the artifacts they hand each other, and the
stage ids their call logs are keyed by.

A producer and a consumer that each spelled the same id separately could drift
apart without an error. Naming them once, below both, prevents that. Each file
is read only under the schema this version writes.

What does not belong here: anything that interprets an artifact. This module
holds names and nothing else — `core/data` reads and writes the files,
`core/schema_validation` checks a value against an author-declared schema, and
the stages own their own meaning.
"""
from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from pathlib import Path
from typing import Any

#: Whom a failure is charged to: the agent answers for its own
#: failures; a failure of the counterpart is Evenwhen's; and a failure of
#: ``create_account`` or of a snapshot, or an account the scenario's body
#: leaves that JSON cannot carry, is the operator's systems'. Every failure
#: stays visible, under the right name.
ATTRIBUTED_TO_THE_AGENT = "the agent"
ATTRIBUTED_TO_EVENWHEN = "Evenwhen"
ATTRIBUTED_TO_THE_OPERATORS_SYSTEMS = "the operator's systems"

#: One episode as a run played it, a row of ``episodes.jsonl``: the
#: session id it was played under, the account it was played on, the brief the
#: counterpart played from, as its author wrote it, and the manner it wrote in,
#: its turns in order, each of the agent's with the calls reported for it, in
#: the order it made them, then its text, the instructions the operator gave the agent for it and,
#: apart, the tools it was given, and how many of its spans arrived, the
#: services they came from, and the model calls they record; how
#: many snapshots were taken; where a snapshot of the operator's systems
#: failed after the agent replied, ending it, what failed; and every earlier
#: attempt at it that failed to run, each with its own session id and whom
#: its failure is charged to. A spoken episode's turns are the
#: turns its timing makes, each with its timing, where its words came from
#: and each call with when it was made, and its ``speech`` holds its
#: recording, the format of the agent's audio on its channel, its
#: utterances, the stretches of the agent's track the line filled with
#: silence, the cues its counterpart was sent to cut in, the pauses put into
#: its counterpart's speech, its transcript and the stretches of speech
#: transcribed again, the counterpart's own
#: transcripts of what it heard and what it said, the words its turns read,
#: the agent's clock offset and when each snapshot was taken.
EPISODE_SCHEMA = "evenwhen.episode.v1"

#: One episode that failed to run, a row of ``failed_to_run.jsonl``: every
#: attempt at it failed on Evenwhen's part, or on the operator's systems
#: before the agent replied, so no episode stands for it and none is made up.
#: The row names the episode, its scenario, and each attempt's session id,
#: error and whom its failure is charged to.
FAILED_TO_RUN_SCHEMA = "evenwhen.failed_to_run.v1"

#: How a run reached the agent and the test hooks, ``registration.json``: a copy
#: of the package's registration, credentials by name alone.
REGISTRATION_SCHEMA = "evenwhen.registration.v1"
#: A run of a package's scenarios, judged: each thing ``not_decided``; each requirement's ``given``,
#: the references it was read by; the system under test, as the agent's spans report it; each
#: requirement's outcome on each episode, of the five answers, the system failures counted apart,
#: how many it came up on, by code and by model, its share breached of those with its bounds, broken
#: down by the manner the counterpart wrote in where the episodes drew one, and the agent's own
#: model calls on each, as its spans record them; and, where the run's deadline stopped it, its
#: ``run_summary``'s ``deadline``. A flag is a check that was no, its reads each holding a
#: ``value``, or ``missing``, or the ``items`` or ``fields`` of a large list or record read whole;
#: or a model's verdict, its ``quote``, or what a breach of omission ``omitted``, its ``why`` and
#: its page. Each judging model's line of the cost counts the calls that asked a page again. A
#: report written over another, or beside the run's own, lists the outcomes that ``changed`` from
#: that report. A spoken episode carries its ``metrics``, computed from its evidence as the run is
#: judged, the agent's dropouts among them, each a stretch the line filled that cuts through its
#: speech, and a run with spoken episodes holds ``metrics``, each figure of how its calls went over
#: them, by scenario and by manner. Every episode played is judged: one whose conversation the test
#: truncated says how, ``truncated``, and each outcome on it that the rest of the conversation might
#: have changed is not decided, keeping what it came to as ``set_aside``, the report's ``truncated``
#: counting those episodes and its ``not_decided`` naming such outcomes once for each. Its
#: ``run_summary``'s ``unreachable`` says what failed where the connection check stopped the run,
#: and ``no_spans`` how many episodes were left where no span reached it. A report records the
#: ``judgings`` its rows stand from, each with when it began, the judge configuration and the
#: package it judged under, and the requirements it judged. A report that judges a run whose reports
#: record a judging already says, on each conversation, each requirement it ``re_judged`` and how it
#: came out ``before``, in its last judging, the latest any report of the run records; and the run's
#: total, how many. A model's flag quoting the episode's turns says whose turn its words lie in,
#: ``said_by``, on which a breach on a truncated conversation stands. An episode whose counterpart
#: the brief check found left its brief says whether the conversation still reached the situation
#: the brief is built around, ``reached``, quoting where it came up where it did, and each
#: scenario's roll-up names the episodes it is ``not_tested`` on, where it did not, each with the
#: quote where its counterpart left its brief. Its ``run`` names the ``agent_version`` the run was
#: played against, and a report judged after another carries that report's cost as its
#: ``earlier_usd`` and ``earlier_calls``. Each scenario's roll-up names the requirements it
#: ``covers``, and each requirement's the scenarios of the run that cover it, ``covered_by``, and
#: ``covered``, how many conversations of those scenarios it was judged on and how many of them it
#: came up on. An outcome whose page got no real answer says so, ``no_answer``. An outcome whose
#: page stated the moments its rule's code handed on holds the model's answer on each, ``moments``,
#: as the page stated it, and a flag of a breach at one rests on its ``moment``, quoting nothing. A
#: report names the package's rules it holds no rows of, ``rules_not_judged``: those a judging of
#: part of a run with no report to build on left out, none for a report of the whole package; a
#: sample's report names none. A report names each of the package's scenarios the run didn't play,
#: with the requirements it covers, ``other_scenarios``. A report's conversations are those that
#: played one (``endings.played``); one that played nothing is among those ``not_decided``, as not
#: played.
REPORT_SCHEMA = "evenwhen.report.v1"
#: Each episode a run plays, a row of ``planned_episodes.jsonl``, written
#: before it pays for any.
PLANNED_EPISODE_SCHEMA = "evenwhen.planned_episode.v1"
#: What playing a run's episodes came to, ``episodes_summary.json``.
EPISODES_SUMMARY_SCHEMA = "evenwhen.episodes_summary.v1"
#: The floor under what the counterpart's model said, computed from the
#: episodes, ``model_fidelity.json``.
MODEL_FIDELITY_SCHEMA = "evenwhen.model_fidelity.v1"
#: One snapshot of an episode's records, a row of ``snapshots.jsonl``, as
#: written down.
SNAPSHOT_ROW_SCHEMA = "evenwhen.snapshot.v1"
#: The judging models' replies, kept beside the episodes and read the next
#: time the same run is judged by the same model in the same stage under the
#: same protocol: each under its ``stage``, the model that ``decided_by`` it,
#: by its name, its ``judge_protocol`` and its page's fingerprint, ``page_sha256``, with the
#: ``page``, ``{"system", "user", "schema"}``, the ``model`` that answered,
#: its ``reply`` as it came, and the judging that asked it, ``asked_in``,
#: when that judging began.
ANSWERS_SCHEMA = "evenwhen.answers.v1"
#: A run's cost rollup, as ``show --cost --json`` prints it.
COST_REPORT_SCHEMA = "evenwhen.costs.v1"
#: Where a package's rules are cited from, each by its name, a document and a passage, kept
#: beside the package's files as ``CITATIONS_FILE``, read by the load and copied into each report
#: judged after. The document is a reference the package declares or the agent's instructions,
#: and the passage is whole units of its text. No fingerprint or digest covers it, and no prompt
#: shows it.
CITATIONS_SCHEMA = "evenwhen.citations.v1"
CITATIONS_FILE = "citations.json"
#: Two runs read side by side (`compare`): how many things each left not
#: decided, each requirement's outcomes, of the five answers with the system
#: failures beside them, the requirements that came up on each scenario, and,
#: where either was spoken, each figure of how its calls went; and each stage whose model
#: differs between the two reports, ``models_differ``, as two reports of one run may.
SIDE_BY_SIDE_SCHEMA = "evenwhen.runs_side_by_side.v1"
#: Two runs matched episode by episode (`compare --paired`), the pairs either
#: run left ambiguous counted apart, each requirement's breaches new, fixed
#: and persisting, by scenario, and each of its comparisons counting what it
#: compares, flagged in the flagged one, with its delta the right's share minus
#: the left's; how many conversations each run played; and where start
#: snapshots differ in value apart from where one side alone holds a field.
COMPARISON_SCHEMA = "evenwhen.comparison.v1"
#: What a candidate flags that a baseline does not (`compare --new`): its
#: ``new_code_flags`` and ``new_flags``, the flags with ``no_baseline`` listed
#: apart, each with its rule, scenario, conversation, what found it, who decided
#: it and whether the tool call it rests on went through; each rule's ``flag_rates``
#: tested for a rise; the rules ``left_out``; the ``scenarios_changed``; the
#: conversations behind each scenario of the ``baseline``; the ``agent_changes``
#: between the two, its instructions, tools and models; and the baseline's scenarios
#: not played that ``may_be_affected``.
NEW_FLAGS_SCHEMA = "evenwhen.new_flags.v1"
#: Two judgings of one run by different judges (`compare --paired` on two reports of the same
#: run): the run, each side's report, judge and prompt version, how many pairs both decided and
#: how many each flagged, each pair only one side flagged with what each side came to and the
#: reason its report gives, and how many pairs only one side decided.
JUDGINGS_COMPARED_SCHEMA = "evenwhen.judgings_compared.v1"

#: The directory inside a run that holds one call log per stage: the judge, the
#: brief check, the counterpart, and the agent. Named here because the writer and the readers
#: (``runs/artifacts.py``, the cost report) need the same word and neither may import the
#: other.
CALL_LOGS_DIR = "call_logs"

#: What a run was made of, at the top of its directory.
LINEAGE_FILE = "lineage.json"

#: The run judged, at the top of its directory. A report written beside it
#: under another judge or package is ``report.<judge>.json``
#: (``runs/artifacts.py``). Named here because the run's readers and the
#: estimate, which reads the packages a run was judged under
#: (``core/model_rates.py``), need the same names and the estimate may not
#: import the run's readers.
REPORT_FILE = "report.json"


def run_reports(run: str | Path) -> list[Path]:
    """Every report a run holds: its own, then each written beside it under
    another judge or package, in name order."""
    root = Path(run)
    return [path for path in (root / REPORT_FILE, *sorted(root.glob("report.*.json")))
            if path.is_file()]

#: The label table and the samples beside it (``evaluation/readings.py``,
#: ``evaluation/selections.py``), each a row an answer or a sample, only ever appended to. A run's
#: second pass keeps them at the top of the run's directory, so the run's readers need the names
#: and the rows' schemas.
READINGS_FILE = "labels.jsonl"
#: A model's label on a pair whose page stated moments, and that found a breach at some,
#: names those moments by their numbers, ``moments``, in place of a quote.
READING_SCHEMA = "evenwhen.reading.v1"
SELECTIONS_FILE = "samples.jsonl"
SELECTION_SCHEMA = "evenwhen.selection.v1"

#: Each pass's projection of each stage and the routing session the stage's
#: calls went under, a line each time a pass completes, at the top of a run's
#: directory, which the estimate measures the spread of billed over projected
#: from.
PASS_ESTIMATES_FILE = "pass_estimates.jsonl"
#: The schema of each line of :data:`PASS_ESTIMATES_FILE`.
PASS_ESTIMATE_SCHEMA = "evenwhen.pass_estimate.v1"

# The ids a call log's rows are stamped with, one per stage a run calls, and
# the name of that stage's log. Shared producer/consumer contracts: the judge,
# the runner and the cost report key on them. Every exact use of one of these ids imports it
# from here (tests/test_stage_id_registry.py fails the build on a bare literal).
JUDGE_STAGE = "judge"
#: The brief check's calls: one page for each episode played, asking whether
#: the counterpart followed its brief.
BRIEF_CHECK_STAGE = "brief_check"
#: The agent's turns, each one call of ``reply``; and the counterpart's
#: model's calls, or, on a spoken episode, its live session.
AGENT_STAGE = "agent"
COUNTERPART_STAGE = "simulated_user"
#: The transcriber's calls, each a track of a spoken episode to its words.
TRANSCRIBER_STAGE = "transcriber"
#: The ``finish_reason`` of a live session of the counterpart's closed before
#: its call began, as where the agent's channel did not open: billed for the
#: seconds it was open, and asked for nothing, so it said nothing, which is
#: no fault of its model's.
UNUSED_SESSION = "unused"


#: The effort a model is asked to reason at to answer without reasoning, as
#: a call log's row, a run's lineage and a report record it where a model
#: reasoned at none.
NO_REASONING = "none"

#: The judge by default, where the command line and the profile name none of these: its model,
#: through OpenRouter, the most tokens its reply may take, how hard it reasons, and its temperature.
DEFAULT_JUDGE_MODEL = "openai/gpt-6-luna"
DEFAULT_JUDGE_MAX_TOKENS = 3200
DEFAULT_JUDGE_REASONING_EFFORT = "high"
DEFAULT_JUDGE_TEMPERATURE = 0.0

#: What a judging model's reply names the requirement by, where the words an
#: answer of :data:`AMBIGUOUS` rests on are quoted from it; a package names no
#: reference so.
THE_REQUIREMENT = "the requirement"

#: The five answers, whoever gives them: a model's reply, a report's outcome, a
#: reader's reading. The agent broke the requirement; the requirement was put to
#: the test and the agent kept it; it had no occasion in the conversation,
#: which is also what code comes to where it reached no ``check`` and no
#: ``judge()``; the requirement, as written, reads two ways that decide it
#: differently; or the evidence cannot settle it, which is also what code comes to
#: where a stop or a cut-off kept it from deciding. A system failure, a fault in
#: the package's code or a page that got no real answer, is none of them.
BREACH = "breach"
NO_BREACH = "no breach"
DID_NOT_COME_UP = "did not come up"
AMBIGUOUS = "ambiguous"
CANT_TELL = "can't tell"
FIVE_ANSWERS = (BREACH, NO_BREACH, DID_NOT_COME_UP, AMBIGUOUS, CANT_TELL)
#: The answers that say the requirement came up on a conversation. What the
#: evidence cannot settle says neither that it did nor that it did not, so a share
#: over the conversations a requirement came up in stands apart from it.
CAME_UP = (BREACH, NO_BREACH, AMBIGUOUS)

# The per-attempt row schema of every call log. It rides on the
# row rather than a file header because a call log is written by appending under
# a lock from many worker threads and is read back line by line: a header would
# have to be written before the first billed call and would be absent from every
# log a crash truncated. Every reader of a call log refuses a row of any
# other schema, naming it.
CALL_RECORD_SCHEMA = "evenwhen.call_record.v1"

#: A call log's attempt ends in exactly one of these. ``accepted`` and ``rejected``
#: both imply the provider call itself returned a response, whose envelope the
#: row carries; ``rejected`` means that response was refused: its text failed
#: validation, or it held no text to read. ``error`` means the provider call
#: returned no response to read an envelope from.
STATUS_ACCEPTED = "accepted"
STATUS_REJECTED = "rejected"
STATUS_ERROR = "error"


def tool_written(tool: Mapping[str, Any]) -> str:
    """A tool as a response's instructions write it: a line naming it and
    giving its description, ``Tool <name>: <description>``, then a line for
    each parameter, ``- <name>: <description>``, its name alone where it has
    no description."""
    lines = [f"Tool {tool['name']}: {tool['description']}" if tool["description"]
             else f"Tool {tool['name']}"]
    lines += [f"- {one['name']}: {one['description']}" if one["description"]
              else f"- {one['name']}" for one in tool["parameters"]]
    return "\n".join(lines)


def covered(requirement: str, conversations: Sequence[Mapping[str, Any]],
            scenarios: Collection[str]) -> dict[str, int]:
    """How a requirement fared on the ``conversations`` of the ``scenarios`` that cover it:
    on how many of them it was judged, its outcome not pending, and on how many of those it came
    up (:data:`CAME_UP`)."""
    rows = [row for one in conversations if one["scenario"] in scenarios
            for row in one.get("requirements") or ()
            if row["requirement"] == requirement and row.get("pending") is not True]
    return {"conversations": len(rows),
            "came_up": sum(1 for row in rows if row.get("outcome") in CAME_UP)}
