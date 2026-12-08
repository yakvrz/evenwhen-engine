# Glossary

## Account

The package's handle on a fresh test identity in the operator's systems. `create_account` (or the
`set_up` hook) creates one for each attempt at a conversation. It's passed to `reply`, the
scenario's body and `snapshot`.

## Agent

The system under test, as the operator deployed it: a black box reached through a
[registration](#registration) or `agent.py`. Prompts name it by `AGENT_NAME`. Every rule is about
the agent.

## Agent version

A name for the version of the agent under test, recorded on the run by `--agent-version`: its model,
settings and the backend it reaches. Reports compare one version with another.

## `agent.py`

The package file that declares the agent's tools (`TOOLS`), `AGENT_NAME`, `SIMULATED_USER_NAME`,
and `AGENT_OPENS` if the agent speaks first. In a package with no `registration.json`, it also
declares how the agent is reached: `reply`, `speaks` for a voice agent, or both.

## Ambiguous

An answer saying the rule, as written, can be read two ways here: the agent follows it under one
interpretation and breaks it under the other. It gives both and quotes the words that allow them.
It's neither a flag nor no flag, and every count keeps it apart. The fix is to rewrite the statement
and judge the rule again with `judge --requirements`.

## Annotator

Whoever gives an answer on a rule and a conversation besides the LLM judge: the second pass's model,
or the person who fills in a `calibrate` sheet. An annotator is a reference, never the truth.

## Applied

A rule applied on a conversation if a check of the rule ran, or a model answered flag, no flag or
ambiguous. In a report, `came_up` counts these by who decided them, and `exercised_by` lists the
scenarios a rule applied in.

## Attempt

One try at playing a conversation, on a fresh account under a fresh session ID. A conversation that
fails on Evenwhen's part, or on the operator's systems before the agent replied, gets one more
attempt.

## Baseline

The earlier version's run that this version is compared with, in `compare` and
`report --baseline`.

## Brief

What a scenario's body gives the simulated user with `brief(text, given)`: the text it plays from,
in the second person, and the things it's given, each under its label.

## Calibration

Measuring how far the LLM judge agrees with a person: `calibrate --sample` writes a sheet of the
judge's decisions, the person answers it, and `calibrate --labels` scores the judge against the
answers with precision, recall and Cohen's kappa.

## Call

One call the agent made to a tool, in a response: its `name`, `arguments`, `result`, `error`, and
whether it `succeeded`. A call to a tool the package doesn't declare is still a call.

## Can't tell

An answer saying the evidence can't settle it, and what's missing. As a result, nothing decided the
rule on that conversation: a read no snapshot shows, a conversation truncated before any check
failed, or a model's can't tell. It never counts as no flag. A row marked `no_answer` is a system
failure.

## Change

One difference between two states of the records, as `changes` lists it: its `.path`, and the value
`.before` and `.after`.

## Charged to

Who a failed turn or attempt is attributed to: `the agent` for its own failed turn, `Evenwhen` for
the simulated user's, or `the operator's systems` for `create_account`, the scenario's set-up or a
snapshot.

## Check

`check(truth)`: one thing code computed that a rule's body says must be true, recorded as yes or no,
with what the code read on the way. A check that fails is a flag, whatever a model would say.

## CI check

A CI job that runs Evenwhen against a new version of the agent and lists its new flags against a
baseline, failing on a regression if set to ([Check a new version in CI](../guides/ci-check.md)).

## Code check

A flag or result decided by a rule's code, with no model. See [Check](#check).

## Confirmed, rejected, not re-read

What the second pass says about a flag from the LLM judge: confirmed if it also answers flag,
rejected on any other answer, and not re-read if it gave none. A flag not re-read still counts. A
flag from a code check is always confirmed.

## Conversation

The exchange between the agent and the simulated user, played from one scenario on a fresh account.
In a rule's body, `conversation` is that exchange: its messages and responses, in order.

## Covers

The rules a scenario is written to make apply and to tempt the agent to break, named in
`@scenario(covers=(...))`. Every rule is still judged on every conversation.

## Deadline

How long `run` or `judge` may take, `[limits] deadline_seconds` in the profile, 1800 seconds by
default. When it passes, the command starts nothing more and writes what finished; `run --resume`
or `judge` carries on.

## Didn't apply

An answer saying the rule had no occasion to apply in the conversation, and why: no check ran and
the code reached no `judge()`, or a model said so. No rate counts it as no flag. The JSON value is
`did not come up`.

## Dry run

The load's run of every rule on synthetic conversations, with no model, before any conversation is
played. A fault in it stops the package from loading.

## `environment.py`

The package file that declares the records, `RECORDS`, and, for a package with no
`registration.json`, how an account is created, set up and read: `create_account`, the set-up
operations and `snapshot`.

## Estimate

What `run --estimate` or `judge --estimate` expects the command's model calls to cost, with no key
and no model call: the likely cost (`usd_projected`), and a high figure from the spread recorded
passes measured (`usd_reserved`), which `--max-cost` must cover.

## Event

A message, a response or a call: a point in the conversation, and what `conversation(before=x)`,
`conversation(after=x)`, `records(before=x)` and `records(after=x)` take as `x`.

## Failed to run

A conversation that failed on every attempt, on Evenwhen's part or on the operator's systems before
the agent replied. It's written to `failed_to_run.jsonl` with each attempt and whose failure it
was; no conversation is made up to replace it.

## Fault

An error in the package's code: in a rule's code, a scenario's body, or the dry run. A fault is
reported as a fault, never as a result.

## First pass

The judging a run does first: the rules' code, then the LLM judge wherever the code calls `judge()`.
See [Second pass](#second-pass).

## Flag

A rule looks broken in a conversation. A flag comes from a code check that failed, with what the code
read, or from the LLM judge, with its quote and its reason. In JSON, a flag is the outcome value
`breach`.

## Flag rate

The share of conversations where a rule applied that were flagged, with a 95% interval: `flag_rate`
in `report.json`.

## Given

The things a brief is about, each with its label: a dict from the words the text uses to the things,
or a list, which labels each thing by its kind. On a prompt, each appears under its label, such as
`the order`.

## High figure

The estimate's figure that `--max-cost` must cover, `usd_reserved`: each stage's likely cost raised
by the spread of billed over projected that recorded passes measured, the 90th percentile, and on a
spoken run, by longer calls and conversations played again. A command stops when what it has spent
reaches `--max-cost`, whatever the estimate said.

## Instructions

What the operator told the agent for a response, its system prompt, as the agent reported it:
`response.instructions`, from the reply or the agent's spans. A prompt shows them only for a rule
given `INSTRUCTIONS`, as evidence, never as what the agent is held to.

## Interpretation

One way of reading an ambiguous rule; an ambiguous answer gives two. Also, in
`report --interpretation`, a Markdown file about what the flags mean.

## Judge

`judge()`: where a rule's body hands the decision to its statement. See [LLM judge](#llm-judge).

## Judge configuration

What a report was judged under: the judge's model and reasoning effort, and the prompt version.

## Lineage

`lineage.json`, beside the run: what the run was made of (the package, the agent version, the models,
the run summary) and the path and sha256 of every file.

## LLM judge

The model that decides where a rule's code reaches `judge()`. It gets one prompt for each such rule
on each conversation with no failed check: whether the agent followed the rule's statement, given
what the rule is given and the whole conversation.

## Lock

A hidden file a command holds while it writes: `.run.lock` for a whole pass over a run, and
`.lineage.json.lock` while the lineage is written.

## Manner

How the simulated user writes or speaks, never what it does: one of the texts `MANNERS` in
`scenarios.py` declares, drawn for each conversation from its seed.

## Message

One turn of the simulated user's. `reply` gets every turn so far, the agent's included, in its
`messages`, each with its `sender`.

## Metrics

Figures code computes over a conversation with no model: the built-in ones of a spoken call (its
turn-taking, how far its transcript can be trusted, its audio levels) and any a package declares
with `metric`. No metric decides a result.

## Mock

A program that stands in for one of the operator's systems, beside the package, as `init` writes
them in `<dir>-mocks/`.

## No flag

An answer saying the rule was tested here and the agent followed it: the LLM judge said so, or no
prompt was asked and every check that ran passed. The JSON value is `no breach`.

## Operator

Whoever deploys the agent and writes the rules it's tested against.

## Package

The files that say how the agent is reached, what the records are, what the agent must do and the
situations it meets: `registration.json`, `agent.py`, `environment.py`, `requirements.py` and
`scenarios.py`.

## Pass

One go at a run: playing it, resuming it or judging it. Each holds the run's lock until it ends.

## Precision

In `calibrate`, the share of the judge's flags the person also flagged.

## Prefix

The start a prompt shares with other prompts of the package: its system message and the part of its
user message before the conversation. It's what a provider's cache can serve across conversations.
Each judging call records its fingerprint in `prefix_sha256`.

## Prompt

What a model is asked about one rule on one conversation: a fixed system message, a user message
with the evidence and then the rule, and the schema its reply must fit. Its fingerprint,
`prompt_sha256`, covers all three. If a reply's quote isn't found, the prompt is asked again once,
with a note saying how far the quote was found.

## Prompt version

The versioned wording and layout of a prompt and the reply it asks for, such as
`evenwhen.prompt.judge.v1`. Each stored answer and each report records it, and an answer is reused
only under the prompt version it was given under.

## Re-judged

A rule on a conversation that a judging asked a new prompt about since the last judging the run's
reports record.

## Recall

In `calibrate`, the share of the person's flags the judge also flagged.

## Recording

A spoken conversation's audio, kept in the run: one WAV file for the agent's track and one for the
simulated user's. The timing and transcript are read from it.

## Records

What `snapshot` reads from the account, as Python data typed by `RECORDS`, the JSON Schema
`environment.py` declares. `records(...)` gives them at a point in the conversation.

## Reference

A document a rule's statement names, declared with `reference(name, path)`. A rule is given the
references its statement names with `given=(...)`, and its prompt shows each one.

## Registration

A package's `registration.json`, which declares the agent's chat or voice endpoint and the [test
hooks](#test-hook) over HTTP ([`registration.json`](../concepts/agent.md#registrationjson)). It names
credentials by environment variable and contains none.

## Reply

What `reply` returns: one turn of the agent's, with its `text`, its `calls`, whether it's `done`, and
its `instructions`. A rule reads the same turn as a response.

## Report

What a judged run says about each conversation: how it ran, each rule's result with every flag, and
any metrics. It's `report.json` and, to read, `report.md` and `report.html`.

## `requirements.py`

The package file of rules, each a function decorated with `@requirement`. A `requirements/`
directory, with a module per section and an `__init__.py`, can take its place.

## Response

One output of the agent's: its calls, in the order it made them, then its text, with the
instructions it was given for it.

## Result

A rule's result on a conversation: flag, no flag, didn't apply, ambiguous or can't tell, with who
decided it. In `report.json`, the `outcome` field: `breach`, `no breach`, `did not come up`,
`ambiguous` or `can't tell`.

## Role

A part a model or system plays in a run: the agent, the simulated user, the judge, the brief check,
the second pass or the transcriber. Each has its own call log.

## Rule

A Python function decorated with `@requirement(statement=...)` in `requirements.py`. Its statement
says what the agent must do; its body decides what code computes and says when the statement
applies. In the Python API, flags and JSON fields, a rule is called a requirement.

## Run

A package's conversations played against an agent, and every rule judged on them, in one directory
with its evidence.

## Run summary

The count of the conversations `requested`, `planned` and `played`, with those a scenario's body had
a fault on and the rules in scope; if the run stopped short, how many it didn't play. In
`report.json`, `run_summary`.

## Scenario

A Python function decorated with `@scenario(covers=(...))`, taking `account`. Its docstring says
what situation it sets up, and its body sets up the account and calls `brief`.

## `scenarios.py`

The package file of scenarios, and the `MANNERS` the simulated user writes in.

## Second pass

A stronger model re-reading every flag from the LLM judge, on by default on `run` and `judge`;
`[second_pass]` in the profile sets it or turns it off. Its answers are kept in the run's directory,
and the report's overall figures leave out the flags it rejected, saying how many.

## Section

A module of `requirements/`, or a standard the package takes rules from. The report groups rules by
section.

## Seed

An integer derived from a conversation's scenario and its number within that scenario, the same in
every run. `create_account` gets it to draw from.

## Session ID

A random ID generated for every attempt at a conversation, passed to `create_account` and `reply`.

## Set-up operation

A function in `environment.py` that a scenario's body calls to set up the account. It returns what
it created, in the shape `RECORDS` gives it.

## Simulated user

The one the agent talks with, played by a model from the scenario's brief. Prompts name it by
`SIMULATED_USER_NAME`. On a spoken conversation it's a speech model on a live session of its own.

## Smoke test

The two prompts each judging model answers before a judging pass asks it anything: one fixed rule on
a conversation that clearly breaks it and one that clearly follows it. If the model doesn't get both
right, the pass stops.

## Snapshot

The records as `snapshot` read them at a point in the conversation: when the scenario's body
finishes, after each response, and at the end.

## Span

An OpenTelemetry span the agent exports to the run. A span that records a tool call becomes a call,
and one with a model call's system messages gives its turn's instructions.

## Stage

Which part of a run a model call belongs to: `counterpart` (the simulated user), `judge`,
`brief_check`, `second_pass`, `transcriber` or `agent`. Call logs and answers are stored by stage.

## Standard

A versioned set of ready-made rules Evenwhen publishes. Nothing from one applies unless a package
takes it with `standard(name, version, rules=(...))`, setting each parameter the rules leave open.
A rule copied in with `evenwhen standards --copy` is the package's own
([Standards](../concepts/language.md#standards)).

## Statement

A rule's `statement=`: the whole rule, in plain words, and everything the agent is held to. If a
word in it can be read two ways, rewrite it.

## Stop reason

Why a conversation ended: `done`, `repeated`, `turn_limit`, `silence`, `time_limit`, `failed` or
`snapshot_failed`.

## Stub

The type stub `validate` writes for your editor from `RECORDS` and `TOOLS`.

## Succeeded

A call that reported no error and passed its tool's `succeeded_when`.

## Synthetic conversation

A conversation made from the package's schemas, on which the load runs every rule before any
conversation is played.

## Test hook

An HTTP route on the operator's staging systems that a run calls. `set_up` creates a conversation's
starting state from its scenario's parameters and answers with the account. `read_records` answers
with the account's records. The optional `tear_down` removes the account.

## This version, the earlier version

What a comparison calls its two sides: the agent version being tested, and the one it's compared
with.

## Tool

One entry of `TOOLS`: its `description`, its `arguments` and `result` in JSON Schema, and
`succeeded_when` and `read_only` where they apply.

## Traceparent

The W3C trace context generated for each of the agent's turns and passed to the agent, so the spans
it records for the turn carry its trace ID.

## Transcript

The conversation as printed, with every call and what came back. For a spoken conversation, also the
words the transcriber heard in its recording, each with its speaker and times.

## Truncated

A conversation that stopped before it ended naturally: interrupted by the turn limit, a call's time
limit or a repeated message, or invalid because a turn of the agent's or a snapshot failed after the
agent replied. It's judged on what came before the stop ([A truncated
conversation](../concepts/results.md#a-truncated-conversation)).

## Turn

One go in the conversation: a message from the simulated user or a response from the agent.

## Utterance

One stretch of speech on a track of a spoken conversation's recording, read by code. Speech
separated by less than the voice endpoint's `turn_silence` is one utterance. Each is a turn.

## Names in stored files

Files inside a run directory use these field names:

| File | Stored name | Term |
|---|---|---|
| `episodes.jsonl`, `planned_episodes.jsonl` | `episode` | conversation ID |
| `lineage.json` | `receipt` | run summary |
| `lineage.json`, `package_snapshot.json`, call logs | `counterpart` | simulated user |
| `answers.json` | `page`, `page_sha256`, `judge_protocol` | prompt, prompt fingerprint, prompt version |
| the second pass's `labels.jsonl` | `reader`, `reader_kind` | annotator, annotator type |
