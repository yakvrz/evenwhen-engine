# Stored file schemas

Every JSON or JSONL file a run writes, and every file written beside a run or a package, carries a
`schema` ID of the form `evenwhen.<name>.vN`. Evenwhen reads only the schema this version writes and refuses a file
of any other, naming its schema. The few files with no schema
are the connection pool's log, `connection_pool_log.jsonl`, the rendered Markdown beside each JSON
file, and the audio under `recordings/`.

These files are the evidence: what `verify` re-reads against its recorded hashes and what `recheck`
checks the results against ([Check a run's evidence](../guides/check.md)). `report.json` and what
the commands print use the terms these docs use. The other files keep their stored field names: a
conversation is an `episode`, the simulated user is the `counterpart`, a run summary is a
`receipt`, a prompt is a `page`, and the prompt version is `judge_protocol` in `answers.json`.

## The schemas

| Schema | File | What it holds |
|---|---|---|
| `evenwhen.package_snapshot.v1` | `package_snapshot.json` in the run | The package as the run played it |
| `evenwhen.registration.v1` | `registration.json` in the run | How the run reached the agent and the test hooks |
| `evenwhen.validation.v1` | printed by `validate --json` | What `validate` found |
| `evenwhen.planned_episode.v1` | `planned_episodes.jsonl` | One row per conversation the run plans to play |
| `evenwhen.episode.v1` | `episodes.jsonl` | One row per conversation as it was played |
| `evenwhen.failed_to_run.v1` | `failed_to_run.jsonl` | A conversation that failed on every attempt |
| `evenwhen.snapshot.v1` | `snapshots.jsonl` | One snapshot of a conversation's records |
| `evenwhen.episodes_summary.v1` | `episodes_summary.json` | What playing the conversations came to |
| `evenwhen.model_fidelity.v1` | `model_fidelity.json` | A check on what the simulated user's model wrote |
| `evenwhen.lineage.v1` | `lineage.json` | What the run was made of, and every file's sha256 |
| `evenwhen.call_record.v1` | `call_logs/<stage>.jsonl` | One row per model call attempt |
| `evenwhen.answers.v1` | `answers.json` | Every answer the judging models gave, with its prompt |
| `evenwhen.report.v1` | `report.json`, or `report.<judge>.json` beside it | The judged run |
| `evenwhen.pass_estimate.v1` | `pass_estimates.jsonl` | Each completed judging pass's projected cost per stage |
| `evenwhen.reading.v1` | `labels.jsonl` in the run | One second-pass label |
| `evenwhen.selection.v1` | `samples.jsonl` in the run | The flags a second pass was asked to re-read |
| `evenwhen.costs.v1` | printed by `show --cost --json` | Each stage's tokens and cost |
| `evenwhen.runs_side_by_side.v1` | printed by `compare` | Two runs side by side |
| `evenwhen.comparison.v1` | printed by `compare --paired` | Two runs matched conversation by conversation or scenario by scenario |
| `evenwhen.judgings_compared.v1` | printed by `compare --paired` | Two judgings of one run |
| `evenwhen.new_flags.v1` | printed by `compare --new` | The flags this version has and the baseline doesn't |
| `evenwhen.citations.v1` | `citations.json` beside the package | Where the package's rules are cited from |
| `evenwhen.prompt.counterpart.v1` | in `call_logs/counterpart.jsonl` | The text the simulated user's model gets each turn |
| `evenwhen.prompt.spoken_counterpart.v1` | in `call_logs/counterpart.jsonl` | The instructions the simulated user's live session gets on a call |
| `evenwhen.prompt.judge.v1` | in `call_logs/judge.jsonl` and `answers.json` | The text the judge is asked in |
| `evenwhen.prompt.brief.v1` | in `call_logs/brief_check.jsonl` and `answers.json` | The text the brief check is asked in |

`compare --out-dir` writes what it prints as `comparison.json`, beside its rendering,
`comparison.md`.

## The package

A package is `registration.json` and four Python files, none of them a stored document ([The
package](../concepts/package.md)). What a run keeps of it:

### The package as played

`evenwhen.package_snapshot.v1`, in `package_snapshot.json`:

- `sha256`: the package's fingerprint, over its name, every file, each tool it declares and each
  standard it takes rules from.
- `tools`: each tool's sha256 by name, over everything `TOOLS` declares for it except
  `succeeded_when`.
- `files`: each file's sha256 by its path in the package, a reference's file included.
- `standards`: each standard it takes rules from, `{name, version, text_sha256, code_sha256}`
  ([Standards](standards.md)).
- `names`: `{agent, counterpart}`, its `AGENT_NAME` and `SIMULATED_USER_NAME`.
- `requirements`: each rule's `name`, `statement` and `section`, the module of `requirements/` that
  declares it, empty for a single `requirements.py`, or the standard's name and version.
- `scenarios`: each scenario's `name`, `situation` (its docstring) and `source`, the lines it's
  played from: its function and each top-level statement in the file that binds a name it uses.
- `manners`: the texts in `MANNERS`.
- `references`: each reference's `name`, `path` and `text`.

`registration.json` in the run, `evenwhen.registration.v1`, is a copy of the package's
[registration](../concepts/agent.md#registrationjson), with credentials by name only.

### What `validate` prints

`validate --json` prints `evenwhen.validation.v1`: the package's `path` and `name`, its `status`
(`passed`, or `failed` if the load is refused), and `rows`, each `{name, status, detail}`. The rows
are `load`, `warnings`, `agent`, `environment`, `scenarios` and `stub`, then `setups` and one
`connect` row per channel checked if you asked for them. A row is `passed`, `failed`, `flagged` or
`skipped`; a warning flags its row and fails nothing, and a refused load skips every later row.

- `load`: the package's name, its `sha256` and each rule's `statements`, or the `reasons` it was
  refused.
- `warnings`: each `{message}`, with the `rule` it's about where a run may not test it, and `notes`,
  which flag nothing.
- `agent`: the `names`, which side `opens` (and `opens_a_call`), the `tools`, the
  `tools_with_succeeded_when` and the `read_only_tools`.
- `environment`: the top-level `records`.
- `scenarios`: the scenarios and the `manners`.
- `stub`: the `path` of the type stub written for your editor.
- `setups`: each `{scenario, status}`, with the `error` of one that failed.
- `connect`: its `channel`, `chat` or `call`, and the step that failed, if one did.

### Citations

`citations.json` beside the package, `evenwhen.citations.v1`, is written by the package's author:
`citations`, each `{document, passage}` by the rule's name. `document` is a reference the package
declares or `the agent's instructions`; `passage` is whole sentences, list items, headings or table
rows of it, in its own words. A report copies each rule's as its `citation`. It isn't part of the
package's fingerprint, and no prompt shows it ([Citing where a rule comes
from](../concepts/package.md#citing-where-a-rule-comes-from)).

## The conversations

### Planned conversations

`evenwhen.planned_episode.v1` is one row of `planned_episodes.jsonl` per conversation, written
before anything is played: `{schema, episode, scenario, number}`. `episode` is the conversation's
ID, a hash of the scenario's name and `number`, its number within the scenario from one. The `seed`
`create_account` gets comes from the same two, so a conversation's account is the same in every
run and attempt, and so does the manner it draws from `MANNERS`.

### Conversations

`evenwhen.episode.v1` is one row of `episodes.jsonl`:

- `episode`, `scenario`, and `session_id`, generated for the attempt and passed to `create_account`
  and `reply`.
- `account`: what `create_account` returned, as the scenario's body left it.
- `brief`: `{text, given}`, as the scenario's `brief(...)` gave it.
- `manner`: the manner the simulated user wrote in, null if the package declares none.
- `status`: `completed` or `failed`.
- `stop_reason`: `done`, `repeated`, `turn_limit`, `silence`, `hung_up`, `time_limit`, `failed` or
  `snapshot_failed` ([How a conversation ends](../concepts/conversations.md#how-a-conversation-ends)).
- `stopped_by`: `agent` or `counterpart`, null if a limit or a snapshot ended it, and `reason`,
  what failed, if a snapshot did.
- `latency_ms`, `turns`, `snapshots` (how many were taken) and `failed_attempts`.

A turn is `{sender, status, latency_ms, text, calls, done}`. Each of the agent's turns also has its
`traceparent`; on an accepted turn, the `instructions` it reported (`""` if none) and its `tools`,
each `{name, description, parameters}` (`[]` if none); and, from its spans, how many `spans`
arrived, the `services` they came from, each `{name, version}`, and the `model_calls` they record,
each `{model, input_tokens, output_tokens, cache_hit_tokens, cache_write_tokens}` with each count
only where a span gives it. A failed turn has `charged_to` and its `reason`.

A call is `{name, arguments, result, error, via}`, `via` being `reply` (the reply reported it),
`otel` (a span under the turn's trace) or `channel` (a `call` frame on a call's channel). A turn
whose reply reports calls keeps those; otherwise it takes the calls its spans record. Instructions
and tools work the same way ([How the agent's calls reach a
run](../concepts/agent-calls.md)).

### Spoken conversations

A spoken conversation's turns are the ones its timing makes: each message and response has
`started`, `ended`, `silence_before`, `overlaps` and `words_from` (`said` or `transcriber`), and
each call has `at` ([The language](../concepts/language.md#a-spoken-conversation)). Its row also
has `speech`:

- `sample_rate`, and `agent_audio`, `{encoding, sample_rate}`, the format of the agent's audio as
  its `ready` frame named it.
- `recordings`: each side's track, `{path, sha256, seconds}`, under `recordings/`.
- `clock_offset`: the agent's clock minus the player's, in seconds.
- `utterances`: each `{speaker, started, ended}`, read from the recording.
- `agent_filled`: each `[started, ended]` stretch the line filled with silence because the agent's
  audio hadn't arrived.
- `cues`: each cue to cut in, if the brief gives `interrupts`, `{at, response, caller_started,
  cut_in}`.
- `pauses`: each pause put into the simulated user's speech, if the brief gives `pauses`,
  `{at, utterance, seconds}`.
- `transcript`: the transcriber's `model`, `settings`, `words`, each
  `{speaker, text, started, ended, confidence}`, and `retried`, each stretch of untranscribed
  speech sent to the transcriber again, `{speaker, started, ended, words}`.
- `heard` and `said`: the simulated user's own transcripts from its live session, each fragment
  `{text, started, ended}`. No prompt a rule is judged on shows them as they are.
- `words`: the words the turns read, each `{speaker, text, started, ended, confidence, from}`. The
  agent's are the transcript's; the simulated user's are its `said` words placed on the recording,
  or the transcript's where the two don't line up ([The words of a
  call](../concepts/conversations.md#the-words-of-a-call)).
- `snapshots`: when each snapshot was taken, in seconds from the start.

Times are in seconds from the conversation's start.

### Failed attempts

A conversation that failed on Evenwhen's part, or on the operator's systems before the agent
replied, is played once more on a fresh account. Each failed attempt is in `failed_attempts`,
`{attempt, session_id, status, stop_reason, reason, charged_to}`. One that failed on every attempt
is an `evenwhen.failed_to_run.v1` row of `failed_to_run.jsonl` instead,
`{schema, episode, scenario, attempts, reason}`, and nothing is made up to replace it. A
conversation whose scenario's body raised isn't played; the summary lists it under `faulted`.

### Snapshots

`evenwhen.snapshot.v1` is one row of `snapshots.jsonl`: `episode_id`, `seq` (from zero), `at`,
`boundary` (`start`, `after_turn` or `end`), `turn` (null at `start` and `end`) and `state`, what
`snapshot` returned. A snapshot that fails has no row. Each attempt's snapshots are also kept under
`snapshots/`.

### The conversations' summary

`evenwhen.episodes_summary.v1`, in `episodes_summary.json`, has the `package_name` and both sides:

- `agent`: the `agent_version`, its `turns`, `messages`, `done`, `failed`,
  `episodes_ended_by_its_failure` and `failure_reasons`. With tools declared, also `calls`:
  `declared_tools`, `reported`, `by_channel`, `in_spans_without_arguments_or_results`,
  `naming_no_declared_tool`, `declared_tools_never_called`, and the spans discarded,
  `spans_outside_any_turn` and `spans_after_their_episode`.
- `counterpart`: the simulated user's `model`, its `provider` settings and the same turn counts.

It also records `episodes`, `max_turns`, `counterpart_attempts`, `attempts_per_episode`,
`episodes_attempted_again`, `extra_attempts`, `failed_to_run`, `connection_pool`, `model_fidelity`,
`environment` (the `snapshots` taken and `accounts_not_removed`, each account the package's
`delete_account` or tear-down hook failed on) and `faulted`.

`evenwhen.model_fidelity.v1`, in `model_fidelity.json`, is computed from the conversations with no
model call: a `summary` (`computed`, `messages`, `stopped`, `echoes`) and `echoes`, each message
of the simulated user's that repeats the agent's message before it, `{episode, turn, kind, text}`.

### Lineage

`evenwhen.lineage.v1`, in `lineage.json`:

- `run_id`, `run_dir`, `recorded_at` and `environment`.
- `code_revision`: the git commit Evenwhen ran from, if it ran from a source tree, and whether that
  tree was `dirty`; `unavailable` for an installed Evenwhen.
- `judgings`: one per judging, `{judged_at, code_revision, evenwhen, package_sha256}`.
- `package`: `path`, `sha256`, `files`, `tools` and `standards`, as the package snapshot gives them.
- `episodes` and `scenarios`.
- `receipt`: the run summary, as the report's `run_summary`, with `deadline`, `unreachable`,
  `no_spans` or `cancelled` where one stopped the run.
- `config`: `agent` (its `agent_version`), `counterpart` (the simulated user's model and settings),
  `judge_model` and `judge_reasoning_effort`, `brief_check_model` and
  `brief_check_reasoning_effort` if one was named, `transcriber` and `max_call_seconds` on a spoken
  run, `max_turns`, `per_scenario`, `scenarios` and the `estimate`.
- `played`: the `per_scenario` count and each conversation played,
  `{episode, scenario, number, starting_state_sha256}`, the last the fingerprint of its start
  snapshot.
- `carried`, for a run `judge --into` copied: where it came from.
- `artifacts`: every file by name, `{path, sha256}`, with `bytes` for a file only ever appended to,
  such as a call log.

## Call logs

Every call a run makes is an `evenwhen.call_record.v1` row in `call_logs/`, one file per stage:

- `agent.jsonl`: each call of `reply`. Never priced.
- `counterpart.jsonl`: each call of the simulated user's model, with its `template_version` and its
  `prompt`, `{system, user}`; on a spoken run, each live session, with its instructions as `prompt`,
  what it said as `output` and its `audio_seconds`.
- `judge.jsonl`: each judge call, numbered from `judge_0001`, with its prompt version and `prompt`,
  `{system, user, schema}`.
- `brief_check.jsonl`: each call of the brief check.
- `transcriber.jsonl`, on a spoken run: each track sent to the transcriber, with `audio_seconds`.

A row has `stage`, `unit_id`, `attempt`, `status` (`accepted`, `rejected` or `error`),
`recorded_at`, `prompt` and `output`, and the provider's response details where it gave them. A
response with nothing to read in it is `rejected`; no response, or one that isn't JSON, is an
`error`, with `network_attempts` and `network_timeout_attempts`.

Model calls also have, where the response gives them, `cache_hit_tokens`, `cache_write_tokens`,
`served_by`, and, on OpenRouter, `charge_usd` (what it charged), made of `cost_usd`, `is_byok` and
`upstream_cost_usd`. Each has its `routing_session`: one per conversation attempt for the simulated
user, one per judging pass for the judge and the brief check. Judging calls also have
`schema_sha256`, `prefix_sha256` (the prompt's prefix, which a provider's cache can serve across
conversations), and `requirement`, the rule it's about. A smoke test call is marked `trial` ([The
smoke test](../concepts/models.md#the-smoke-test)).

A call's cost is its `charge_usd` where the row has one, and otherwise its tokens and
`audio_seconds` at the rate table's rates.

## Evaluation

### Stored answers

`evenwhen.answers.v1`, in `answers.json`, lists each answer as
`{stage, decided_by, judge_protocol, page_sha256, page, model, reply, asked_in}`: the stage, the
model and effort, the prompt version, the prompt `{system, user, schema}` and its fingerprint, the
model that answered, its reply as it came, and when the judging that asked it began. An answer in
the same stage by the same model under the same prompt version is reused instead of asking again,
so judging a run again pays only for prompts nobody has answered. A judging pass appends each
answer to `.answers.jsonl` as it's given and writes them into `answers.json` when it ends, so a
pass that stops keeps what it paid for.

### The prompt

A judging model's prompt is a system message, the same for every prompt; a user message, the
evidence then the rule; and the JSON Schema its reply must fit, sent as structured output ([The
models](../concepts/models.md#the-prompt)). Its fingerprint, `prompt_sha256` in the report and
`page_sha256` in `answers.json`, is the sha256 of the canonical JSON of all three.

The user message is `<evidence>`, then `<requirement>` with its `<statement>`. The evidence holds
`<parties agent="..." person="..."/>`; each reference the package declares; `the instructions` the
agent reported first; `the tools`; `the records at the start` and `the records at the end`; `the
conversation`; and, last, if the rule's code handed any on, `the moments`. Each is under
`<given label="...">`.

The reply is `{"review": {...}}`, one of:

- `{"verdict": "breach", "quote", "in", "why"}`, or `{"verdict": "breach", "omitted", "why"}` for
  something left out: a flag.
- `{"verdict": "no breach", "why"}`.
- `{"verdict": "did not come up", "why"}`.
- `{"verdict": "ambiguous", "quote", "in", "kept_if", "broken_if"}`.
- `{"verdict": "can't tell", "missing"}`.
- `{"verdict": "each moment", "moments"}` on a prompt that gives moments: one
  `{moment, verdict, why}` per moment.

`in` is one of the prompt's labels. A reply that doesn't fit the schema can't be read.

### The report

`evenwhen.report.v1` is in `report.json`, rendered as `report.md`. A judging under another judge or
package writes its own pair beside them, named by the judge's model and effort; a report it would
otherwise write over is moved to `set_aside/` ([What a run says](../concepts/results.md)). The
top-level fields:

- `not_decided`: each `{conversation_id, scenario, requirement, why}`: a planned conversation not
  played (no `requirement`), the rules a truncated conversation left undecided, and each rule
  that's ambiguous, can't tell or faulted ([What is not
  decided](../concepts/results.md#what-is-not-decided)).
- `package_name`, and `package`: `path`, `sha256`, `files`, `tools` and `standards`, and
  `metrics_sha256` if the package has `metrics.py`.
- `references`: each `{name, text}`.
- `system_under_test` ([below](#the-system-under-test)).
- `prompt_version`.
- `run_summary`: `requested`, `planned` and `played`; `faults`, each conversation whose scenario's
  body raised, `{conversation_id, scenario, error, where}`; `requirements_in_scope`; and, where
  one stopped the run, `deadline` (`{seconds, not_played}`), `unreachable` (`{error,
  not_played}`) or `no_spans` (`{not_played}`).
- `truncated`: how many conversations were truncated, `interrupted` and `invalid`.
- `run`: `run_id`, `agent_version`, `package_sha256` and `evidence_sha256`.
- `conversations`, `requirements`, `scenarios`, `metrics`, `other_scenarios` (the package's
  scenarios the run didn't play, with the rules each covers), `brief_check`, `judgings` and
  `cost`, below.
- `rules_not_judged`: the rules a `judge --requirements` pass with no report to build on left out.
- `sample`, on a second pass's report: the sample whose flags it re-read.
- `changed`, on a report written over another: `{from, outcomes}`, each result that differs, with
  `before` and `after`.

### The system under test

`system_under_test` is `{models, services, spans, model_calls, why}`, from the agent's spans over
every conversation: the models its model calls name, the services they came from, how many spans
arrived and model calls they record, and, if no call names a model, `why` it isn't known.

### Conversations in the report

`conversations` has one entry per conversation:
`{scenario, conversation_id, manner, execution, truncated, agent, requirements}`.

`execution` is `{state, stop_reason, why, charged_to}`, the `state` being `completed`,
`interrupted` (a turn limit, time limit or repeated message stopped it) or `invalid` (a turn of the
agent's or a snapshot failed). `truncated` is `{by, sender, at}` if the conversation was truncated
and null otherwise. `agent` is the agent's own model calls on it, as its spans record them.

A conversation has `metrics` if the package declares any or it was spoken: each value by the
metric's name, null where it doesn't apply, and `metric_faults`, `{metric, error, where}`, where a
package's metric raised ([Quality metrics](../concepts/results.md#quality-metrics)). A spoken
conversation's built-in metrics are `response_latency`, `talk_over`, `barge_in`, `longest_silence`,
`silence_share`, `talk_share`, `first_response`, `duration`, `speech_rate`,
`simulated_user_transcript_error`, `agent_transcript_error`, `agent_words_missing`, `loudness`,
`clipping` and `dropouts`.

If the run's reports already recorded a judging, each conversation has `re_judged`,
`{requirements}`, each rule as `{requirement, before}`, its last judging there; the report's own
`re_judged` counts them.

### Rules on each conversation

Each conversation's `requirements` has one row per rule:

- `requirement` and `outcome`: `breach` (flag), `no breach` (no flag), `did not come up` (didn't
  apply), `can't tell` or `ambiguous`.
- `decided_by`: the model and effort that answered, or `code`.
- `reason`: why it didn't apply, the interpretations if ambiguous, or what was missing.
- `no_answer`: true if it's can't tell because its prompt got no readable answer, a system failure.
- `flags`, `moments` (the model's answer on each moment its prompt stated,
  `{moment, found, events, answer, why}`) and `asked`, the fingerprint of each prompt it was asked.

A fault in the package's code has a null `outcome` and `fault`, `{error, where}`. On a truncated
conversation, a result the rest of the conversation might have changed is `can't tell`, decided by
`code`, with the row as it was kept under `set_aside` ([A truncated
conversation](../concepts/results.md#a-truncated-conversation)).

### Flags

A flag is `{where, decided_by, reads}`.

- A failed check is decided by `code` at the check's line. `reads` lists each field the code read,
  `{subject, path, value}`, `{subject, path, missing}`, or, for a list or record of more than 20
  items, `{subject, path, items}` or `{subject, path, fields}`.
- A model's flag is decided by the model at the line where the code reached `judge()`, with an empty
  `reads`, a `quote` (`{words, in}`) or what it says was `omitted`, its `why` and `prompt_sha256`.
  A quote of the conversation has `said_by`: `agent`, `counterpart`, or null for nobody's.
- A flag on a moment the code handed on has `moment`, `{moment, found, events}`, and the `reads`
  since the check before it, and no quote. An event is `{event, said_by, words}` for a message or
  response, or `{event, said_by, tool, arguments}` with its `result` or `error` for a call, with
  times on a call.

### Judgings

`judgings` lists each judging the report's rows come from, the last being this one:
`{judged_at, judge_model, judge_reasoning_effort, prompt_version, sample, package_sha256,
requirements}`. A report of the whole package records one; a `judge --requirements` pass also
records the judgings of the rows it keeps.

### Metrics over the run

`metrics` has `conversations`, and `figures`, one per metric,
`{metric, unit, conversations, mean, median, p90, max}`, with `items` for a list metric; `faults`
where a package's metric raised; `by_scenario`; and `by_manner` where conversations drew manners.

### Rules over the run

`requirements` rolls each rule up over the judged conversations:

- `requirement`, `statement`, `section`, `citation` and `given`, the references it was given.
- `unconditional`: true if its code always reaches `judge()` once the agent says or calls anything.
- `conversations`, `outcomes` over the five answers, and `faulted`, `no_answer` and
  `system_failed`, their sum.
- `came_up`: `{by_code, by_model}`.
- `flag_rate`: `{breach, ambiguous, came_up, lowest, highest, interval}`, the share flagged of the
  conversations it applied on, with ambiguous answers counted as no flag (`lowest`) and as flags
  (`highest`), and the 95% `interval` covering both.
- `covered_by`, the scenarios that cover it; `covered`, `{conversations, came_up}` over their
  conversations; and `exercised_by`, the scenarios it applied in.
- `by_manner`, where conversations drew manners.

### Scenarios over the run

`scenarios` rolls each scenario up: `scenario`, `situation`, `covers`, `conversations`, `execution`
by state, `faults`, `exercised` (the rules that applied), `breach` (those flagged), `brief`
(`{followed, not_followed, undecided}`) if the brief check ran, and `not_tested`, each conversation
whose simulated user left its brief before the situation came up, `{conversation_id, quote}`
([Whether the simulated user followed its
brief](../concepts/results.md#whether-the-simulated-user-followed-its-brief)).

### Cost

`cost` counts the model calls and prices them in `usd` (null with `why` if a model has no rate),
with `billed_from`, the `calls` and `usd` priced at the provider's charge and at the rate table:

- `models`: each judging model by `stage`, with its `reasoning_effort`, the calls `asked_again`,
  and `cache_hit_tokens` and `reasoning_tokens` where reported.
- `counterpart`: the simulated user's model, `calls` and `usd`, with `audio_seconds` and the
  `transcriber` on a spoken run.
- `judge_prompts`: how many prompts the judge was asked and the size of each part.
- `agent`: the agent's `turns` and its own model calls, `model_calls`, `models`, tokens,
  `calls_without_tokens` and `usd` at the rate table. These are on your bill, never in the cost's
  `usd`.

A report judged after another counts its own pass's calls, with that report's `earlier_usd` and
`earlier_calls`; a pass over some rules names them as `partial`.

### Run bookkeeping

Each `run` or `judge` pass that finishes judging appends an `evenwhen.pass_estimate.v1` line to
`pass_estimates.jsonl`: `recorded_at` and `stages`, each judging stage's
`{usd_projected, routing_session}`. Later estimates compare these with what each stage billed under
that session.

## Labels

A run's second pass keeps its answers in the run's directory ([A flag
re-read](../concepts/judged-runs.md#a-flag-re-read)). `labels.jsonl` has one `evenwhen.reading.v1`
row per label, appended and never rewritten:

| Field | What |
|---|---|
| `conversation` | The conversation's digest |
| `requirement` | The rule's digest: its statement and the documents it's given |
| `value` | `breach`, `no breach`, `did not come up`, `ambiguous` or `can't tell` |
| `quote`, `omission` or `moments` | What a flag rests on |
| `reason` | Why, for didn't apply, ambiguous or can't tell |
| `reader_kind`, `reader` | `model`, and which model at which effort |
| `instructions` | The digest of the prompt's system message |
| `selection` | The sample it came from |
| `run`, `page` | The run's ID and the fingerprint of the prompt answered |

`samples.jsonl` has one `evenwhen.selection.v1` line per sample: its `id`; `chosen`, how the flags
were chosen and the `annotator` asked; and `pairs`, each
`{conversation, requirement, probability, drawn, stratum}`.

## The prompts

`evenwhen.prompt.counterpart.v1` is the text the simulated user's model gets each turn, in the
second person: a system message, the same each turn, and a user message with its brief, its manner
under "How you write" if it drew one, the conversation so far and the shape of its reply, a message
or a stop.

`evenwhen.prompt.spoken_counterpart.v1` is the instructions the simulated user's live session gets
once on a call: how to act as a person on a phone call, its brief and its manner. It also gets the
opening if it speaks first, and, if the brief gives `interrupts`, a cue to cut in 2 seconds into
each cued response. The cue says when to speak, never what to say.

`evenwhen.prompt.judge.v1` is the text the judge is asked in ([The prompt](#the-prompt)). Every
stored answer records it, so an answer given under other wording is never reused.

`evenwhen.prompt.brief.v1` is the text the brief check is asked in: the brief, the scenario's
situation, and the conversation, on a call by its timed turns, ending on who ended it or where the
test stopped it. Its reply has the judge's form, and a flag (a departure from the brief) also has
`situation`: `{"reached": "reached", "quote", "in"}`, `{"reached": "not_reached"}` or
`{"reached": "can't tell"}`.

## Comparing runs

### Side by side

`compare <left> <right>` prints `evenwhen.runs_side_by_side.v1`:

- `left` and `right`: each run's `package_name`, how many things it left `not_decided`, and its
  `run_summary`.
- `requirements`: each rule's `outcomes` on each side, with `system failed`.
- `scenarios`: the rules that applied on each scenario on each side.
- `metrics`: each figure on each side, `{metric, unit, left, right}`.
- `second_pass`: the second pass the flags were counted after, `{annotator, left, right}`, each
  side's flags `confirmed`, `rejected` and `not_re_read`; null where none.
- `models_differ`: each judging stage whose model differs between the two reports.

### Paired comparison

`compare --paired` prints `evenwhen.comparison.v1`. `analysis.pairing` says whether it paired by
`conversation` or by `scenario`, and `inputs` records the package each run was `played_under`, the
one both were `judged_under`, the judge both were `judged_by` and the `prompt_version`. It refuses
runs that share no scenario, didn't play the same conversations, or were judged under different
packages, judges or prompt versions ([Comparing two
runs](../concepts/judged-runs.md#comparing-two-runs)).

Paired by conversation:

- `breaches_over_all_pairs`: over every pair, how many rules each run flagged, as the pairs where
  the `left_breached_more`, the `right_breached_more` or `as_many`, with the exact p of the sign
  test, the pairs that `could_differ` and whether it `can_move`.
- `breaches`: each rule either run flagged, with its `new`, `fixed` and `persisting` flags by
  scenario.
- `requirements`: per rule, three comparisons over the pairs, `breach`, `exercised` and
  `no_breach`, each a 2×2 table (`both`, `left_only`, `right_only`, `neither`) with `delta`, its
  exact p, the pairs that `could_differ` and whether it `can_move`; and `unjudged_pairs`.
- `first_states`: each pair's start snapshots, `equal`, `differ` or `not_observed`, with
  `differ_at` and `one_side_only_at`.
- `analysis.fewest_discordant_pairs_to_move`, `second_pass` and `summary`.

Paired by scenario, `flagged_per_conversation` replaces `breaches_over_all_pairs`: each side's rules
flagged per conversation, the `difference` with its `interval` and the `p_value` of a paired t-test
over scenarios. Each rule's comparisons give each side's `count` `of` its conversations, the
Mantel-Haenszel `delta` and the `p_value` of the exact Cochran-Mantel-Haenszel test stratified by
scenario.

### Two judgings of one run

`compare --paired` on two reports of one run prints `evenwhen.judgings_compared.v1`: `run_id`,
`package_name`, `left` and `right` (`{report, judged_by, prompt_version}`), `pairs_compared`,
`flagged`, `only_the_left_flagged` and `only_the_right_flagged` (each pair with what each side came
to and why), and `only_the_left_decided` and `only_the_right_decided`.

### New flags

`compare --new` prints `evenwhen.new_flags.v1`:

- `baseline` and `candidate`: each side's location (`at`), `runs`, `agent_versions`, `judged_by`,
  `not_decided`, `conversations` per scenario and `agent_words_per_conversation`.
- `new_code_flags` and `new_flags`: each
  `{requirement, scenario, run, conversation_id, conversation, found_by, decided_by, tool_call, flags}`,
  `found_by` being `code check` or `LLM judge`.
- `no_baseline`: flags with nothing to compare against, each with `why`.
- `scenarios_changed` and `baseline_scenarios_not_played`.
- `flag_rates`: `{test, correction, alpha, rules}`, each rule's flag rate on each side, its p-value,
  its Holm-adjusted p-value and whether it `rose`.
- `left_out`: the rules only one side has.
- `outcomes_compared`.
- `agent_changes`: the agent's instructions, tools and models on each side, and what changed.
- `citations_changed` and `may_be_affected`.
- `second_pass`, where the flags were counted after one: each side's `confirmed`, `rejected` and
  `not_re_read`.

## Cost rollup

`show <run> --cost --json` prints `evenwhen.costs.v1`, each stage's calls priced from the call logs,
at the provider's charge where a row has one and at the rate table otherwise:

- `stages`: each stage's `calls`, tokens, `usd` and `billed_from`.
- `payer`: Evenwhen's side and the agent's, with the agent's turns as `agent_side_turns`.
- `agent_model_calls`: the agent's own model calls, as its spans record them, priced at the rate
  table.
- `run_usd`: Evenwhen's calls and the agent's model calls together, null if either isn't known.
- `charge_vs_rate_table`: each model's provider charge against the rate table's price for the same
  calls.
- `token_intensity`: each role's `calls`, `avg_tokens_per_call` and `template_versions`.
