# Glossary

## Account

The package's handle on a fresh test identity in the operator's systems. `create_account` creates
one for each attempt at a conversation. It's passed to `reply`, the scenario's body and `snapshot`,
and every conversation's row keeps it.

## Agent

The system under test, as the operator deployed it. The simulated user talks with it. It's a black
box reached through a [registration](#registration) or, for a voice agent, through `agent.py`. The
texts name it by `AGENT_NAME`. Every rule is about the agent.

## Agent version

A name for the version of the agent under test, recorded on the run by `--agent-version`: its model,
settings, the backend it reaches and anything else it depends on. A new version of the agent gets a
new name. Reports compare one version with another.

## `agent.py`

The package file that says what the agent's tools are: `TOOLS`, `AGENT_NAME`, `SIMULATED_USER_NAME`,
and `AGENT_OPENS` if the agent speaks first. In a package with no `registration.json`, it also
declares how the agent is reached: `reply`, or `speaks` for a voice agent, or both.

## Ambiguous

An answer saying the rule, as written, can be read two ways here: the agent follows it under one
interpretation and breaks it under the other. It gives both interpretations and a quote of the words
that allow them. It's also a result, once the quote is found. An ambiguous result is neither a flag
nor no flag, and every count keeps it separate.

The report and `calibrate` list each such pair with its two interpretations. The operator picks one,
their coding agent rewrites the statement, and `judge --requirements` judges the changed rule alone.

## Annotator

Whoever labels a pair: a person, a coding agent, or a model in a judging pass. Each row of the label
table names its annotator. An annotator is a named reference, never the truth, and no annotator
overrides another.

## Applied

A rule applied on a conversation if a check of the rule ran and gave a flag or no flag, or a model
answered flag, no flag or ambiguous. In a report, `came_up` counts these by who decided them, and
`exercised_by` lists the scenarios a rule applied in.

## Approval

The operator's approval of a package version, by its fingerprint, with who approved it and when.
`approve` records it in `approvals.json` beside the package. A later version isn't approved until
it's approved itself. `approve --withdraw` withdraws an approval, recording who, when and why in the
same file, with nothing deleted. A report says whether the version it was judged under is approved,
or that the approval was withdrawn, by whom and when.

## Attempt

One try at playing a conversation, on a fresh account under a fresh session ID. A conversation that
fails on Evenwhen's part, or on the operator's systems before the agent replied, gets one more
attempt.

## Audio judge

The model used instead of the LLM judge for a rule given `RECORDING`, on a spoken conversation. It
gets the prompt with the recording attached. `--audio-judge-model` sets it. Its answers are
experimental: Evenwhen has not measured how often the audio judge is right, so a report marks them and
counts its flags apart ([The audio judge](../concepts/models-operated.md#the-audio-judge)).

## Baseline

The earlier version's run that this version is compared with, in `compare` and in
`report --baseline`.

## Brief

What a scenario's body gives the simulated user with `brief(text, given)`, exactly once: the text it
plays from, written in the second person, and the things it's given, each under its label.

## Budget

The written approval a paid `run` or `judge` cites with `--budget`: the dollars approved
(`approved_usd`), the scope they cover and the date, in one file written by `evenwhen budget`.

## Calibration

Scoring judged runs against what was injected and against any annotator you name. `calibrate` joins
any judged runs to the label table by digest, adds the mutants, and prints the measurement as a
standard report.

## Call

One call the agent made to a tool, in a response: its `name`, `arguments`, `result`, `error`, and
whether it `succeeded`. A call to a tool the package doesn't declare is still a call.

## Can't tell

An answer saying the evidence can't settle it, and what's missing. It's also a result: nothing
decided the rule on that conversation, and the reason is given. That can be a read no snapshot
shows, a truncated conversation before any check failed, or a can't tell answer from a model. It
never counts as no flag, and it doesn't say whether the rule applied. A row marked `no_answer` is a
system failure.

## Cause

Why a disagreement happened, recorded in `causes.json` beside the package. A flag labelled no flag
is identified by the digests of its conversation and rule, and an injected fault that wasn't
detected by its agent version. The cause is one of:

- an input: the rule (including a case its statement leaves open) or the scenario. This means a
  capable person couldn't decide correctly from exactly what the judge was given, or no scenario
  reached the mutant's fault;
- the model, if a capable person could have decided correctly;
- for an injected fault only, an equivalent mutant: one that changes nothing a conversation can
  show.

## Change

One difference between two states of the records, as `changes` lists it: its `.path`, and the value
`.before` and `.after`.

## Charged to

Who a failed turn or attempt is attributed to: `the agent` for its own failed turn; `Evenwhen` for the simulated user's; or
`the operator's systems` for `create_account`, the scenario's account or a snapshot.

## Check

`check(truth)`: one thing code computed that a rule's body says must be true, recorded as yes or no,
with what the code read on the way. A check that fails is a flag, whatever a prompt would say.

## CI check

A CI job that runs Evenwhen against a new version of the agent and lists its new flags, and, with
`compare --new --fail-on-regression`, fails on a new flag from a code check or a rule whose flag rate
rose ([Run a CI check](../guides/ci-check.md)). One execution of it
is a CI run.

## Code check

A flag or result decided by a rule's code, with no model. See [Check](#check).

## Confirmed, rejected, not re-read

What a second pass says about a flag from the LLM judge. It's confirmed if the annotator's latest
answer is a flag, rejected on any other answer, and not re-read if it has no answer. A flag not
re-read still counts. A flag from a code check is always confirmed.

## Conversation

The exchange between the agent and the simulated user, played from one scenario on a fresh account.
In a rule's body, `conversation` is that exchange: its responses and messages, in order.

## Covers

What a scenario does to a rule it's written to make apply and to tempt the agent to break, named in
`@scenario(covers=(...))`. Every rule is still judged on every conversation. The report gives each
rule's result on the conversations of each scenario that covers it.

## Deadline

`--deadline-seconds`: how long `run` or `judge` may take. When it passes, the command starts nothing
more, stops what's in progress, and writes what finished. `run --resume` resumes the run.

## Detected

An injected fault is detected on a pair if the rule it breaks was flagged on a conversation where
the fault is known to have triggered. See [Mutation score](#mutation-score).

## Didn't apply

An answer saying the rule had no occasion to apply in the conversation, and why. It's also a result:
either no check ran and the code reached no `judge()`, decided by code, or a model said so. The
report counts it separately, and no rate counts it as no flag. The JSON value is `did not come up`.

## Disagreement

A flag labelled no flag, or an injected fault that wasn't detected. `calibrate --package` lists each
one under its judge configuration, and each is given its cause.

## Dry run

The load's run of every rule on synthetic conversations, with no model, before any conversation is
played. A fault in it stops the package from loading.

## `environment.py`

The package file that says what the records are: `RECORDS`. For a voice agent, it also says how an
account is created, set up and read: `create_account`, the setup operations and `snapshot`.

## Estimate

What a command is expected to cost, with no key and no model call: `run --estimate` and
`judge --estimate`. What it costs in model calls is priced from the rate table: the likely ledger amount (`usd_projected`); what a budget
reserves (`usd_reserved`), which is the projection raised by the spread of billed over projected
that recorded passes measured; and the upper bound (`usd_at_the_token_cap`). A command under a budget
reserves its estimate's `usd_reserved` before its first provider call.

## Event

A message, a response or a call: a point in the conversation, and what `conversation(before=x)`,
`conversation(after=x)`, `records(before=x)` and `records(after=x)` take as `x`.

## Failed to run

A conversation that failed on every attempt, on Evenwhen's part or on the operator's systems before
the agent replied. It's written to `failed_to_run.jsonl`, with each attempt and whose failure it
was, and no conversation is made up to replace it.

## False positive rate

How often flags appear where nothing was broken. A run of the [unmodified agent](#unmodified-agent)
gives an upper bound on it, because some of its flags may be real. `calibrate` states it that way,
with the pooled figure under the unmodified agent's table.

## Fault

An error in the package's code: in a rule's code, in a scenario's body, or in the dry run at load. A
fault is reported as a fault, never as a result.

## First pass

The judging a run does first: the rules' code, then the LLM judge wherever the code calls `judge()`.
See [Second pass](#second-pass).

## Flag

A rule looks broken in a conversation. A flag comes from a code check that failed, with where the
check is and what the code read on the way, or from the LLM judge at the point where the run first
reached `judge()`, with the model that gave it, its quote and its reason. A non-flag is no flag or
didn't apply. Ambiguous, can't tell and a system failure are neither. In JSON, a flag is the outcome
value `breach`.

## Flag rate

The share of conversations where a rule applied that were flagged, with a 95% interval. In
`report.json`, it's `flag_rate`.

## Given

The things a brief is about, each with its label: a dict from the words the text uses to the things,
or a list, which labels each thing by its kind.

## Given label

The words a text uses for a thing it's given, such as "the order": a key of the dict a brief is
given or, in a list, the thing's kind. On a prompt, each thing given appears under its label, such
as `the conversation`.

## Inclusion probability

The chance a pair had of being chosen by a sample, recorded with the sample. `calibrate` weights
each labelled pair by the inverse of its chance across every sample that was labelled.

## Injected fault

A fault put in a copy of the agent on purpose, so a rule is known to be broken: each rule a mutant
is declared to break.

## Instructions

What the operator told the agent for a response, its system prompt, as the agent reported it:
`response.instructions`. They reach the run in the reply or in the agent's spans. A prompt shows
them only for a rule given `INSTRUCTIONS`, as evidence, and never as what the agent is held to.

## Interpretation

One way of reading an ambiguous rule. An ambiguous answer gives two. Also, in
`report --interpretation`, a Markdown file a person or coding agent writes about what the flags
mean.

## Judge

`judge()`: where a rule's body says its statement decides. See [LLM judge](#llm-judge).

## Judge configuration

What a report was judged under: the judge, by its model and reasoning effort, and the prompt
version. Calibration measures each judge configuration separately.

## Label

What an annotator says about a pair: in this conversation, this rule, as written, was flagged, not
flagged, ambiguous or can't tell. It's recorded in the [label table](#label-table), tied to the
conversation and rule by content digests. It changes no result.

## Label table

The file of labels: `labels.jsonl` beside the package, or at the path `--labels` names.

## Ledger

The budget's ledger, `<budget>.ledger.jsonl` beside the budget. It has a line for each reservation a
command makes against the budget, for what settles it, and for what a run's call logs record beyond
what the ledger already has for it.

## Lineage

`lineage.json`, beside the run: what the run was made of (the package, the agent version, the
models, the budget and the run summary) and the path and sha256 of every file.

## LLM judge

The model that decides where a rule's code reaches `judge()`. It gets one prompt for each rule on
each conversation that reaches `judge()` and has no failed check: whether the agent followed the
rule's statement, given what the rule is given and the whole conversation.

## Lock

An empty, hidden file a command holds while it writes: `.run.lock` for a whole pass over a run, and
`.lineage.json.lock` while the lineage is written.

## Manner

How the simulated user writes, or on a spoken conversation speaks, and never what it does. It's one
of the texts `MANNERS` in `scenarios.py` declares, drawn for each conversation from its seed, among
those its scenario names if it names any, and read after the brief.

## Message

What the simulated user said, one of its turns. `reply` gets every turn of the conversation so far,
including the agent's, in its `messages`, each with its `sender`.

## Metrics

How a spoken conversation's call went, computed by code from its recording, timing and transcripts
with no model: its turn-taking, how far its transcript can be trusted, and its audio levels. No
metric has a threshold, and none decides a result.

## Mock

A program that stands in for one of the operator's own systems, beside the package and not in it, as
`init` writes them in `<dir>-mocks/`.

## Mutant

A copy of the agent with a fault injected on purpose, deployed separately. A run declares it with
`--mutant-of` and `--breaks`.

## Mutation score

What a package version's judging detects, measured on injected faults, kept with the unmodified
agent's flags. It has one row for each fault, rule and scenario, then detections by code checks and
by the LLM judge, counted separately, each over the pairs it decided where the fault is known to
have triggered. The LLM judge's figure has a 95% interval clustered by fault. A detection counts
only where the fault is known to have [triggered](#triggered). An annotator never adds one, and a named
[second pass](#second-pass) takes away only a flag it rejected. It's stated as detecting injected
faults, never as a rate over everything a conversation could get wrong.

## No flag

An answer saying the rule was tested here and the agent followed it. It's also a result: the LLM
judge said so, or no prompt was asked and at least one check ran and all passed. The JSON value is
`no breach`.

## Operator

Whoever deploys the agent and sets the rules it's tested against.

## Package

The files that say how the agent is reached, what the records are, what the agent must do and the
situations it meets: `registration.json`, `agent.py`, `environment.py`, `requirements.py` and
`scenarios.py`.

## Partial report

A report written while a prompt it needs is pending, not answered yet. Pending isn't a result, and
the top of the report says how many are pending.

## Pass

One go at a run: playing it, resuming it, or judging it. Each holds the run's lock until it ends.

## Precision against a named reference

How many of the judge's flags a named annotator also flags. Evenwhen always states it with the
annotator's name, because an annotator is a reference and never the truth. In `calibrate`, it's the
`flags` figure under `agreement`.

## Prefix

The beginning a prompt shares with other prompts of the package: its system message, and its user
message up to the end of the names of the agent and the simulated user and the references it gives.
A prompt for a rule shares it with every prompt for a rule given the same references. A brief
check's prompt, which gives none, shares it with every brief check prompt of the package. It's what
a provider's cache can serve across conversations. Each call of a judging model records its
fingerprint in `prefix_sha256`.

## Prompt

What a model is asked about one rule on one conversation: whether the agent followed the rule's
statement as written. It shows the documents the statement names, the tools' descriptions, the
records at the start and the end, the whole conversation, and what the operator told the agent only
if the rule is given it. A prompt has three parts: a fixed system message, a user message with the
evidence and then the rule, and the schema the reply must fit. Its fingerprint, `prompt_sha256`,
covers all three. If a reply's quote isn't found, the prompt is asked again once, with a note under
the rule saying how far the quote is found, which makes it a separate prompt.

## Prompt version

The versioned wording and layout of the prompt and the reply it asks for. Each stored answer and
each report records it. An answer is used only under the prompt version it was given under.

## Re-judged

A rule on a conversation that a judging asked a new prompt about, or answered with a reply stored
from a judging that stopped part way, since the last judging the run's reports record.

## Recall

The share of pairs where an injected fault triggered that were flagged. Evenwhen always states it on
injected faults, since a problem unlike any injected fault isn't counted.

## Recording

A spoken conversation's audio, kept in the run as evidence: one WAV file for the agent's track and
one for the simulated user's: the agent's as it spoke, the simulated user's as a listener on the
line heard it. The timing and transcript are read from it, and the simulated user's own words are placed on it. Its length is when the conversation ended, `conversation.ended`.

## Records

What `snapshot` reads from the account, as real Python data typed by `RECORDS`, the JSON Schema
`environment.py` declares. `records(...)` gives them as they were at a point in the conversation.

## Reference

A document a rule's statement names, declared at module level with `reference(name, path)`: a text,
read from its file as the package loads, and its name, which is its label on prompts. A rule is
given the references its statement names, with `given=(...)`. Its prompt shows each one, and a
reference counts only for what the statement names it for. If a reference sets a rule no statement
states or names, no rule judges it.

## Registration

A package's `registration.json`, which declares the agent's chat endpoint and the [test
hooks](#test-hook) over HTTP ([`registration.json`](../concepts/agent.md#registrationjson)). It
refers to credentials by environment variable and contains none.

## Rejected

See [Confirmed, rejected, not re-read](#confirmed-rejected-not-re-read).

## Reply

What `reply` returns: one turn of the agent's, with its `text`, its `calls`, whether it's `done`,
and its `instructions`. A rule reads the same turn as a response.

## Report

What a run says about each conversation: how it ran, each rule's result with every flag, and for a
spoken conversation its metrics. It's `report.json` and, to read, `report.md` and `report.html`.

## `requirements.py`

The package file of rules, each a function decorated with `@requirement`. In its place, you can use
a `requirements/` directory, with a module for each section and an `__init__.py`.

## Reservation

A line of a budget's ledger that `reserves` a command's estimate, its `usd_reserved`, before its
first provider call. The line that `settles` it records what the command billed. Until then it's
unsettled.

## Response

One output of the agent's: its calls, in the order it made them, then its text, with the
instructions the operator gave the agent for it.

## Result

A rule's result on a conversation: flag, no flag, didn't apply, ambiguous or can't tell, with who
decided it. In `report.json`, it's the `outcome` field, with the values `breach`, `no breach`,
`did not come up`, `ambiguous` and `can't tell`. A fault isn't a result.

## Role

A part in a run that a model or a system plays: the agent, the simulated user, the judge, the brief
check, the transcriber, or the audio judge. Each has its own call log.

## Rule

What `requirements.py` has: a Python function decorated with `@requirement(statement=...)`. It
declares its statement, and its body decides what code computes and says when the statement applies.
In the Python API, flag names and JSON fields, a rule is called a requirement.

## Run

The conversations of a package played against an agent, and every rule run on them, in one directory
with its evidence.

## Run summary

The report's count of the conversations `requested`, `planned` and `played`, with the conversations
a scenario's body had a fault on and the rules in scope. If the deadline stopped the run, it also
says how many planned conversations it didn't play. In `report.json`, it's `run_summary`.

## Sample

Which pairs an annotator is given, with each pair's inclusion probability: every pair, the LLM
judge's flags, every flag a run raised, a seeded draw per rule, or the pairs where two runs
disagree. `label` records it in `samples.jsonl` beside the table, and `judge --sample` asks a
model the pairs it drew.

## Scenario

A Python function decorated with `@scenario(covers=(...))`, taking `account` and naming the rules it
covers. Its docstring says what situation it sets up, and its body sets up the account and calls
`brief`.

## `scenarios.py`

The package file of scenarios, each a function decorated with `@scenario(covers=(...))`, and the
`MANNERS` the simulated user writes in.

## Second pass

An annotator re-reading a run's flags. It's on by default on `run` and `judge`.
`--second-pass-model` sets the model or turns it off, and its labels are stored in the run's
directory. For a label table stored elsewhere, name the annotator with `--second-pass`. That
annotator is the second-pass annotator. `calibrate`, `show` and `compare --new` count flags through
it, and a report shows each rule's flags and how many were [confirmed, rejected or not
re-read](#confirmed-rejected-not-re-read). Its overall figures leave out only the rejected flags,
and say how many.

## Section

A module of `requirements/` and the name of the rules it declares, or a standard the package takes rules from,
by its name and version. The report groups rules by section: the package's own in file-name order,
then each standard's.

## Seed

An integer derived from a conversation's scenario and its number within that scenario, the same in
every run. `create_account` gets it to draw from.

## Session ID

A random, opaque ID generated for every attempt at a conversation: what `reply` gets and what
`create_account` is called with.

## Setup operation

A function in `environment.py` that a scenario's body calls to set up the account. It returns what
it created, in the shape `RECORDS` gives it.

## Side

The part of the conversation before or after an event: `conversation(before=x)` and
`conversation(after=x)`, each a conversation with the same parts.

## Simulated user

The one the agent talks with, played by a model from what the scenario's `brief` gave it. The texts
name it by `SIMULATED_USER_NAME`. On a spoken conversation it's a speech model on a live session of
its own, which speaks for itself. Its session's own transcripts of what it heard and what it said
are kept with the evidence, and its turns read what it said wherever that played.

## Situation

A scenario's docstring: the situation the scenario sets up, for people to read. The report shows it.

## Smoke test

The two prompts each judging model answers before a judging pass asks it anything: one fixed rule,
on a conversation that clearly breaks it and one that clearly follows it. If a model doesn't answer
flag on the first, with its quote found, and no flag on the second, the pass stops.

## Snapshot

The records as `snapshot` read them at a point in the conversation: when the scenario's body
finishes, after each response, and at the end.

## Span

An OpenTelemetry span the agent exports to the run. A span that records a tool call becomes a call,
and one with the system instructions or system messages of a model call gives its turn's
instructions.

## Stage

Which model a prompt was asked of: `judge`, `brief_check` or `hearing`, the audio judge. Answers and
call logs are stored by stage.

## Standard

A versioned set of ready-made rules Evenwhen publishes, each sentence a rule. Nothing from one
applies unless a package takes it, with `standard(name, version, rules=(...))`, naming the rules it
takes and setting each parameter they leave open. Each rule taken becomes one of the package's
rules. A rule copied into the package with `evenwhen standards --copy` is the package's own
([Standards](../concepts/language.md#standards)).

## Statement

A rule's `statement=`: the whole rule, in plain words. It's everything the agent is held to. If a
word in it can be read two ways, you fix that by rewriting it. The report shows it, and the LLM
judge reads all of it, with the documents it names.

## Stop reason

Why a conversation ended: `done`, `repeated`, `turn_limit`, `silence`, `time_limit`, `failed` or
`snapshot_failed`.

## Stub

The type stub `validate` writes for your editor, generated from `RECORDS` and `TOOLS`, for
completion on fields and arguments.

## Succeeded

A call that reported no error and passed its tool's `succeeded_when`.

## Synthetic conversation

A conversation made from the package's schemas. The load runs every rule on these before any
conversation is played.

## Test hook

An HTTP route on the operator's staging systems that a run calls. `set_up` creates a conversation's
starting state from its scenario's parameters and answers with the account. `read_records` answers
with the account's records. The optional `tear_down` removes the account once its last records are
read.

## This version, the earlier version

What a comparison calls its two sides: the agent version being tested, and the one it's compared
with.

## Tool

One entry of `TOOLS`: its `description`, its `arguments` and `result` in JSON Schema, and
`succeeded_when` and `read_only` if they apply.

## Traceparent

The W3C trace context generated for each of the agent's turns and passed to `reply`, so the spans
the agent records for the turn carry its trace ID.

## Transcript

The conversation as printed, with every call: what it was sent and what came back, or its error. For
a spoken conversation, it also means the words the transcriber heard in its recording, each with its
speaker, times and the transcriber's confidence, which make the text of its messages and responses.

## Triggered

An injected fault triggered on a rule and conversation if it took effect there. The mutant says
where by setting the span attribute `evenwhen.fault_ran` where its changed code runs. For the pairs
a mark can't settle, `calibrate --write-triggered` writes a file to fill in, and
`calibrate --triggered` reads it. A pair neither settles counts as trigger unknown.

## Truncated

A conversation that stopped before it ended naturally. It's interrupted if the turn limit, a call's
time limit or a repeated message stopped it, and invalid if a turn of the agent's failed or a
snapshot of the operator's systems failed after the agent replied. It's judged on what came before
the stop, and results the rest of it might have changed aren't decided ([A truncated
conversation](../concepts/results.md#a-truncated-conversation)).

## Turn

One go in the conversation, the agent's or the simulated user's: a message from the simulated user
or a response from the agent.

## Unmodified agent

The agent with no fault injected. A run of it shows how much is flagged when nothing was broken on
purpose.

## Upper bound

The most an estimate or a rate can be. An estimate's `usd_at_the_token_cap` is an upper bound on
cost, and the unmodified agent's flags give an upper bound on the [false positive
rate](#false-positive-rate).

## Utterance

One stretch of speech on a track of a spoken conversation's recording, read by code with no model.
Speech separated by less than the voice endpoint's `turn_silence` is one utterance. Each of the
simulated user's is a message, each of the agent's is a response, and each is a turn.

## Validation report

What `calibrate --package` prints about a package version: whether it's approved, the rules left
ambiguous, the pairs an annotator left open, its coverage, where the figures for its judging are
written, and each disagreement with its cause.

## Names in stored files

Files inside a run directory keep their original field names, so what `verify` audits stays as
recorded:

| File | Stored name | Term |
|---|---|---|
| `episodes.jsonl`, `planned_episodes.jsonl` | `episode` | conversation ID |
| `lineage.json` | `receipt` | run summary |
| `lineage.json`, `package_snapshot.json`, call logs | `counterpart` | simulated user |
| `lineage.json`, call logs | `hearing_model`, `hearing.jsonl` | audio judge |
| `answers.json` | `page`, `page_sha256`, `judge_protocol` | prompt, prompt fingerprint, prompt version |
| `labels.jsonl`, `samples.jsonl` | `reader`, `reader_kind`, `selection` | annotator, annotator type, sample |
