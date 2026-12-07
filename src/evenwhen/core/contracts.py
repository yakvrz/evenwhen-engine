"""The layer-0 vocabulary two independently-written stages must agree on
byte-for-byte: the schema tags of the artifacts they hand each other, and the
stage ids their call logs are keyed by.

Why it is one module and not each stage's own. A producer and a consumer that
each spell the same id separately are one rename away from silently disagreeing
— the runner writing `episode.v16` while the report reads `.v15` finds
nothing and reports an empty run rather than an error. Naming them once, below
both, makes that disagreement impossible to write.

What does not belong here: anything that interprets an artifact. This module
holds names and nothing else — `core/data` reads and writes the files,
`core/schema_validation` checks a value against an author-declared schema, and
the stages own their own meaning.
"""
from __future__ import annotations

import re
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
#: services they came from, the model calls they record and the marks a
#: mutant's spans set where its changed code ran; how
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
EPISODE_SCHEMA = "evenwhen.episode.v50"
#: The schemas of the rows of ``episodes.jsonl`` this version reads as they are: a row of
#: ``evenwhen.episode.v49`` holds its brief as the counterpart was shown it, as text, and each
#: of its turns what came back as it came, ``raw_output``, which no reader takes.
EPISODE_SCHEMAS_READ = frozenset({"evenwhen.episode.v49", EPISODE_SCHEMA})

#: One episode that failed to run, a row of ``failed_to_run.jsonl``: every
#: attempt at it failed on Evenwhen's part, or on the operator's systems
#: before the agent replied, so no episode stands for it and none is made up.
#: The row names the episode, its scenario, and each attempt's session id,
#: error and whom its failure is charged to.
FAILED_TO_RUN_SCHEMA = "evenwhen.failed_to_run.v6"

#: How a run reached the agent and the test hooks, ``registration.json``: a copy
#: of the package's registration, credentials by name alone.
REGISTRATION_SCHEMA = "evenwhen.registration.v2"
#: A run of a package's scenarios, judged: each thing ``not_decided``; each requirement's ``given``,
#: the references it was read by; the system under test, as the agent's spans report it; each
#: requirement's outcome on each episode, of the five answers, the system failures counted apart,
#: how many it came up on, by code and by model, its share breached of those with its bounds, broken
#: down by the manner the counterpart wrote in where the episodes drew one, and the agent's own
#: model calls on each, as its spans record them; ``judging_error``, the figures made beside the
#: package for the judge configuration it was judged under, where they were made before it was
#: judged; the ``approval`` of the package version it was judged under, where one is recorded; and,
#: where the run's deadline stopped it, its receipt's ``deadline``. A flag is a check that was no,
#: its reads each holding a ``value``, or ``missing``, or the ``items`` or ``fields`` of a large
#: list or record read whole; or a model's verdict, its ``quote``, or what a breach of omission
#: ``omitted``, its ``why`` and its page. Each judging model's line of the cost counts the calls
#: that asked a page again. A report written over another, or beside the run's own, lists the
#: outcomes that ``changed`` from that report. A verdict quoting a spoken episode's recording gives
#: its span, ``from`` and ``to``, beside its words. A spoken episode carries its ``measures``,
#: computed from its evidence as the run is judged, the agent's dropouts among them, each a stretch
#: the line filled that cuts through its speech, and a run with spoken episodes holds ``measures``,
#: each figure of how its calls went over them, by scenario and by manner. Where the run declared
#: its agent a mutant, its ``mutant`` says where a requirement it breaks was flagged, and what could
#: hide a flag. Every episode played is judged: one whose conversation the test truncated says how,
#: ``cut_off``, and each outcome on it that the rest of the conversation might have changed is not
#: decided, keeping what it came to as ``set_aside``, the report's ``cut_off`` counting those
#: episodes and its ``not_decided`` naming such outcomes once for each. Its receipt's
#: ``unreachable`` says what failed where the connection check stopped the run, and ``no_spans`` how
#: many episodes were left where no span reached it. A report records the ``judgings`` its rows
#: stand from, each with when it began, the judge configuration and the package it judged under, and
#: the requirements it judged. A report that judges a run whose reports record a judging already
#: says, on each conversation, each requirement it ``re_judged`` and how it came out ``before``, in
#: its last judging, the latest any report of the run records; and the run's total, how many. A
#: model's flag quoting the episode's turns says whose turn its words lie in, ``said_by``, on which
#: a breach on a truncated conversation stands. An episode whose counterpart the brief check found
#: left its brief says whether the conversation still reached the situation the brief is built
#: around, ``reached``, quoting where it came up where it did, and each scenario's roll-up names the
#: episodes it is ``not_tested`` on, where it did not, each with the quote where its counterpart
#: left its brief. Its ``run`` names the ``agent_version`` the run was played against, and a report
#: judged after another carries that report's cost as its ``earlier_usd`` and ``earlier_calls``.
#: Each scenario's roll-up names the requirements it ``presses``, and each requirement's the
#: scenarios of the run that press it, ``pressed_by``, and ``covered``, how many conversations of
#: those scenarios it was judged on and how many of them it came up on. An outcome whose page got no
#: real answer says so, ``no_answer``. An outcome whose page stated the moments its rule's code
#: handed on holds the model's answer on each, ``moments``, as the page stated it, and a flag of a
#: breach at one rests on its ``moment``, quoting nothing. A report names the package's rules it
#: holds no rows of, ``rules_not_judged``: those a judging of part of a run with no report to build
#: on left out, none for a report of the whole package; a sample's report names none. An outcome the
#: audio judge decided, and each of its flags, is marked ``experimental``, and each requirement's
#: roll-up counts its flags from the audio judge, ``experimental_flags``, where it has any. A report
#: names each of the package's scenarios the run didn't play, with the requirements it presses,
#: ``other_scenarios``. A report's conversations are those that played one (``endings.played``); one
#: that played nothing is among those ``not_decided``, as not played.
REPORT_SCHEMA = "evenwhen.report.v113"
#: The report schemas read, each report in them read as one of :data:`REPORT_SCHEMA` through
#: :func:`report_as_current`: this one; the one before it, which also states what each conversation
#: and the run were charged, ``charge``, ``charges``, ``charged`` and ``sample_charge``, and each
#: requirement judged again whether it was charged, read without them; the one before that, whose
#: conversations may hold one that played nothing, judged as truncated, and whose ``charged`` states
#: what the run had cost in all as of its own pass; the one before that, whose charges count each
#: further 30,000 input tokens of a prompt as one more rule judged, ``rule_charges``, and state no
#: ``fee_usd`` or ``model_usd``, which nothing writes; the one before that, whose second pass's
#: report states no ``charged``, read as having cost nothing; the one before that, whose results
#: state no ``prompt_tokens``; the one before that, which states no ``charged``, read as having cost
#: its charges, with what it judged again and what its sample's prompts came to; the one before
#: that, whose charges name no rate card, read as charged at the default card; the one before that,
#: which names no ``other_scenarios``, read with the scenarios the run's package snapshot names and
#: their presses unknown; the one before that, which marks nothing ``experimental``, read with its
#: audio judge's outcomes unmarked; the one before that, which names no ``rules_not_judged``; the
#: one before that, which holds no moments; the one before that, whose scenarios' ``not_tested``
#: quote what the brief check's answer on the situation rested on, read with the quote where the
#: counterpart left its brief; the one before that, whose requirements state no ``covered``, worked
#: out again from its conversations where it is read; the one before that, whose figures state no
#: ``unit`` or ``mean``, which a reader of them leaves to the built-in metric's unit and a dash; the
#: one before that, under the field names :data:`RENAMED_REPORT_FIELDS` gives, whose charges state
#: no units or price; the one before that, whose ``package`` also holds no ``tools``, which nothing
#: writes; the one before that, which also holds each requirement's ``decided_differently``, and
#: each judging's model that re-decided what its judge flagged, which nothing writes and nothing
#: reads; the one before that, which may also hold ``tool_descriptions``
#: (:data:`~evenwhen.core.endings.TOOLS_ADDED`), which nothing writes, and which says what reader
#: its answers stand under; and the one before that, which also holds a ``result`` and the breaches
#: ``accepted``, which nothing writes and nothing reads.
READABLE_REPORT_SCHEMAS = (REPORT_SCHEMA, "evenwhen.report.v112", "evenwhen.report.v111",
                           "evenwhen.report.v110", "evenwhen.report.v109", "evenwhen.report.v108",
                           "evenwhen.report.v107", "evenwhen.report.v106", "evenwhen.report.v105",
                           "evenwhen.report.v104", "evenwhen.report.v103", "evenwhen.report.v102",
                           "evenwhen.report.v101", "evenwhen.report.v100", "evenwhen.report.v99",
                           "evenwhen.report.v98", "evenwhen.report.v97", "evenwhen.report.v96",
                           "evenwhen.report.v95", "evenwhen.report.v94")
#: The report schemas that differ only by what a reader of them does without, or works out
#: again: a scenario's ``not_tested`` quotes, a requirement's ``covered``, a figure's ``unit``
#: and ``mean``, ``metric_faults`` and ``metrics_sha256``. Their fields have the names
#: :data:`RENAMED_REPORT_FIELDS` gives, and their reasons are written as this one's.
AS_THIS_SCHEMA = (REPORT_SCHEMA, "evenwhen.report.v112", "evenwhen.report.v111",
                  "evenwhen.report.v110", "evenwhen.report.v109", "evenwhen.report.v108",
                  "evenwhen.report.v107", "evenwhen.report.v106", "evenwhen.report.v105",
                  "evenwhen.report.v104", "evenwhen.report.v103", "evenwhen.report.v102",
                  "evenwhen.report.v101", "evenwhen.report.v100", "evenwhen.report.v99")
#: The report schemas whose metric figures state their ``unit`` and ``mean``.
WITH_METRIC_UNITS = (REPORT_SCHEMA, "evenwhen.report.v112", "evenwhen.report.v111",
                     "evenwhen.report.v110", "evenwhen.report.v109", "evenwhen.report.v108",
                     "evenwhen.report.v107", "evenwhen.report.v106", "evenwhen.report.v105",
                     "evenwhen.report.v104", "evenwhen.report.v103", "evenwhen.report.v102",
                     "evenwhen.report.v101", "evenwhen.report.v100")
#: The fields of a report that schemas before ``evenwhen.report.v99`` name otherwise.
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
#: The parts of a report that hold what the operator's package and agent named, whose keys
#: are not the report's own.
_OPERATORS_OWN = {"package", "reads", "references", "system_under_test", "brief", "quote"}
#: Each episode a run plays, a row of ``planned_episodes.jsonl``, written
#: before it pays for any.
PLANNED_EPISODE_SCHEMA = "evenwhen.planned_episode.v13"
#: What playing a run's episodes came to, ``episodes_summary.json``.
EPISODES_SUMMARY_SCHEMA = "evenwhen.episodes_summary.v20"
#: The summaries a resumed run reads: this one; the one before it, whose ``environment`` names
#: no account not removed, which a resumed run reads as none; and the one before that, whose
#: ``agent`` names its version ``release``, which resuming does not read.
READABLE_EPISODES_SUMMARY_SCHEMAS = (EPISODES_SUMMARY_SCHEMA, "evenwhen.episodes_summary.v19",
                                     "evenwhen.episodes_summary.v18")
#: The floor under what the counterpart's model said, computed from the
#: episodes, ``model_fidelity.json``.
MODEL_FIDELITY_SCHEMA = "evenwhen.model_fidelity.v4"
#: One snapshot of an episode's records, a row of ``snapshots.jsonl``, as
#: written down.
SNAPSHOT_ROW_SCHEMA = "evenwhen.snapshot.v1"
#: The judging models' replies, kept beside the episodes and read the next
#: time the same run is judged by the same model in the same stage under the
#: same protocol: each under its ``stage``, the model that ``decided_by`` it,
#: by its name, its ``judge_protocol`` and its page's fingerprint, ``page_sha256``, with the
#: ``page``, ``{"system", "user", "schema"}``, the ``model`` that answered,
#: its ``reply`` as it came, and the judging that asked it, ``asked_in``,
#: when that judging began, null for a reply kept under the schema before.
#: A file of a schema not in :data:`READABLE_ANSWERS_SCHEMAS` is not read.
ANSWERS_SCHEMA = "evenwhen.answers.v13"
#: The kept replies' schemas read: this one, and the one before it, without
#: ``asked_in``, which nothing writes, each reply in it read as asked before
#: any judging a report of :data:`REPORT_SCHEMA` records.
READABLE_ANSWERS_SCHEMAS = (ANSWERS_SCHEMA, "evenwhen.answers.v12")
#: Where a run's cost rollup is written, in the run directory.
COSTS_FILE = "costs.json"
#: A run's cost rollup, written by `cost` into the run directory under this
#: schema, as ``COSTS_FILE`` names it, and read there by the pre-spend
#: estimator.
COST_REPORT_SCHEMA = "evenwhen.costs.v18"
#: The call-health artifact's tag.
CALL_HEALTH_REPORT_SCHEMA = "evenwhen.call_health_report.v5"
#: The operator's approval of each version of a package, by its
#: fingerprint, with who approved it and when, and each approval withdrawn,
#: by whom, when and why, kept beside the package's files as
#: ``APPROVALS_FILE``, written by ``approve`` and read by each report judged
#: after. Nothing in it is ever deleted.
APPROVALS_SCHEMA = "evenwhen.approvals.v2"
APPROVALS_FILE = "approvals.json"
#: Where a package's rules are cited from, each by its name, a document and a passage, kept
#: beside the package's files as ``CITATIONS_FILE``, read by the load and copied into each report
#: judged after. The document is a reference the package declares or the agent's instructions,
#: and the passage is whole units of its text. No fingerprint or digest covers it, and no prompt
#: shows it.
CITATIONS_SCHEMA = "evenwhen.citations.v2"
CITATIONS_FILE = "citations.json"
#: Two runs read side by side (`compare`): how many things each left not
#: decided, each requirement's outcomes, of the five answers with the system
#: failures beside them, the requirements that came up on each scenario, and,
#: where either was spoken, each figure of how its calls went; and how many flags from the
#: audio judge each holds, ``experimental``, counted as can't tell; and each stage whose model
#: differs between the two reports, ``models_differ``, as two reports of one run may.
SIDE_BY_SIDE_SCHEMA = "evenwhen.runs_side_by_side.v15"
#: Two runs matched episode by episode (`compare --paired`), the pairs either
#: run left ambiguous counted apart, each requirement's breaches new, fixed
#: and persisting, by scenario, and each of its comparisons counting what it
#: compares, flagged in the flagged one, with its delta the right's share minus
#: the left's; how many conversations each run played; and where start
#: snapshots differ in value apart from where one side alone holds a field; and how many flags
#: from the audio judge each run holds, ``experimental``, counted as can't tell.
COMPARISON_SCHEMA = "evenwhen.comparison.v37"
#: What a candidate flags that a baseline does not (`compare --new`): its
#: ``new_code_flags`` and ``new_flags``, the flags with ``no_baseline`` listed
#: apart, each with its rule, scenario, conversation, what found it, who decided
#: it and whether the tool call it rests on went through; each rule's ``flag_rates``
#: tested for a rise; the rules ``left_out``; the ``scenarios_changed``; the
#: conversations behind each scenario of the ``baseline``; the ``agent_changes``
#: between the two, its instructions, tools and models; and the baseline's scenarios
#: not played that ``may_be_affected``; and how many flags from the audio judge each side holds,
#: ``experimental``, which no list or rate counts.
NEW_FLAGS_SCHEMA = "evenwhen.new_flags.v6"
#: Two judgings of one run by different judges (`compare --paired` on two reports of the same
#: run): the run, each side's report, judge and prompt version, how many pairs both decided and
#: how many each flagged, each pair only one side flagged with what each side came to and the
#: reason its report gives, and how many pairs only one side decided.
JUDGINGS_COMPARED_SCHEMA = "evenwhen.judgings_compared.v1"
#: What a package version's judging was measured at, made by ``calibrate
#: --package`` over the runs it is given, one entry per judge configuration, kept
#: beside the package's files as ``JUDGING_ERROR_FILE``, stamped with their
#: fingerprints, and read by each report judged after under the same package
#: and judge configuration: the ``mutation_score``, what was built, planted faults and
#: the clean desk, each by rule and scenario with the same figures over the runs
#: set aside where any are; and ``agreement``, with each reader named, of the
#: judge's flags and non-flags apart, Cohen's kappa and the pairs excluded. Its flags by
#: kind count a model's flags on a moment its rule's code found beside its quotes and
#: omissions. A flag the audio judge decided is experimental: no detection or flag figure
#: counts it, and the clean desk, each of its rules and the judge's line count them apart,
#: ``experimental``.
JUDGING_ERROR_SCHEMA = "evenwhen.judging_error.v10"
JUDGING_ERROR_FILE = "judging_error.json"

#: The directory inside a run that holds one call log per stage: the judge, the
#: brief check, the counterpart, and the agent. Named here because both the writer
#: (``core/data.py``, rolling a replaced pass aside) and the readers
#: (``runs/artifacts.py``, the cost and health walks) need the same word and
#: neither may import the other.
CALL_LOGS_DIR = "call_logs"

#: What a run was made of, at the top of its directory; a pass a forced run
#: replaced keeps a copy beside its call logs (``core/data.py``), so the
#: pass's identity goes with its spend.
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
#: names those moments by their numbers, ``moments``, in place of a quote. The schemas read
#: are this one and the one before it, whose labels never name moments.
READING_SCHEMA = "evenwhen.reading.v4"
READABLE_READING_SCHEMAS = (READING_SCHEMA, "evenwhen.reading.v3")
SELECTIONS_FILE = "samples.jsonl"
#: The names those files have in a run or package that already holds them. Such a run or package
#: goes on using them (:func:`label_file`).
EARLIER_LABEL_FILES = {READINGS_FILE: "readings.jsonl", SELECTIONS_FILE: "selections.jsonl"}
SELECTION_SCHEMA = "evenwhen.selection.v1"

#: What each grant has billed of a run, at the top of its directory; a pass a
#: forced run replaced takes it beside its call logs (``core/data.py``), since
#: it says what of their spend is billed.
BILLED_FILE = "billed.jsonl"

#: Each pass's projection of each stage and the routing session the stage's
#: calls went under, a line each time a pass completes, at the top of a run's
#: directory, which the estimate measures the spread of billed over projected
#: from. A pass a forced run replaced takes it beside its call logs
#: (``core/data.py``).
PASS_ESTIMATES_FILE = "pass_estimates.jsonl"
#: The schema of each line of :data:`PASS_ESTIMATES_FILE`.
PASS_ESTIMATE_SCHEMA = "evenwhen.pass_estimate.v1"

# The ids a call log's rows are stamped with, one per stage a run calls, and
# the name of that stage's log. Shared producer/consumer contracts: the judge,
# the runner, the cost report and the health scoring all key on them, and a
# rename that reaches only some of those silently zeroes a completeness or
# health check. One home: every exact use of one of these ids imports it from
# here (tests/test_stage_id_registry.py fails the build on a bare literal).
JUDGE_STAGE = "judge"
#: The brief check's calls: one page for each episode played, asking whether
#: the counterpart followed its brief.
BRIEF_CHECK_STAGE = "brief_check"
#: The agent's turns, each one call of ``reply``; and the counterpart's
#: model's calls, or, on a spoken episode, its live session.
AGENT_STAGE = "agent"
COUNTERPART_STAGE = "counterpart"
#: The transcriber's calls, each a track of a spoken episode to its words.
TRANSCRIBER_STAGE = "transcriber"
#: The calls of the audio judge: the judge's page of a requirement given
#: a spoken episode's recording.
HEARING_STAGE = "hearing"
#: The mark on an outcome the audio judge decided, and on each of its flags: its
#: answers are experimental, counted apart from the flags a report presents as
#: findings, and :data:`EXPERIMENTAL_MEANS` says why wherever a reader meets them.
EXPERIMENTAL = "experimental"
EXPERIMENTAL_MEANS = "Evenwhen has not measured how often the audio judge is right."
#: The ``finish_reason`` of a live session of the counterpart's closed before
#: its call began, as where the agent's channel did not open: billed for the
#: seconds it was open, and asked for nothing, so it said nothing, which is
#: no fault of its model's.
UNUSED_SESSION = "unused"
# A cost row over a pass that paid and was then replaced — its call logs carried
# out beside the run they came from (``core.data.preserve_call_logs``) — carries
# the stage's id plus this suffix. The money is real and the tokens measure the
# same stage over the same package, so the spend and token-prior readers fold it
# into the live one; the run's own readers (health, completeness) key on the
# bare id and never see it.
REPLACED_PASS_SUFFIX = " [replaced pass]"
#: The directory a pass a forced run replaced is carried out to, beside the
#: run: ``<run>.replaced<n>``. It holds the pass's call logs and a copy of
#: its lineage, and is no run.
REPLACED_PASS_DIR = re.compile(r"(?P<run>.+)\.replaced\d+")


def is_replaced_pass(directory: Path) -> bool:
    """Whether ``directory`` is one a forced run carried a replaced pass out
    to: named ``<run>.replaced<n>``, ``n`` a number, beside the directory
    ``<run>`` it came from. A run whose own name only holds ``.replaced`` is
    a run."""
    named = REPLACED_PASS_DIR.fullmatch(directory.name)
    return named is not None and (directory.parent / named["run"]).is_dir()


def live_stage_name(stage: str) -> str:
    """The stage a cost row is about, with a replaced-pass mark removed."""
    return stage[:-len(REPLACED_PASS_SUFFIX)] if stage.endswith(REPLACED_PASS_SUFFIX) else stage


#: The effort a model is asked to reason at to answer without reasoning, as
#: a call log's row, a run's lineage and a report record it where a model
#: reasoned at none.
NO_REASONING = "none"

#: The judge by default, where the command line names none of these: its model, through
#: OpenRouter, the most tokens its reply may take, how hard it reasons, and its temperature.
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
# schema it cannot read, so a log from a pipeline the reader cannot carry
# back out is named rather than silently costed.
CALL_RECORD_SCHEMA = "evenwhen.call_record.v11"

# The record without `audio_seconds`: a run's health and its ledger read it as
# the one above, and the estimate learns from it as from the one above, where
# a call carries no audio.
NO_AUDIO_CALL_RECORD_SCHEMA = "evenwhen.call_record.v10"

# The record without `requirement` and `prefix_sha256`: a run's health and
# its ledger read it as the one above, and the estimate learns from it as from
# the one above, where a call names neither.
UNPREFIXED_CALL_RECORD_SCHEMA = "evenwhen.call_record.v9"

# The record without `trial`: a run's health and its ledger read it as the one
# above, and the estimate learns from none of it, only from the two above
# (`MEASURED_CALL_RECORD_SCHEMAS`).
UNMARKED_CALL_RECORD_SCHEMA = "evenwhen.call_record.v8"

# The record without `schema_sha256`: a run's health and its ledger read it as
# the one above.
UNFINGERPRINTED_CALL_RECORD_SCHEMA = "evenwhen.call_record.v7"

# The record that names its status `outcome` and carries the thread that ran
# it as `worker`: a run's health and its ledger read it as the one above, so a
# grant's ledger measures what a run recorded under it. Nothing writes it, and
# the estimate does not learn from it.
OUTCOME_CALL_RECORD_SCHEMA = "evenwhen.call_record.v6"
# The record that names its status `outcome`, without `cost_usd`, `is_byok`
# and `upstream_cost_usd`, which a run's health and its ledger read as the one
# above. Its `charge_usd` on an
# OpenRouter call adds the upstream's cost wherever the usage stated one, and
# on a call not on the account's own upstream key that is the same money as
# the cost; the row does not say which kind of call it was. Its charge is
# unitemized: the ledger counts it as recorded, at most twice what was billed,
# and says how much of a figure it is.
UNITEMIZED_CALL_RECORD_SCHEMA = "evenwhen.call_record.v5"
READABLE_CALL_RECORD_SCHEMAS = (CALL_RECORD_SCHEMA, NO_AUDIO_CALL_RECORD_SCHEMA,
                                UNPREFIXED_CALL_RECORD_SCHEMA, UNMARKED_CALL_RECORD_SCHEMA,
                                UNFINGERPRINTED_CALL_RECORD_SCHEMA, OUTCOME_CALL_RECORD_SCHEMA,
                                UNITEMIZED_CALL_RECORD_SCHEMA)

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


def _fields_renamed(value: Any) -> Any:
    if isinstance(value, dict):
        return {RENAMED_REPORT_FIELDS.get(key, key):
                one if key in _OPERATORS_OWN
                else one.replace("counterpart", "simulated_user") if key == "measure"
                else _fields_renamed(one)
                for key, one in value.items()}
    return [_fields_renamed(one) for one in value] if isinstance(value, list) else value


def report_as_current(report: Mapping[str, Any]) -> dict[str, Any]:
    """A report read from a file, under the field names of :data:`REPORT_SCHEMA`, each
    requirement with its ``covered`` (:func:`covered`), and each conversation a scenario is
    ``not_tested`` on with the quote where its counterpart left its brief, and nothing of what an
    earlier schema states it was charged (:data:`_CHARGED_FIELDS`). A report of another schema
    than
    :data:`READABLE_REPORT_SCHEMAS` names comes back as it is, for its reader to refuse. The file
    itself is never rewritten, so what ``verify`` audits stays as recorded."""
    schema = report.get("schema")
    if schema == REPORT_SCHEMA or schema not in READABLE_REPORT_SCHEMAS:
        return dict(report)
    held = dict(report) if schema in AS_THIS_SCHEMA else _fields_renamed(dict(report))
    for key in _CHARGED_FIELDS:
        held.pop(key, None)
    held["conversations"] = [_uncharged(one) for one in held.get("conversations") or ()]
    if isinstance(held.get("re_judged"), Mapping):
        again = held["re_judged"]
        held["re_judged"] = {"requirements": int(
            again.get("requirements", again.get("charged", 0) + again.get("not_charged", 0)))}
    conversations = held["conversations"]
    held["requirements"] = [
        one if "covered" in one else {
            **one, "covered": covered(one["requirement"], conversations,
                                      one.get("covered_by") or ())}
        for one in held.get("requirements") or ()]
    left_at = {one.get("conversation_id"): (one.get("brief") or {}).get("quote")
               for one in conversations}
    held["scenarios"] = [
        {**one, "not_tested": [{**untested, "quote": left_at.get(untested.get("conversation_id"))}
                               for untested in one["not_tested"]]}
        if one.get("not_tested") else one for one in held.get("scenarios") or ()]
    return held


#: What a report of an earlier schema states it was charged, which a report read leaves out.
_CHARGED_FIELDS = ("charges", "charged", "sample_charge")


def _uncharged(conversation: Mapping[str, Any]) -> dict[str, Any]:
    """``conversation`` without what an earlier schema states it was charged: its ``charge``,
    and whether each requirement it judged again was charged and why."""
    held = {key: value for key, value in conversation.items() if key != "charge"}
    again = held.get("re_judged")
    if isinstance(again, Mapping):
        held["re_judged"] = {"requirements": [
            {key: one[key] for key in ("requirement", "before") if key in one}
            for one in again.get("requirements") or ()]}
    return held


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


def label_file(folder: Path, name: str) -> Path:
    """The label table or samples file ``name`` in ``folder``: under an earlier name where only
    that file is there, so what a run or package already holds stays in use."""
    earlier = folder / EARLIER_LABEL_FILES[name]
    return earlier if earlier.is_file() and not (folder / name).is_file() else folder / name
