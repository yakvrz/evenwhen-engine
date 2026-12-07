# Artifact schemas

Every file a run records, and every file written beside a run, a package or a budget, has a
versioned `schema` ID. There are three exceptions: the connection pool's log, a budget's ledger, and
`prompts.jsonl`, the prompts `judge --answers` leaves pending. What `reply` returns isn't a stored
file: it's a `Reply`, built by the package's own code.

Schema versions describe recorded formats, not product releases. These formats are the evidence:
what a run writes, what `verify` audits, what `recheck` reads, and what `export` writes out for
anyone to check ([Check a run's evidence](../guides/check.md)).

`report.json` and what commands print use the same terms as the rest of these docs. The other files
a run records keep their original field names, so what `verify` audits stays as recorded. If a
stored name differs from the term, this page says so.

## Authored package

A package is `registration.json` and four Python files, and none of them is a recorded document
([The package](../concepts/package.md), [The language](../concepts/language.md)):

- `registration.json`: the agent's chat endpoint and the test hooks.
- `agent.py`:
    - `TOOLS` gives each tool's `description`, its `arguments` and `result` in JSON Schema,
      `succeeded_when`, a named function of the result, if reporting no error isn't enough, and
      `read_only` on a tool that never changes the records.
    - `AGENT_NAME` and `SIMULATED_USER_NAME` are the words the texts use for the agent and the
      simulated user.
    - `AGENT_OPENS = True` if the agent speaks first. Without it, the simulated user opens.
    - In a package with no `registration.json`, `agent.py` may declare `speaks`, and
      `reply(messages, session_id, account, traceparent)` beside it, which returns one response, a
      `Reply`.
- `environment.py`:
    - `RECORDS` is the records in JSON Schema.
    - A voice agent's `environment.py` also has `create_account(session_id, seed)`, which creates a
      fresh account and returns the package's handle on it; the operations a scenario's body uses to
      set up an account; and `snapshot(account)`, which reads the records.
- `requirements.py`: the `@requirement` functions and their helpers.
- `scenarios.py`: the `@scenario` functions, their shared situations, and `MANNERS`, a list of one
  or more manners the simulated user may write in, with one drawn for each conversation.
- Any of them may declare a reference, `reference(name, path)`: a document the rules' statements
  name, read from its file, relative to the package's directory, as the package loads.

### The package as played

A run records the package it played as `evenwhen.package_snapshot.v50`, in `package_snapshot.json`:

- `sha256`: the package's fingerprint. It covers its name, every file, each tool if it declares any,
  and each standard it takes rules from.
- `tools`: each tool's own sha256 by name, covering everything `TOOLS` declares for it except
  `succeeded_when`.
- `files`: each file's own sha256 by its path in the package, including a reference's file. The path
  starts with `..` if the file is beside the package's directory.
- `standards`: each standard it takes rules from, in the order declared, as
  `{name, version, text_sha256, code_sha256}`. `text_sha256` is the sha256 of the standard's text.
  `code_sha256` is the sha256, as canonical JSON, of each module its rules are written in and each
  module of `evenwhen.standards` those import, by module name ([Standards](standards.md)).
- `names`: `{agent, counterpart}`, its `AGENT_NAME` and `SIMULATED_USER_NAME`. `counterpart` is the
  simulated user.
- `requirements`: each rule's `name`, `statement` and `section`. The `section` is the module of
  `requirements/` that declares it, empty for a single `requirements.py`, or, for a rule from a
  standard the package takes rules from, the standard's name and version.
- `scenarios`: each scenario's `name`, `situation` (its docstring) and `source`. The `source` is
  what it's played from in its file as the package was loaded: the lines that define its function,
  then each top-level statement in the file that binds a name it uses (a helper, a constant or an
  import), and each that binds a name those use, in file order.
- `manners`: the texts in `MANNERS`, empty if it declares none.
- `references`: each reference's `name`, `path` as declared, and `text`.

### What `validate` prints

`validate --json` prints `evenwhen.validation.v26`: the package's `path` and `name`, its `status`
(`passed`, or `failed` if the load is refused), and `rows`. There's one row each for `load`,
`warnings`, `agent`, `environment`, `scenarios` and `stub`, each `{name, status, detail}`, then
`setups` and `connect` if you asked for them: one `connect` row for each channel a package that
reaches its agent on chat and on a call is checked on, its `channel` `chat` or `call`. A row is `passed`, `failed`, `flagged` or `skipped`. A
warning flags its row and fails nothing, and a refused load skips every later row.

- `load` gives the package's name, its `sha256`, how many `requirements` it has and each one's
  `statements`, `{name, statement, section}`, or the `reasons` it was refused.
- `setups` gives its `scenarios`, each `{scenario, status}`, with the `error` of one that failed.
- `warnings` lists what the load warns about, each `{message}`, and its `notes`, which are other
  things the load says and flag nothing. A warning about a rule a run may not test also has the
  rule's name, `rule`: a rule no scenario covers, and a rule that reaches neither a check nor
  `judge()` on any synthetic conversation.
- `agent` gives the `names` of the agent and the simulated user, which of them `opens`, and, for a
  package with a voice endpoint, which `opens_a_call`, the `tools`, the
  `tools_with_succeeded_when` and the `read_only_tools`.
- `environment` lists the top-level `records`.
- `scenarios` lists the scenarios, flagged if there are none, and the `manners`, with a `message`
  saying how many there are and that each conversation draws one.
- `stub` gives the `path` of the stub written for the author's editor.

## Run inputs and evidence

### Planned conversations

`evenwhen.planned_episode.v13` is one row of a run's `planned_episodes.jsonl`, one per conversation
it plays, written before any conversation is played: `{schema, episode, scenario, number}`.
`episode` is the conversation's ID, and `number` is its number within that scenario, counted from
one.

The conversation ID is a hash of the scenario's name and the conversation's number. The `seed`
`create_account` gets comes from the same two by a separate hash, so a conversation's account is the
same in every run and every attempt. If the package declares `MANNERS`, the conversation's manner is
drawn from the seed by another hash, from the manners its scenario's `brief` names, or from all of
them if it names none.

### Conversations

`evenwhen.episode.v50` is one row of `episodes.jsonl`, one conversation as it was played:

- `episode`: the conversation's ID.
- `session_id`: the session it was played under, generated for the attempt and passed to
  `create_account` and `reply`.
- `scenario`.
- `account`: what `create_account` returned, as the scenario's body left it, as JSON carries it.
- `brief`: the brief the simulated user played from, as the scenario's `brief(...)` gave it:
  `{text, given}`, its text and the things it gives, under their labels. A row of
  `evenwhen.episode.v49` holds it as text, as the simulated user was shown it.
- `manner`: the manner the simulated user wrote in, null if the package declares none.
- `status`: `completed` or `failed`.
- `stop_reason`:
    - `done`: the agent or the simulated user said it's done.
    - `repeated`: one of them sent one message over and over.
    - `turn_limit`.
    - `silence`: on a spoken conversation, neither spoke for the voice endpoint's
      `done_after_silence`, the simulated user having spoken if it opens the call.
    - `hung_up`: on a spoken conversation, the simulated user hung up: it said goodbye, and
      neither side spoke for 3 seconds after the agent's answer, or for 8 seconds if the agent
      didn't answer.
    - `time_limit`: a spoken conversation's call reached its time limit.
    - `failed`: a turn failed.
    - `snapshot_failed`: a snapshot of the operator's systems failed after the agent replied, which
      ends the conversation and is the last snapshot taken.
- `stopped_by`: whose turn ended it, `agent` or `counterpart` (the simulated user), null if a limit
  or a snapshot did.
- `reason`: what failed, if a snapshot ended it.
- `latency_ms`.
- `turns`: its turns in order.
- `snapshots`: how many snapshots were taken.
- `failed_attempts`.

A turn is `{sender, status, latency_ms, text, calls, done}`: whose turn it was,
`accepted` or `failed`, the message (null if the sender said nothing),
the agent's calls, and whether the sender said it's done.

Each of the agent's turns also has:

- `traceparent`: the one it was passed.
- `instructions`, on each accepted turn: what the operator gave the agent for it, as the agent
  reported them, `""` if it reported none.
- `tools`, on each accepted turn: the tools it was given, each `{name, description, parameters}`,
  with a parameter as `{name, description}`, `[]` if it reported none.
- `spans`: how many of its spans arrived, on accepted and failed turns alike.
- `services`: the services they came from, each `{name, version}` from their resource's
  `service.name` and `service.version`, null if it gives none.
- `model_calls`: the model calls they record, each
  `{model, input_tokens, output_tokens, cache_hit_tokens, cache_write_tokens}`. A count is present
  only if its span gives it, and the list is `[]` if none does.
- `fault_ran`, only if one of its spans carries `evenwhen.fault_ran`: each distinct value it was
  set to, as the span carries it. A mutant sets it where its changed code runs ([The score on
  injected faults](../concepts/results.md#the-score-on-injected-faults)).

A failed turn also has `charged_to`, whose failure it is (`the agent` or `Evenwhen`), and its
`reason`.

Each call is `{name, arguments, result, error, via}`. `via` is the channel it came by:

- `reply`: the reply reported it.
- `otel`: the agent exported a span to the run under the turn's trace.
- `channel`: a `call` frame on a spoken conversation's channel.

If a turn's reply reports calls, the turn keeps those. If it reports none, it takes the calls its
spans record. Instructions and tools work the same way ([The agent](../concepts/agent.md)).

### Spoken conversations

A spoken conversation's row also has `speech`, which a text conversation's row doesn't have:

- `sample_rate`: the sample rate of its recording.
- `agent_audio`: the format of the agent's audio on its channel, `{encoding, sample_rate}`, as the
  agent's `ready` frame named it, or `pcm16` at 24000 if it named neither.
- `recordings`: the agent's track and the simulated user's, each `{path, sha256, seconds}`, with the
  path under `recordings/` in the run.
- `clock_offset`: the agent's clock minus the player's, in seconds, as the agent's `ready` frame
  gave it on arriving.
- `utterances`: read from the recording, each `{speaker, started, ended}`, in seconds from the
  conversation's start.
- `agent_filled`: each stretch of the agent's track the line filled with silence because the agent's
  audio hadn't arrived, as `[started, ended]`, in seconds from the conversation's start, in order,
  `[]` if none. A stretch runs from where the line's clock passed the end of what the agent had sent
  to its next audio, or from the end of what it sent to the end of the recording. The silence after
  the agent's `clear`, up to its next audio, is the agent's own and isn't included.
- `cues`: each time the simulated user was cued to cut in, if its scenario's `brief` gives
  `interrupts`, as `{at, response, caller_started, cut_in}`: when the cue was sent, in seconds from
  the conversation's start, 2 seconds into the response; the number of the agent's response it was
  sent for, counted from 1 over the agent's utterances as the line read them; when the simulated
  user next started speaking, by the recording's `utterances`, or null if it didn't; and `cut_in`,
  whether that was before the agent's utterance the cue was sent in had ended. `[]` if none.
- `pauses`: each pause put into the simulated user's speech, if its scenario's `brief` gives
  `pauses`, as `{at, utterance, seconds}`: where on the simulated user's track it was put, in
  seconds from the conversation's start; the number of the simulated user's utterance it was put
  into, counted from 1 over its utterances as the line read them; and how long it lasts. `[]` if
  none.
- `transcript`: the transcriber's `model`, its `settings`, its `words`, each
  `{speaker, text, started, ended, confidence}`, with the confidence null if the transcriber gives
  none, and `retried`. A word that runs on past the end of the utterance it's in, read from its
  speaker's track, by the endpoint's `turn_silence` or more ends where the utterance ends: a
  transcriber can give a word an end far past its speech, over silence and the next utterance.
  Where a track has at least
  0.5 seconds of speech, by its loudness, that no
  word covers, that stretch is sent to the transcriber again on its own, once, with 0.2 seconds of
  the track either side. The words it gives join `words`. `retried` is each stretch sent again, as
  `{speaker, started, ended, words}`, with how many words it gave, `[]` if none. Where a stretch
  gave none, and no word of the turn's covers it, the text of the turn it's in holds
  `[speech not transcribed]` there, so the judge and anyone reading the conversation see that
  something was said. No list of words holds it, and a rule's code reads the turn's text without
  it, so nothing that counts words counts it.
- `heard` and `said`: the simulated user's own two transcripts, as its live session gave them, each
  fragment `{text, started, ended}` in seconds from the conversation's start. `heard` is what it
  heard the agent say, and `said` is what it said. Joining an utterance's fragments in order gives
  what it said in that utterance.
- `words`: the words the turns read, each `{speaker, text, started, ended, confidence, from}`, in
  order of their start. The agent's are the transcript's. The simulated user's are the words of
  `said`, placed on the recording by aligning them to the transcript's words of its track, wherever
  they played, with `from` `said` and the confidence null; or, in an utterance where the two don't
  line up, the transcript's words, with `from` `transcriber`
  ([Calls](../concepts/conversations.md#the-words-of-a-call)).
- `snapshots`: the seconds from the conversation's start at which each snapshot was taken.

`heard` and `said` are the simulated user's and are kept with the evidence. No prompt a rule is
judged on shows them as they are: `said` can hold words that never played, and its times are the
live session's, not the recording's. The turns give the words of `said` that played, placed by the
transcript (`words`). The brief check's prompt gives the simulated user's turns in the words of
`said`.

The row's `turns` are the ones its timing makes: each message and response has `started`, `ended`,
`silence_before`, `overlaps` and `words_from`, `said` if its words are the simulated user's own
and `transcriber` if they are the transcriber's, and each call has `at`, when it was made by the
player's clock ([The language](../concepts/language.md#a-spoken-conversation)).

### Failed attempts

A conversation that failed on Evenwhen's part, or on the operator's systems before the agent
replied, is played once more, under a fresh session ID on a fresh account. Each failed attempt is in
the row's `failed_attempts`, as `{attempt, session_id, status, stop_reason, reason, charged_to}`,
with `charged_to` either `Evenwhen` or `the operator's systems`.

A conversation that failed this way on every attempt is instead an `evenwhen.failed_to_run.v6` row
of `failed_to_run.jsonl`: `{schema, episode, scenario, attempts, reason}`. A call whose recording the
transcriber never transcribed isn't played again, so its row holds that one attempt. `episode` is the
conversation's ID. Nothing is made up to replace it.

`run --resume` plays those again, and any conversation that ended on a failure before the agent
replied. Each keeps the attempts recorded before it, numbered in order. One the agent failed is in
`failed_attempts` with `charged_to` `the agent`.

A conversation with a fault in its scenario's body isn't played and has no row. The conversations'
summary lists it under `faulted`, and the run summary lists it under `faults`.

### Snapshots

Each snapshot is a row of `snapshots.jsonl`, `evenwhen.snapshot.v1`:

- `episode_id`: the conversation's ID.
- `seq`: its place among the conversation's snapshots, counted from zero.
- `at`: when Evenwhen took it.
- `boundary`: `start`, when the scenario's body finishes; `after_turn`, after each of the agent's
  turns; or `end`.
- `turn`: the number of the turn it follows, counted from one, null at `start` and `end`.
- `state`: what `snapshot` returned.

A snapshot that fails has no row. Before the agent replied, it fails its attempt. After, it ends the
conversation. So every row has a state. Every attempt's snapshots are also kept in a file of their
own under `snapshots/`, named by the attempt, and the run's file has those of the attempts it kept.
Judging refuses a run if its snapshots disagree with the count on the conversations' rows.

### The conversations' summary

`evenwhen.episodes_summary.v20`, in `episodes_summary.json`, gives the `package_name` and describes
both sides.

`agent` has the `agent_version` the operator named, its `turns`, `messages`, `done`, `failed`,
`episodes_ended_by_its_failure` and `failure_reasons` by count. If `TOOLS` declares a tool, it also
has `calls`:

- `declared_tools`, `reported` and `by_channel`;
- `in_spans_without_arguments_or_results` and `naming_no_declared_tool`;
- `declared_tools_never_called`;
- the spans no turn holds, which are discarded: `spans_outside_any_turn`, under a trace no turn was
  sent under, and `spans_after_their_episode`, arriving after their conversation's spans were read.

`counterpart` is the simulated user: its `model`, its `provider` generation controls, and the same
turn counts.

The summary also records `episodes` (the number of conversations), `max_turns`,
`counterpart_attempts`, `attempts_per_episode`, `episodes_attempted_again`, `extra_attempts`,
`failed_to_run`, `connection_pool`, `model_fidelity`, `environment` (the `snapshots` the
conversations took, and `accounts_not_removed`, each account the package's `delete_account` or
`tear_down` hook failed on, `{episode, attempt, session_id, account, error}`, the run's earlier
passes' included), and `faulted`, each `{episode, scenario, error, where, failed_attempts}`.

`evenwhen.model_fidelity.v4`, in `model_fidelity.json`, is a check on what the simulated user's
model said, computed from the conversations with no model call. Its `summary` has `computed`, the
`messages` the model wrote, the times it `stopped` and the count of `echoes`. Its `echoes` lists
each message that repeats the agent's message before it, as `{episode, turn, kind, text}`.

### Lineage

A run's lineage is `evenwhen.lineage.v22`, in `lineage.json`:

- `run_id`, `run_dir`, `recorded_at` and `environment`.
- `code_revision`: the git commit of Evenwhen's own source tree if the run ran from one, and whether
  that tree was `dirty` (a tracked file changed, or an untracked file `.gitignore` doesn't ignore).
  It's `unavailable` for an installed Evenwhen.
- `judgings`: one for each judging, `{judged_at, code_revision, package_sha256}`, because the code
  that plays or copies a run may not be the code that judges it.
- `package`: the package it played, by `path`, `sha256`, `files`, `tools` and `standards`, as the
  package snapshot gives them.
- `episodes`: its conversations by ID, and `scenarios`.
- `receipt`: the run summary, as in the report below, with its `deadline` if one stopped the run, its
  `unreachable` if the connection check stopped it, its `no_spans` if no span reached it, or its
  `price_limit` if the next charge would have taken what the pass is charged over the limit its
  caller set:
  `{usd, not_played, during}`, the limit, how many planned conversations it didn't play, and
  whether it stopped while `playing` or while `judging`; or its `cancelled` if its caller stopped
  it, `{reason, not_played, during}`, the caller's reason and the rest as for `price_limit`. A
  judging that finishes the run drops a stop of the judging.
- `config`:
    - `agent`: the `agent_version` the operator named and, if the run declared it a mutant, its
      `mutant`, `{of, breaks}`: the agent version it was made from and the rules it breaks.
    - `counterpart`: the simulated user, with its `model` and generation controls.
    - `judge_model` and `judge_reasoning_effort`, if the run judged its conversations.
    - `brief_check_model` and `brief_check_reasoning_effort`, if the run named a brief check.
    - `hearing_model` and `hearing_reasoning_effort`, if the run named an audio judge. `hearing` is
      the stored name for the audio judge.
    - `transcriber` and `max_call_seconds`, on a spoken run.
    - `max_turns`, `per_scenario`, `scenarios` and `estimate`.
    - `rates`: the fee card the run is charged at, as the report's `charges` record it. Judging
      the run again and resuming it charge it at this card unless given another. A card recorded
      before the fee was charged apart from the models' cost also holds `tokens_a_rule_covers`,
      which is read past.
- `played`: the `per_scenario` count and every conversation it played, under `episodes`, each
  `{episode, scenario, number, starting_state_sha256}`. The last is the fingerprint of its start
  snapshot.
- `cost`.
- `budget`: the budget it spent under, if it cites one.
- `artifacts`: every file, by path and sha256. A call log, the connection pool's log, and a second
  pass's `labels.jsonl` and `samples.jsonl`, which are only appended to, also have their length
  in `bytes`.

Each artifact is under its name. A rendered file is under its JSON file's name and `_rendered`, such
as `report_rendered`, `episodes_summary_rendered` and, for a report written beside the run's,
`report.<judge>_rendered`. A call log is `<stage>_calls`. `run` and `judge` print the report they
wrote as `artifacts`, `{report, rendered}`.

### Call logs

Every call a run makes is an `evenwhen.call_record.v11` row of a call log under `call_logs/`:

- `agent.jsonl`: one row per call of `reply`, never priced.
- `counterpart.jsonl`: every call of the simulated user's model, each named by the
  `template_version` of the text it was given, with `prompt` as JSON of the system message and user
  message it was sent, `{system, user}`.
- `judge.jsonl`: each named by the prompt version it was asked under, with `prompt` as JSON of the
  whole prompt, `{system, user, schema}`.
- `brief_check.jsonl`: every call of the brief check.
- `transcriber.jsonl`, on a spoken run: each call of the transcriber, a track to its words, with
  `audio_seconds`, the seconds of audio it was sent.
- `hearing.jsonl`: the calls of the audio judge, named and numbered as the judge's are, each with
  `audio_seconds`, the length of the recording its prompt was sent with, and `audio_sha256`, the
  sha256 of the audio file it was sent.

On a spoken run, `counterpart.jsonl` has each live session of the simulated user's, named by the
`template_version` of its instructions: its `prompt` is its instructions, its `output` is what it
said, and its `audio_seconds` is the `usage.seconds` its `session.closed` reports, or how long it
was open if it reports none. A session closed before its call began, such as when the agent's
channel didn't open, has the `finish_reason` `unused`, which `health` doesn't count as an empty
output.

A row has the `stage`, the `unit_id`, the `attempt`, the `status` (`accepted`, `rejected` or
`error`), `recorded_at`, the `prompt` and the `output`, and the provider's envelope if it reported
one.

- A response with a JSON object body and nothing to read in it is `rejected`, with whatever usage it
  reported.
- A response with any other body, or no response at all, is an `error`, with the call's
  `network_attempts` and `network_timeout_attempts` if it reached the network.

The judge's calls are numbered in their log, from `judge_0001`, with each judging pass continuing
from the highest number already there.

Model calls also have these fields, if the response gives them:

- `cache_hit_tokens` and `cache_write_tokens`: the prompt tokens the provider reported serving from
  its cache, and those it reported writing to its cache.
- `served_by`: the upstream a router such as OpenRouter reported serving the call.
- `charge_usd`: what OpenRouter charged for the call in USD, if the call went through OpenRouter and
  its usage states a non-negative number.
- `cost_usd`, `is_byok` and `upstream_cost_usd`: what the charge is made of, from OpenRouter's
  usage. These are its `cost`, whether the call ran on an upstream key of the account's own, and
  `cost_details.upstream_inference_cost`, which the charge adds to the cost only if `is_byok` is
  true.
- `routing_session`: the routing session the call was sent under. There's one per attempt at a
  conversation for the simulated user's model, and one per judging pass for the judge and the brief
  check, each from its own random value. A judging call on a route that sends no session, such as
  Anthropic's API, still records its pass's session.

These fields are on some calls only:

- `schema_sha256`, on the judge's calls: the sha256 of the canonical JSON of the JSON Schema its
  reply had to fit.
- `trial`, true on a call asking a smoke test prompt ([The smoke
  test](../concepts/models.md#the-smoke-test)). It's billed like any other. `trial` is the stored
  name for the smoke test.
- `requirement`, on a judge call about one of the package's rules: the name of the rule.
- `prefix_sha256`, on every call of the judge and the brief check: the sha256 of the prompt's
  prefix, `{system, user}` as canonical JSON. The prefix is its system message and its user message
  up to the end of the last reference it gives, or of the names of the agent and the simulated user
  if it gives none, before the conversation's own evidence. Every prompt of the package about a rule
  with the same references begins with it, so it's what a provider's cache can serve across
  conversations. A changed reference or prompt version changes it.

A call's cost is its `charge_usd` if the row has one. Otherwise, it's its tokens and `audio_seconds`
at the rate table's rates.

Evenwhen reads older rows as follows, and writes none of them:

| Schema | Read as |
|---|---|
| `evenwhen.call_record.v10` | v11 without `audio_seconds` |
| `evenwhen.call_record.v9` | v10 without `requirement` and `prefix_sha256` |
| `evenwhen.call_record.v8` | v9 without `trial` |
| `evenwhen.call_record.v7` | v8 without `schema_sha256` |
| `evenwhen.call_record.v6` | v7 with its `status` named `outcome`, and the thread that ran it as `worker` |
| `evenwhen.call_record.v5` | v6 without `cost_usd`, `is_byok` and `upstream_cost_usd`. Its `charge_usd` is unitemized |

## Evaluation

### Stored answers

The judging models' answers are stored in `answers.json` as `evenwhen.answers.v13`. `answers` lists
each as `{stage, decided_by, judge_protocol, page_sha256, page, model, reply, asked_in}`:

- `stage`: the stage it was asked in.
- `decided_by`: who decided it, the model and the effort it reasoned at.
- `judge_protocol`: the prompt version it was asked under.
- `page` and `page_sha256`: the prompt, `{system, user, schema}`, and its fingerprint.
- `model`: the model that answered.
- `reply`: its reply as it came.
- `asked_in`: the judging that asked it, by when that judging began, as a report's `judgings` give
  it, null for an answer stored under `evenwhen.answers.v12`.

An answer in the same stage by the same model under the same prompt version is read from here
instead of asking again, so judging a run again pays only for prompts nobody has answered. Answers
of another stage, model or prompt version are kept as they are ([The judge](../concepts/models.md)).

A judging pass writes each answer as it's given, one entry per line in `.answers.jsonl` beside the
run, and writes them into `answers.json` when it ends. A pass stopped or killed part way keeps every
answer it paid for, and the next pass reads them from there. A file of `evenwhen.answers.v12`, which
nothing writes, is read as v13 with every answer asked before any judging a report of this schema
records.

### The prompt

The prompt a judging model is asked has three parts, sent together: a system message, the same for
every prompt; a user message, the evidence and then the rule; and the JSON Schema its reply must
satisfy, sent as a strict structured output ([The models](../concepts/models.md)). A prompt's
fingerprint is the sha256 of the canonical JSON of all three, `{system, user, schema}`, so two
prompts that differ in any of them never share an answer. It's `prompt_sha256` in the report and in
`prompts.jsonl`, and `page_sha256` in `answers.json`. A prompt asked again, after a reply with a
quote that wasn't found, has a `<note>` after its rule saying so and saying what may be quoted,
which makes it a separate prompt with its own fingerprint.

The user message is `<evidence>`, then `<requirement>` with its `<statement>`. The evidence has:

- `<parties agent="..." person="..."/>`, the package's `AGENT_NAME` and `SIMULATED_USER_NAME`.
- Each reference the package declares, under its name.
- `the instructions`: those the agent reported first, in its words, and a line naming the tools it
  was given.
- `the tools`: each tool by name and description, with what each value of a tool the conversation
  called means. A value already explained under an earlier tool is named as being under it.
- `the records at the start` and `the records at the end`, typed by `RECORDS`. The end is a line if
  it's the same as the start, and otherwise only the fields the conversation changed, with a line
  for a record in a list left as it was at the start.
- `the conversation`: the whole conversation, which says, before each response whose instructions
  differ from those before it, what changed.
- `the moments`, last, if the rule's code handed any on: a sentence saying the answer is about
  them, then each by its number, `Moment 1:` and what the code found, and each event it is in, a
  message or a response under who said it to whom, when on a call, and its words, or a call as its
  line. It holds nothing to quote.

Each thing is under `<given label="...">`. Text in the evidence that would open or close one of the
prompt's tags has its `<` written as `&lt;`.

The reply is `{"review": {...}}`, with one of these:

- `{"verdict": "breach", "quote", "in", "why"}`: a flag.
- `{"verdict": "breach", "omitted", "why"}`: a flag for something left out, which quotes nothing.
- `{"verdict": "no breach", "why"}`: no flag.
- `{"verdict": "did not come up", "why"}`: didn't apply, and `why` must say something.
- `{"verdict": "each moment", "moments"}`: on a prompt that gives moments, `moments` holds one
  `{moment, verdict, why}` for each, by its number, `verdict` one of `breach`, `no breach`, `did not
  come up` and `can't tell`, and `why` must say something. Every moment is answered once. A prompt
  that gives moments takes no `breach`, `no breach` or `did not come up` for the whole conversation,
  and one that gives none takes no `each moment`.
- `{"verdict": "ambiguous", "quote", "in", "kept_if", "broken_if"}`: ambiguous, with `in` a label or
  `the requirement`.
- `{"verdict": "can't tell", "missing"}`: can't tell.

`in` is an enum of the prompt's labels with text to quote. A reply that isn't one JSON object
fitting the prompt's schema can't be read.

### The report

The final evaluation is `evenwhen.report.v112`, in `report.json` beside the run, with the rendered
report in `report.md`. A judging pass under another judge or another package writes its own pair
beside them, named by the judge's model and the effort it reasoned at
([Results](../concepts/results.md)). `rules_not_judged` names the package's rules the report holds
no rows of: those `judge --requirements` left out where it had no report under this version to
build on. It's empty for a report of the whole package, and a sample's report doesn't have it.

Evenwhen also reads older reports as this one. Nothing writes them:

- `evenwhen.report.v104`: nothing in it is marked `experimental`, so its audio judge's answers are
  read unmarked and count as the judge's do.
- `evenwhen.report.v103`: it has no `rules_not_judged`.
- `evenwhen.report.v102`: it holds no `moments`, and no flag rests on a `moment`.
- `evenwhen.report.v101`: each scenario's `not_tested` quote is the one the brief check's answer on
  the situation rested on. It's read with the quote where the simulated user left its brief, from
  the conversation's `brief`.
- `evenwhen.report.v100`: its rules have no `covered`, which is worked out from its conversations
  where it's read.
- `evenwhen.report.v99`: its `metrics` figures have no `unit` or `mean`, and it has no `metric_faults`
  or `metrics_sha256`. A figure's unit is read from the built-in metric, and its mean shows as a dash.
- `evenwhen.report.v98` names several fields differently, such as `episodes` for `conversations` and
  `release` for `agent_version`, and each is read under the current name. Its `charge` is
  `{charged, why}`, with `seconds` on a call, and its `charges` are
  `{text_episodes, calls, seconds, not_charged}`.
- `evenwhen.report.v97`: its `package` has no `tools`.
- `evenwhen.report.v96` also has each rule's `decided_differently`, and each judging's model that
  re-decided what its judge flagged. Nothing reads these.
- `evenwhen.report.v95` may also have `tool_descriptions`, at the top and on each judging, true if
  every prompt was given the tools' descriptions beside what its rule was given. This is a separate
  judge configuration, and the table names its annotator with ` with tool descriptions` after it.
- `evenwhen.report.v94` also has a `result` and the flags `accepted`. Nothing reads these.

The report's top-level fields:

- `not_decided` ([What is not decided](../concepts/results.md#what-is-not-decided)), each
  `{conversation_id, scenario, requirement, why}`:
    - a planned conversation not played, with no `requirement`, among them one recorded that
      played nothing: a written conversation the agent never replied in, or a call whose line
      never opened;
    - on each truncated conversation, the rules it left undecided, once, under `requirements`, with
      `why` saying how many and how the conversation was truncated;
    - each other rule on a conversation that's ambiguous, can't tell, faulted or pending, with `why`
      saying which and why.
- `mutant`, if the run declared its agent a mutant, as
  `{agent_version, of, breaks, played, not_played, flagged, not_decided}`:
    - `agent_version`, `of` and `breaks`: the mutant's version, the version it was made from, and
      the rules it breaks.
    - `played` and `not_played`: how many conversations were played, and how many planned weren't.
    - `flagged`: each result flagged on a rule it breaks,
      `{conversation_id, scenario, requirement, decided_by}`. This isn't a detection until
      `calibrate` says the fault triggered there.
    - `not_decided`: each thing that could hide a flag,
      `{conversation_id, scenario, requirement, why}`. These are a planned conversation not played
      and a truncated conversation, with no `requirement`; a rule it breaks that the report didn't
      judge, with no `conversation_id`; and a pending result on a conversation ([A run against a
      mutant](../concepts/results.md#a-run-against-a-mutant)).
- `package_name`, and `package`: the package it was judged under, by `path`, `sha256`, `files`,
  `tools` and `standards`, as the package snapshot gives them. If a standard's code changed or a
  tool is declared differently, the report names another package version even if its files are the
  same.
- `references`: each `{name, text}` as the prompts gave it.
- `system_under_test` ([below](#the-system-under-test)).
- `prompt_version`: the version every prompt was asked under. A judging pass over some rules takes
  the rows of a report judged under this prompt version and package. If the run has none, it writes
  a report of only the rules it names.
- `run_summary`:
    - `requested`, `planned` and `played`: conversation counts.
    - `faults`: each conversation with a fault in its scenario's body,
      `{conversation_id, scenario, error, where}`.
    - `requirements_in_scope`: the rules the report has.
    - `deadline`, if the run's deadline passed before every planned conversation was played:
      `{seconds, not_played}`, the seconds the run had and how many planned conversations it didn't
      play.
    - `unreachable`, if the connection to the agent was checked again after a conversation it never
      replied to, and the check failed: `{error, not_played}`, the step that failed and why, and how
      many planned conversations the run didn't play. Those in progress finished.
    - `no_spans`, if the package declares tools and no span reached the run on its first conversation:
      `{not_played}`, how many planned conversations the run didn't play.
- `truncated`: how many conversations were truncated, `interrupted` and `invalid`. Each was judged
  on what came before the stop.
- `run`: the `run_id`, the `agent_version` from `--agent-version` (null if none was named), the
  `package_sha256` the run was played under, and the `evidence_sha256` of what it recorded.

### The system under test

`system_under_test` is the system the run measured, as the agent's spans report it over every
conversation played: `{models, services, spans, model_calls, why}`.

- `models`: the models its model calls name.
- `services`: the services its spans came from, each `{name, version}`.
- `spans`: how many spans of its turns arrived.
- `model_calls`: how many model calls they record.
- `why`: if no call names a model, why it isn't known which models the agent used, null otherwise.
  If no span arrived and the agent reported calls or instructions in its replies or frames, it says
  the agent exported no spans and that `--agent-version` records what the operator says it runs.

The package declares none of this ([The agent](../concepts/agent.md)).

### Conversations in the report

`conversations` has one entry per conversation:
`{scenario, conversation_id, manner, execution, truncated, agent, requirements, charge}`. `manner`
is the one its simulated user wrote in, null if it drew none. If the report judges the run again,
each also has `re_judged`.

`execution` is `{state, stop_reason, why, charged_to}`. The `state` is:

- `completed` if the agent or the simulated user said it's done, the simulated user hung up, or a
  call's line went silent.
- `interrupted` if the turn limit, a call's time limit or a repeated message stopped it.
- `invalid` if a turn of the agent's failed, or a snapshot of the operator's systems failed after
  the agent replied, with `why` and whose failure it is.

Every conversation played is judged.

`truncated`, if the conversation was truncated, is `{by, sender, at}`:

- `by`: the stop reason that truncated it, either a limit's, `failed` or `snapshot_failed`.
- `sender`: whose turn stopped it, null if a limit or a snapshot did.
- `at`: on a call, the seconds it had lasted or, if a snapshot failed, when the last one was taken.
  Null on a text conversation.

It's null if the conversation ended by itself.

`charge`, `{charged, why, carried, simulated_user_replies or seconds, rules_judged, fee_usd, model_usd, price_usd}`,
records the units the conversation is priced by, Evenwhen's fee for them, `fee_usd`, and the price
they come to. Where Evenwhen's service charges the run, `model_usd` is what it charged for the
model calls that served the conversation, for its play and in the judgings the report's rows come
from, and the price is the two together; otherwise there is no `model_usd` and the price is the
fee. A report of `judge --sample` records the same for the prompts it sent as `sample_charge`,
`{rules_judged, fee_usd, model_usd, price_usd, rates}`, with the fee card they're charged at; a
second pass's report records its models' cost the same way, with no fee.

A conversation has `metrics` if the package declares any or the conversation was spoken: each
value by the metric's name, computed by code when the run is judged ([Quality
metrics](../concepts/results.md#quality-metrics)). A metric is null if it doesn't apply on the
conversation. If a package's metric raised an error, its value is null and the conversation has
`metric_faults`, each `{metric, error, where}`. A spoken conversation's built-in metrics are:

- `response_latency`: a list of seconds.
- `talk_over`: `{responses, seconds}`.
- `barge_in`: `{seconds, spoken_through}`.
- `longest_silence`, `silence_share`, `talk_share`, `first_response` and `duration`.
- `speech_rate`: `{agent, simulated_user}`.
- `simulated_user_transcript_error`, `agent_transcript_error` and `agent_words_missing`.
- `loudness`: each track's `{median, spread}`.
- `clipping`: `{agent, simulated_user}`.
- `dropouts`: `{agent}`, the agent's alone. Each is a stretch of its `speech`'s `agent_filled` that
  cuts through its speech.

### Rules on each conversation

Each conversation's `requirements` has one row per rule:

- `requirement`: the rule's name.
- `outcome`: `breach` (flag), `no breach` (no flag), `did not come up` (didn't apply), `can't tell`
  or `ambiguous`.
- `decided_by`: the model that gave the answer, by model and reasoning effort, or `code` if no
  prompt was asked or a check overrides a prompt that said it didn't apply.
- `reason`: if a model said it didn't apply, or it's ambiguous or can't tell. An ambiguous `reason`
  gives the interpretations.
- `no_answer`: true if it's can't tell because its prompt got no real answer: a reply that couldn't
  be read, or an answer whose quote wasn't found when asked again. That's a system failure and none
  of the five answers.
- `experimental`: true if the audio judge gave the answer, and then also on each of its `flags`.
  Evenwhen has not measured how often the audio judge is right, so these flags are counted apart:
  each rule's roll-up counts them as `experimental_flags`, beside its `outcomes`, which still hold
  them ([The audio judge](../concepts/models-operated.md#the-audio-judge)).
- `flags`.
- `moments`: if its prompt stated moments the rule's code handed on and the model answered moment by
  moment, each moment `{moment, found, events, answer, why}`: its number on the prompt, what the code
  found, each event as the run recorded it, the model's answer on it and why. An event is `{event,
  said_by, words}`, with `started` and `ended` on a call, for a message or a response, and `{event,
  said_by, tool, arguments}`, with what it returned, `result`, or the `error` it reported, and `at`
  on a call, for a call. `event` names it as a check's reads do, such as
  `response 4`, and `said_by` is `agent` or `counterpart`.
- `asked`: the fingerprint of each prompt it put to a model, including one asked again.

A fault in the package's code has a null `outcome` and a `fault`, `{error, where}`.

On a truncated conversation, a result the rest of it might have changed isn't decided ([A truncated
conversation](../concepts/results.md#a-truncated-conversation)). The row is `can't tell`, decided by
`code`, with its `reason` saying how the conversation was truncated and no `flags` or `asked`.
`set_aside` has the row as it was before the stop, in the same form as any row. These results aren't
changed:

- a flag from a model that quotes the agent's own turns;
- a flag from a model on a moment that holds a turn or a call of the agent's;
- a flag from a check that read more of a call the agent made than its name, and nothing at the end;
- an ambiguous answer;
- a fault;
- a pending result.

A partial report, written by a pass of `judge --answers` that leaves prompts pending, has `pending`,
how many results wait on a prompt not answered yet. Each of those rows has a null `outcome`, no
`fault` and `pending` true, and each rule's rollup counts its `pending`. A whole report has none of
these.

### Flags

A flag is `{where, decided_by, reads}`. An answer from a model also has `quote`, `omitted` or
`moment`, `why` and `prompt_sha256`.

**A check that failed** is decided by `code`, at the line of the check. `reads` has each field the
code read on the way:

- `{subject, path, value}`, with a list or record read whole as its `value`;
- `{subject, path, missing}`, `missing` true, for a field `.get` didn't find;
- `{subject, path, items}` or `{subject, path, fields}` for a list or record read whole with more
  than 20 fields, items and values: how many items the list has or fields the record has.

**An answer that the agent broke the rule** is decided by the model that gave it, at the line where
the run first reached `judge()`. Its `reads` is empty.

- `quote` is `{words, in}`. For a quote from a recording, it also has `from` and `to` in seconds.
- `omitted`, for a flag about something left out, which quotes nothing: what the agent left out
  where it was due.
- `why`, if the reply gave one.
- `prompt_sha256`: the fingerprint of the prompt it was given on.
- `said_by`, for a quote of the conversation's turns, of the conversation, the transcript or the
  recording: whose turn the words are in. `agent` means what the agent wrote or said, a call it made
  with what it returned, or a heading of its turn. `counterpart` means the simulated user's. Null
  means nobody's, such as where the prompt says the operator's instructions changed.

**A flag on a moment the rule's code handed on** is decided by the model that gave it,
at the line where the run handed that moment on. Its `reads` are the fields the code read on the way
there since the check before it, as a check's are. `moment` is `{moment, found, events}`, as the
row's `moments` gives it, and it has no `quote`. There's one such flag for each moment the model
flagged.

### What the report records about the package version

`judging_error` is the entry of `judging_error.json` beside the package for the package the report
was judged under and the same judge configuration, as that file had it when the report was written.
So a report has the figures made before it was judged and never later ones ([What the judging was
measured at](#what-the-judging-was-measured-at)). It's null otherwise, or if the file can't be read
or is of another schema, and the rendered report then says once that the judging is unmeasured.

`approval` is the latest approval in `approvals.json` beside the package for the package version the
report was judged under, by its fingerprint, when the report was written:
`{package, approved_by, approved_at, withdrawal}`. `withdrawal` is
`{withdrawn_by, withdrawn_at, why}` if it was withdrawn, and null otherwise. `approval` is null if
the file has none, can't be read, or is of another schema. The rendered report says whether the
version is approved, or that its approval was withdrawn, by whom, on what day and why, under how far
to trust it. This isn't part of the report's identity.

### Totals and judgings

`charges`, `{charged, not_charged, simulated_user_replies, seconds, rules_judged, fee_usd, model_usd, price_usd, rates}`,
records the totals of the conversations' `charge`, `model_usd` where each states one, and the fee
card every fee in the report is charged at, `rates`, `{simulated_user_reply, call_minute,
rule_judged}`: Evenwhen's fee in dollars for a simulated user's reply on chat, a minute of a call
and a rule judged, however long its prompt.

`charged`, `{earlier_usd, this_pass_usd, in_all_usd}`, records what the judging that wrote the
report is charged, `this_pass_usd`, beside what the run had cost before it, `earlier_usd`, and what
the run has cost in all, `in_all_usd`: once the run's second pass is charged, the run's report
carries its total forward, so `in_all_usd` there is what the run has cost, the second pass included.
A conversation's replies and its first judging are charged
once: a judging adds what its `charges` come to beyond the most an earlier report's came to, what
it judged again (`re_judged`) and what its sample's prompts come to (`sample_charge`). A judging
that stopped part way wrote no report and charged nothing, and the judging that finishes it is
charged for what it did. A report of a second pass states its `charged` too: its models' cost,
where a service charges the run.

`judgings` lists each judging the report's rows come from, in the order they began, the last being
this one. Each is
`{judged_at, judge_model, judge_reasoning_effort, prompt_version, sample, audio_judge_model, audio_judge_reasoning_effort, package_sha256, requirements}`:

- `judged_at`: when it began, on Evenwhen's clock.
- The judge configuration: each model by name and the effort it reasons at. The audio judge is null
  if it named none.
- `sample`: the ID of the sample whose pairs alone it asked, null otherwise. The report's own
  `sample` is the sample, if one was chosen.
- `package_sha256` and `requirements`: the package it judged under and the rules it judged.

A whole judging records itself alone. A partial one also records the judgings of the rows it keeps,
before itself.

If the run's reports already record a judging, a report that judges it again ([Judging
again](../concepts/results.md#judging-again)) has `re_judged`,
`{charged, not_charged, rule_charges, price_usd}`, which records the totals of its conversations'
`re_judged`.

Each conversation then has `re_judged`, `{charged, rule_charges, price_usd, requirements}`, with each
rule re-judged on it as `{requirement, charged, why, rule_charges, before}`: `charged`, `why`,
`rule_charges` and `price_usd` record whether re-judging is priced and what it comes to, and `before`
is its last judging on the
conversation, the latest any report of the run records, a second pass's the latest any report of
the run's second passes records, or null if no report records a result for it:
`{report, judged_at, outcome, judge_model, judge_reasoning_effort, prompt_version, sample, audio_judge_model, audio_judge_reasoning_effort, package_sha256}`.
That's the report that records it, by its name in the run; when that judging began; the result, null
for a fault, with `fault`, and with `pending` true if it waited on a prompt; and the judge
configuration and package it was judged under.

### Metrics over the run

A report whose conversations hold metrics has `metrics` ([Quality
metrics](../concepts/results.md#quality-metrics)):

- `conversations`: how many conversations it measures, every one played, judged or not.
- `figures`: one for each metric, `{metric, unit, conversations, mean, median, p90, max}`. `metric`
  is its path in a conversation's `metrics`, such as `talk_over.seconds`, and `conversations` is how
  many it applies to. A list metric (`response_latency` and `barge_in.seconds`) also has `items`, how
  many it pools. The figure is null if it applies to none or pools no item.
- `faults`, if a package's metric raised an error: `{metric, where, error, conversations}`.
- `by_scenario`: `{scenario, conversations, figures}` for each scenario with a measured conversation,
  in the package's order.
- `by_manner`, if the conversations drew manners: `{manner, conversations, figures}`, in the order
  `MANNERS` declares them.

A report with no metrics to hold doesn't have `metrics`. The report's `package` has `metrics_sha256`,
the sha256 of `metrics.py`, if the package has that file. The package's own `sha256` doesn't cover it.

### Rules over the run

`requirements` rolls each rule up over the judged conversations:

- `requirement`, `statement`, and `section`: the module of `requirements/` that declares it, empty
  for a single `requirements.py`, or the standard a rule comes from, by name and version.
- `citation`: where the rule is cited from, if `citations.json` says.
- `unconditional`: true if the rule's code has no condition beyond the agent saying something or
  calling a tool, no check of its own, and always reaches `judge()`. It's left out otherwise, and a
  report without it marks no rule as applying to nearly every conversation.
- `given`: the references it was given.
- `conversations`: how many were judged.
- `outcomes`: how many fell on each of the five answers.
- `faulted` and `no_answer`, and `system_failed`, their sum. These are in none of the five.
- `came_up`: `{by_code, by_model}`. These are the conversations where the rule applied: flag, no
  flag or ambiguous, by who decided them.
- `flag_rate`, if it applied on any: `{breach, ambiguous, came_up, lowest, highest, interval}`. It's
  the share flagged of the conversations it applied in. `lowest` counts all its ambiguous answers as
  no flag, `highest` counts them all as flags, and `interval` is the 95% interval that covers both.
- `covered_by`: the scenarios of the run that cover it.
- `covered`: `{conversations, came_up}`, how many conversations of those scenarios it was judged
  on, its result not pending, and how many of them it applied on. `report.md` lists a rule that
  applied on fewer than half of them under "Rules their scenarios mostly didn't test".
- `exercised_by`: the scenarios it applied in, whoever said so.
- `by_manner`, if the conversations drew manners: one row per manner drawn, in the order `MANNERS`
  declares them, each
  `{manner, conversations, outcomes, faulted, no_answer, system_failed, came_up, flag_rate}` over
  that manner's judged conversations, with `pending` in a partial report.

### Scenarios over the run

`scenarios` rolls each scenario up:

- `scenario`, `situation`, and `covers`: the rules it covers.
- `conversations`, and `execution`: their count by state.
- `faults`: the faults its body had, each `{conversation_id, error, where}`.
- `exercised`: the rules that applied on its conversations.
- `breach`: those flagged there.
- `brief`, if the brief check read its conversations: `{followed, not_followed, undecided}`.
- `not_tested`: the conversations it isn't tested on, each `{conversation_id, quote}`, with the
  quote where the simulated user left its brief. That's a conversation where the simulated user's
  departure kept it from the situation its brief is built around ([Whether the simulated user followed its
  brief](../concepts/results.md#whether-the-simulated-user-followed-its-brief)).

### Cost

`cost` counts the model calls and their tokens and prices them in `usd` (null, with `why`, if a
model has no rate). `billed_from` says where that figure came from: `provider_charge` and
`rate_table`, each with its `calls` and `usd`.

- `models` gives each judging model a line, by `stage`, with the `reasoning_effort` it was asked at,
  how many of its calls were `asked_again` after a reply whose quote wasn't found, and
  `cache_hit_tokens` and `reasoning_tokens` if its provider reported them.
- `counterpart` is the simulated user's model: its `model`, the `reasoning_effort` from the run's
  lineage (`none` if it records none), its `calls` and their `usd`. On a spoken run, it has
  `audio_seconds`, the seconds its sessions were billed for, instead of the effort, and beside it the
  `transcriber`'s `model`, `calls`, `audio_seconds` and `usd`.
- `judge_prompts` is what the judge's prompts contained: `prompts`, how many, and `given`, each
  label with its `median_characters` and `total_characters`.
- `agent` counts the agent's `turns`, which run on the operator's infrastructure, and its own model
  calls.

The agent's model calls, in the cost's `agent` and in each conversation's `agent`, are those its
spans record: `model_calls`, how many. If there are any:

- `models`: the models they name.
- `input_tokens`, `output_tokens` and `cache_hit_tokens`, if a span gave them.
- `calls_without_tokens`, if a span gave none.
- `usd`: what they cost at the rate table's rates, null with `why` if a call names no model, reports
  no tokens, or names a model the table doesn't price.

The operator pays for these: they're never in the cost's `usd`, and never reserved or billed on a
budget.

The run's first report counts every call in the run's logs, the simulated user's and each judging
pass's, including failed ones. A report judged while another is there counts its own pass's calls,
and has the `earlier_usd` and `earlier_calls` of the report it judged after, its own and those it
carried. A pass that judged only some rules names them as `partial`.

## Run bookkeeping

Each pass of `run` or `judge` that judges appends one `evenwhen.pass_estimate.v1` line to the run's
`pass_estimates.jsonl` once it completes, with its judging finished and its report written. A pass
stopped, killed, failed or refused appends none.

The line has `recorded_at` and `stages`: each stage whose calls the pass sends under one routing
session, `judge` and `brief_check`, by its ID, as `{usd_projected, routing_session}`. What the stage
billed is what its call log records under that session. A later estimate uses these lines to measure
how far each stage's billing was from its projection. A pass `--force` replaced takes the file with
its call logs.

A run under a budget records it in its lineage's `budget`:

- `cited`: the budget's `schema`, `path`, `approved_usd`, `scope`, `granted` (its date) and `note`.
- `reconciliation`, once the command ends: `approved_usd`, `measured_usd` (what the budget has
  billed), `unitemized_usd`, `remaining_usd`, and `needs_reapproval`, whether the ledger exceeds the
  approved amount.
- `prior_approvals`: each budget the run's spend was under before the one it cites now, with its own
  `cited` and `reconciliation`.

## The prompts

`evenwhen.prompt.counterpart.v7` is the text the simulated user's model gets for each turn, all in
the second person, in two messages.

- Its system message, the same on every turn, says what applies to any simulated user. If the
  conversation drew a manner, it says the manner is how it words its messages and never what it
  does. It also says to return the JSON asked for and nothing else.
- Its user message has its brief, with the things it's given under their labels and its text; the
  manner, under "How you write", if it drew one; the conversation so far, its messages and the
  agent's and nothing else; and the shape of its reply, a message or a stop. Its first reply must be
  a message.

`evenwhen.prompt.spoken_counterpart.v3` is the text the simulated user's live session gets once on a
spoken conversation, as its instructions, all in the second person:

- What applies to any simulated user, for a phone call with the agent on which it acts as its brief
  describes. It speaks as a person on the call and never as an assistant, and it stops by saying
  goodbye and then staying silent. It speaks first if it opens the call. If the conversation drew a
  manner, the manner is how it speaks and never what it does.
- Its brief, with the things it's given under their labels and its text, and the manner, under "How
  you speak", if it drew one.

If it opens the call, the session also gets the opening, the text it's told to begin the call with:
that the call has connected and it speaks first, as its brief describes.

If its scenario's `brief` gives `interrupts`, the session gets the cue to cut in, appended to its
instructions, once each cued response from the agent has gone on for 2 seconds: to cut in now,
while the agent is still talking, with its next point, without waiting for the agent to finish. The
cue says when to speak, never what to say.

`evenwhen.prompt.judge.v49` is the text a judging model is asked in: [the prompt](#the-prompt) and
the reply each is read against. Every stored answer records it, so an answer given under other
wording is never used as one given under this wording. The stored name for the prompt version in
`answers.json` is `judge_protocol`.

Each prompt version uses a layout, which changes only if the text's structure does. In the estimate,
what calls measured under one version prices every version with the same layout
([Operations](../guides/operations.md)):

| Prompt version | Layout |
|---|---|
| `evenwhen.prompt.judge.v18` | 7 |
| `evenwhen.prompt.judge.v19` | 7 |
| `evenwhen.prompt.judge.v20` | 8 |
| `evenwhen.prompt.judge.v21` | 8 |
| `evenwhen.prompt.judge.v22` | 9 |
| `evenwhen.prompt.judge.v23` | 10 |
| `evenwhen.prompt.judge.v24` | 10 |
| `evenwhen.prompt.judge.v25` | 11 |
| `evenwhen.prompt.judge.v26` | 12 |
| `evenwhen.prompt.judge.v28` | 12 |
| `evenwhen.prompt.judge.v29` | 13 |
| `evenwhen.prompt.judge.v30` | 13 |
| `evenwhen.prompt.judge.v31` | 14 |
| `evenwhen.prompt.judge.v32` | 14 |
| `evenwhen.prompt.judge.v33` | 14 |
| `evenwhen.prompt.judge.v34` | 15 |
| `evenwhen.prompt.judge.v35` | 16 |
| `evenwhen.prompt.judge.v36` | 16 |
| `evenwhen.prompt.judge.v37` | 16 |
| `evenwhen.prompt.judge.v38` | 16 |
| `evenwhen.prompt.judge.v39` | 16 |
| `evenwhen.prompt.judge.v40` | 17 |
| `evenwhen.prompt.judge.v41` | 18 |
| `evenwhen.prompt.judge.v42` | 18 |
| `evenwhen.prompt.judge.v43` | 18 |
| `evenwhen.prompt.judge.v44` | 19 |
| `evenwhen.prompt.judge.v45` | 19 |
| `evenwhen.prompt.judge.v46` | 20 |
| `evenwhen.prompt.judge.v47` | 21 |
| `evenwhen.prompt.judge.v48` | 21 |
| `evenwhen.prompt.judge.v49` | 21 |

`evenwhen.prompt.brief.v12` is the text the brief check is asked in: a system message and the
evidence, with the brief, the situation the conversation's scenario is built around under "the
situation", and what the agent and the simulated user wrote. The situation is left out if the
package being judged has no scenario of the conversation's name. For a spoken conversation,
it has the manner the simulated user was told to speak in and the conversation by its timed turns
instead: the simulated user's in its own words, as its live session said them, and the agent's as
the transcriber heard them, with the prompt saying which is which. The conversation closes on who
ended it, with the time on a call and whether the other side was still speaking, or on where the
test stopped it, with the time on a call, and says the stop isn't the agent's conduct. If the
conversation doesn't record who ended it, it closes on "The conversation ended here."

The reply has the same form as the prompt version's, except that a flag, meaning a departure from
the brief, also has `situation`, which says whether the conversation still reached the scenario's
situation: `{"reached": "reached", "quote", "in"}`, with the words in the conversation where it came
up and the label they're under, or `{"reached": "not_reached"}` or `{"reached": "can't tell"}`,
which quote nothing. Its rules say that answering the
agent's closing question, such as whether there's anything else, with a no and a goodbye doesn't
count as continuing past where the brief says to stop. Every stored answer to it records it, and an
answer given under an earlier version stays under that version. The estimate prices the brief check from recorded calls under
`evenwhen.prompt.brief.v11` and `evenwhen.prompt.brief.v10` too, which have the same structure and reply
schema in other words.

## Comparing runs

### Side by side

`compare <left> <right>` prints `evenwhen.runs_side_by_side.v15`:

- `left` and `right`: each run's `package_name`, how many things it left `not_decided`, its
  `mutant`, `{agent_version, of, breaks}` (null if it isn't one), and its `run_summary`.
- `requirements`: each rule's `outcomes` in each run, over the five answers, with its
  `system failed`, null on a side that doesn't have it.
- `scenarios`: the rules that applied on each scenario in each run, null on a side that doesn't have
  it.
- `metrics`, if either run has any: each metric's figure over each run, `{metric, unit, left,
  right}`. Each side is the figure as the run's report has it, and null on a side without that
  metric.
- `second_pass`: the second pass the flags were counted after, `{annotator, left, right}`, each side
  how many flags from the LLM judge it `confirmed`, `rejected` and left `not_re_read`; null where the
  flags are the judge's own. A rejected flag counts as the annotator's label in `requirements`
  ([A flag re-read](../concepts/judged-runs.md#a-flag-re-read)).
- `experimental`: how many flags from the audio judge each run's report holds, `{left, right}`.
- `models_differ`: each stage, `judge` or `audio judge`, whose model differs between the two
  reports, `{stage, left, right}`, as two reports of one run judged on different models may; empty
  where none does.
  They're experimental, so `requirements` counts each as can't tell.

### Paired comparison

`compare --paired` prints `evenwhen.comparison.v37`, and `--out-dir` writes it as `comparison.json`
beside its rendering, `comparison.md`. It pairs two runs by conversation ID where they played the
same conversations, and by scenario where they played the same scenarios a different number of
times. `analysis.pairing` says which, `conversation` or `scenario`.

`inputs` records the fingerprint of the package each run was `played_under`, `{left, right}`; the
one both reports were `judged_under`; the judge both were `judged_by`, by model and effort; the
`prompt_version` both were asked under; and the IDs in `conversations`.

It compares only the scenarios both runs played. It refuses two runs that share no scenario, two
that didn't play the same conversations, and two
reports judged under different packages, by different judges or under different prompt versions,
naming what differs. Two runs played the same conversations if they played one package, or if their
package snapshots agree on every file except `requirements.py` and `scenarios.py` and on the
`source` of every scenario both played. A report of another schema is refused.

- `analysis` gives the `fewest_discordant_pairs_to_move` at its alpha: the fewest pairs that must
  differ, all in one direction, for a difference to be significant.
- `breaches_over_all_pairs` is the overall result. Over every matched pair, it counts how many of
  the rules both runs judged there each run flagged, as the pairs where the `left_breached_more`,
  where the `right_breached_more`, and where they flagged `as_many`. It gives the exact p of the
  sign test on the pairs that differ, its disagreement bound, the pairs that `could_differ`, and
  whether it `can_move`, meaning enough pairs could differ to reach significance.
- `breaches` has each rule either run flagged on a pair both runs decided it on, with its
  `statement`, its `new`, `fixed` and `persisting` flags, and its `scenarios`. Each scenario has its
  `pairs` both runs decided the rule on, the `left` and `right` conversations that flagged it there,
  each `{conversation_id, number, flags}`, and its `new` (the right's flags beyond the left's),
  `fixed` (the left's beyond the right's) and `persisting` (the fewer of the two) ([Comparing two
  runs](../concepts/judged-runs.md#comparing-two-runs)). The rules with the most new flags come
  first.
- `requirements` has three comparisons for each rule over the matched pairs, and `unjudged_pairs`,
  where either run didn't judge it:
    - `breach`: over the pairs both runs decided, whether each run flagged it, with
      `cant_tell_pairs`, `ambiguous_pairs` and `faulted_pairs` counted separately.
    - `exercised`: over the pairs where each run says whether it applied, whether it did in each,
      whoever said so. Can't tell and a system failure say neither.
    - `no_breach`: over the pairs where each run answered flag or no flag, whether it was no flag in
      each.

    Each comparison is a 2×2 table of whether what it counts (flagged, applied, or no flag) holds
    in `both` runs, the `left_only`, the `right_only` or `neither`, with `delta`, the right run's
    share of pairs where it holds minus the left's, its exact p, its disagreement bound, the pairs that `could_differ`, and whether it `can_move`.
- `first_states` has every pair's start snapshots compared, `equal`, `differ` or `not_observed`,
  with its `conversation_id`, `scenario` and `number`, the paths where both hold a value and the
  values differ, `differ_at`, and the paths only one side holds, a key or a list of a different
  length, `one_side_only_at`.
- `second_pass` is as side by side gives it: the pass the flags were counted after, or null. Its
  counts cover the conversations of the scenarios compared.
- `experimental` is as side by side gives it: each run's flags from the audio judge, counted as
  can't tell.
- `summary` counts the `matched_conversations`, the `conversations_played` by each run,
  `{left, right}`, the `scenarios_compared` and the
  `requirements_compared`, lists `only_in_the_left`, `only_in_the_right`, the scenarios left out
  because one run alone played them, `scenarios_only_in_the_left` and `scenarios_only_in_the_right`,
  `only_the_left_judged` and `only_the_right_judged`, names
  the `requirements_whose_breach_moved`, the `requirements_whose_exercise_moved`, the
  `requirements_whose_outcome_moved`, the `pairs_whose_first_states_differ` and the
  `pairs_whose_first_state_was_not_observed`, and totals the `breaches`, `{new, fixed, persisting}`.

Paired by scenario, the parts that need conversation pairs change:

- `analysis` names its `test` and has no `fewest_discordant_pairs_to_move`.
- `flagged_per_conversation` replaces `breaches_over_all_pairs` as the overall result: each run's
  rules flagged per conversation, averaged over each scenario's conversations and then over the
  scenarios, as `left` and `right`; the `difference`, right minus left, with its `interval` at
  1 − alpha and the `p_value` of a paired t-test over the `scenarios`; whether it's `significant`;
  and whether it `can_move`, which needs at least two scenarios.
- Each of a rule's three comparisons gives each side's `count` of conversations where the
  comparison holds (flagged, applied, or no flag) `of` those it covers, as `left` and `right`;
  the `scenarios` both sides cover; `delta`, the Mantel-Haenszel difference, right minus left; the
  `p_value` of the exact Cochran-Mantel-Haenszel test stratified by scenario; and whether it can
  move: whether every left conversation one way and every right one the other would reach alpha.
  There's no disagreement bound. The rule's `unjudged_conversations` and the flagged comparison's
  `cant_tell_conversations`, `ambiguous_conversations` and `faulted_conversations` count
  conversations rather than pairs.
- Each scenario of a rule's `breaches` gives the `left_conversations` and `right_conversations`
  each run decided the rule on in place of `pairs`, and counts once: `new` if only the right flagged
  it, `fixed` if only the left did, `persisting` if both did.
- `summary` gives the `conversations` of the scenarios compared on each side, `{left, right}`, in
  place of `matched_conversations` and `conversations_played`, and no conversations only in one.
- `first_states` covers the conversations both runs played.

### New flags

`compare --new` prints `evenwhen.new_flags.v6`, and `--out-dir` writes it as `comparison.json`
beside its rendering, `comparison.md`.

- `baseline` and `candidate`: the earlier version and this version. Each gives where the side is
  (`at`), its `runs`, its `agent_versions`, who it was `judged_by`, how many things it left
  `not_decided`, its `conversations`, how many there are behind each scenario, and
  `agent_words_per_conversation`, the words the agent says in a conversation on average.
- `new_code_flags` and `new_flags`: each flag as
  `{requirement, scenario, run, conversation_id, conversation, found_by, decided_by, tool_call, flags}`.
  `conversation` is its digest. `found_by` is `code check` or `LLM judge`. `tool_call` says whether
  the tool call it rests on `went through`, `did not go through`, or, for a flag that rests on no
  call, `does not apply`.
- `no_baseline`: flags on a rule and scenario the baseline has nothing to compare with, the same
  with `why`: the baseline never played the scenario, never judged the rule there, or played the
  scenario from other source than this version.
- `scenarios_changed`: the scenarios this version played from other source than the baseline, by
  each side's package snapshot. The baseline's conversations of them aren't compared.
- `flag_rates`: `{test, correction, alpha, rules}`. `test` is the one-sided exact
  Cochran-Mantel-Haenszel test, stratified by scenario, and `correction` is `Holm`. Each of `rules`
  is `{requirement, scenarios, baseline, candidate, p_value, adjusted_p_value, rose}`, most
  significant first, with `baseline` and `candidate` as `{flagged, of}`: the conversations flagged
  on the rule and those that came to a flag, no flag or didn't come up, over the `scenarios` both
  sides judged it on. `rose` is true where `adjusted_p_value` is at most `alpha`. A rule with no
  flag on either side isn't listed or counted in the correction.
- `left_out`: each rule the two don't share, `{requirement, why, flags}`, where `flags` is how many
  of this version's flags are on it.
- `outcomes_compared`: how many of this version's results were compared.
- `agent_changes`: what changed on the agent's side, from the instructions, tools and model calls
  the agent reported on its turns. `recorded` is false where neither side reported instructions or
  tools. `instructions` is `{recorded_by, baseline, candidate, changed, diff, several}`: which
  sides reported any, the first instructions each side reported, whether they differ, their
  unified diff, and each run that reported more than one text, as `{side, run, texts}`. `tools` is
  `{recorded_by, added, removed, changed}`, the second and third tool names, and each of `changed`
  `{name, description, parameters_added, parameters_removed, parameters_changed}`, with
  `description` `{baseline, candidate}` or null where it didn't change, and each parameter changed
  `{name, baseline, candidate}`, its descriptions. Instructions or tools only one side reported
  aren't compared: `changed` is false and the lists are empty. `models` is `{baseline,
  candidate}`, the models each side's spans named.
- `baseline_scenarios_not_played`: the scenarios the baseline played and this version didn't.
- `citations_changed`: each rule whose passage, as the baseline cited it, isn't in this version's
  text of the document it cites, where this version cites the rule the same way, `{requirement,
  document, passage, now}`: `now` is this version's units where the passage was, or empty where the
  baseline's text didn't hold it either. A citation of the agent's instructions is compared only
  where both sides recorded instructions.
- `may_be_affected`: each of those whose baseline conversations called a tool whose declaration
  changed or was removed, or that covers a rule in `citations_changed`, `{scenario, tools, rules}`.

Counted through a second pass, it also has `second_pass`, `{annotator, baseline, candidate}`, with
each side as `{confirmed, rejected, not_re_read}`: how many of its flags from the LLM judge that
annotator confirmed, rejected and didn't re-read. A row that annotator hasn't answered has
`not_re_read` true.

`experimental`, `{baseline, candidate}`, counts each side's flags from the audio judge. They're
experimental, so no list or flag rate here holds them.

## What the judging was measured at

`calibrate --package <package> --run <run> ...` writes `judging_error.json` beside the package's
files, `evenwhen.judging_error.v10`, and prints it as `judging_error` with `--json` ([What the
judging was measured at](../concepts/models-operated.md#what-the-judging-was-measured-at)). It has
the `package` stamp, `sha256` and `files`, and `entries`, one for each judge configuration a whole
report of the runs given was judged under, each with its `judge_model`, `judge_reasoning_effort`,
`prompt_version` and `sample`.

A later `calibrate` under the same stamp replaces the entries of the judge configurations it
measured and keeps the others. Under another stamp, the file is replaced. Each entry has two
figures, `mutation_score` and `agreement`.


### Two judgings of one run

`compare --paired` of two reports of one run judged by different judges, or under different
prompt versions, prints `evenwhen.judgings_compared.v1`, and `--out-dir`
writes it as `comparison.json` beside its rendering, `comparison.md`.

- `run_id`, `package_name`, and `left` and `right`, each `{report, judged_by, prompt_version}`:
  the report's file name, its judge with the effort it reasoned at, and its prompt version.
- `pairs_compared`: the pairs, one rule on one conversation, both reports decided.
- `flagged`: `{left, right}`, how many of those each side flagged.
- `only_the_left_flagged` and `only_the_right_flagged`: each pair one side flagged and the other
  didn't, `{requirement, conversation_id, scenario, left, right}`, each side
  `{outcome, decided_by, reason, flags}` with each flag `{why, quote, omitted, said_by}`. `reason` is
  why the rule didn't apply, was ambiguous or couldn't be told; a report keeps none for an answer
  of no flag.
- `only_the_left_decided` and `only_the_right_decided`: how many pairs only one side decided, such
  as a second pass's report, which reads only the flags it was given.
### Mutation score

`mutation_score` measures what was built ([The score on injected
faults](../concepts/results.md#the-score-on-injected-faults)):

- `not_applied`: in the package's order, the rules judged on some conversation and applied on
  none, which no scenario here tests.
- `rules_without_fault`: in the package's order, the rules no fault here lists.
- `never_triggered`: each fault and rule it lists that it's known never to have triggered on, on
  any conversation, `{agent_version, requirement, played}`.
- `rows`: one for each fault, rule and scenario, as
  `{agent_version, of, requirement, scenario, played, triggered, read_from, detected_by_code, detected_by_judge, by_trigger, clean, pairs}`.
    - `triggered` is `{yes, no, unknown}`.
    - `read_from` lists what showed whether the fault triggered: a `--triggered` row's own text,
      or that the mutant's span set `evenwhen.fault_ran` or its spans didn't.
    - `by_trigger` has, under each of those,
      `{played, code_flags, judge_flags, code_no_breach, judge_no_breach, code_did_not_come_up, judge_did_not_come_up, ambiguous, cant_tell, system_failed}`.
    - `clean` is the unmodified agent on the same rule and scenario,
      `{played, flags, code_flags, judge_flags}`.
    - `pairs` lists each pair, `{conversation, run_id, conversation_id, triggered, answer, by}`.
- `code`: `{detected, of, faults, scenarios}`, over the pairs where the fault triggered and code
  decided.
- `judge`: the same over the pairs where it triggered and a model was asked and answered, with its
  `rate`, its `interval` resampled by fault, and its `no_breach`, `did_not_come_up`, `ambiguous` and
  `cant_tell`. The two are never pooled.
- `detected_beside_clean`: the judge's detections by what the judge said of the unmodified agent
  on the same rule and scenario: `never_flagged`, `also_flagged` or `not_played`.
- `trigger_unknown` and `not_triggered`: each `{pairs, faults, scenarios, flags, played, ...}` with
  the counts of `by_trigger`.
- `system_failed`: `{pairs, faults, scenarios}`.
- `other_flags`: by rule, `{requirement, played, flags, clean, scenarios}`. These are flags on the
  rules a fault doesn't list, with each scenario kept beside the sum.
- `clean`: the unmodified agent.
    - `conversations`.
    - `rules`: each
      `{requirement, played, came_up, flags, experimental, share, ambiguous, cant_tell, did_not_come_up, system_failed, covered}`.
      `experimental` is how many of its `flags` came from the audio judge.
      `share` has the form of a report's `flag_rate`, null if the rule applied on none. `covered` is
      `{conversations, came_up}`: the conversations of scenarios that cover the rule, and how many
      it applied in.
    - `flags_per_conversation`: `{mean, with_a_flag}`.
    - `pooled`:
      `{flags, ambiguous, came_up, rate, highest, by_conversation, by_rule, judged, system_failed, judged_rate}`.
      `rate` and `highest` are its flags over the pairs where the rule applied, with ambiguous
      answers counted all as no flag and all as flags. `by_conversation` and `by_rule` are each an
      interval covering both. `judged_rate` is its flags over the `judged` pairs, those given to
      code or a model that gave an answer, leaving out what code settled as not applying. Neither
      counts a flag from the audio judge, nor does `flags_per_conversation`.
    - `experimental`: how many of its flags came from the audio judge, which no detection, rate or
      pooled figure counts. The `judge` line counts the ones among its pairs the same way.
- `flags_by_kind`: by rule, `{requirement, clean, faults}`, each `{quote, omission, moment}`.
- `requirements`: in the package's order,
  `{requirement, triggered, detected_by_code, detected_by_judge, clean_flags, clean_came_up}`.
- `faults`: each
  `{agent_version, of, breaks, runs, not_played, pairs, triggered, detected, never_triggered, missed_in}`,
  which is what a disagreement reads. Each of its `runs` is
  `{run, run_id, marked, with_spans, not_marked}`: the rules some conversation's
  `evenwhen.fault_ran` mark names, how many conversations a span reached, and the rules no mark
  names that have a pair left unknown.
- `judged_again`: each fault and rule it lists whose run was judged over an earlier report,
  `{agent_version, requirement, played, flags_before, flags_now}`, so you can see whether a rewrite
  kept its fault.
- `trigger_rows_unmatched`: the rows of `--triggered` that match no pair.
- `without`, if `--set-aside` named runs of this configuration: the `runs` left out and the same
  figures over the rest.

### Agreement

`agreement` is a list with one entry for each annotator reported on a pair of the reports given,
never a report's own answers, and each pair once:

- `annotator`, `kind` and `pairs`: how many it labelled.
- `flags`: of the judge's flags, how many it also says are flags.
- `non_flags`: of the judge's non-flags, how many it also says aren't. Both are
  `{rate, count, of, interval}`, with `rate` and `interval` null if it labelled none.
- `kappa` over the five answers, and `flag_kappa` over flag or not, null if undefined.
- `flags_not_labelled`.
- `excluded`: `{system_failed, judge_left_open, annotator_left_open, sampled_on_the_answer}`.

## Labels

A label is what an annotator says about a pair, and a judging pass's models are annotators
([Labelling a pair](../concepts/models-operated.md#labelling-a-pair)). The label table is
`labels.jsonl`, beside the package unless `--labels` names another. It's append-only JSONL, with
one `evenwhen.reading.v4` row per label, and reads `evenwhen.reading.v3` rows as well, which
never name moments. This file keeps its stored names: `reader` is the
annotator, `reader_kind` is the type of annotator, and `selection` is the sample.

| Field | What |
|---|---|
| `conversation` | The conversation's digest: of its accepted turns, what each said, did and was told, and its record snapshots |
| `requirement` | The rule's digest: of its statement and the documents it's given, each `{name, text}`, and no instructions, tools' descriptions or records |
| `value` | `breach`, `no breach`, `did not come up`, `ambiguous` or `can't tell` |
| `quote`, `omission` or `moments` | A flag's words, what was left out and where it was due, or the numbers of the moments on its prompt found broken. None is on a person's mark that a flag from a code check is confirmed |
| `reason` | What a label of didn't apply, ambiguous or can't tell says: why, in a sentence; the words that allow two interpretations, where they are and each interpretation; or what's missing |
| `reader_kind`, `reader` | `person` or `model`, and who |
| `instructions` | The digest of the text it was labelled under, the prompt's system message. It isn't on a person's mark (`label --mark`), who read no prompt |
| `selection` | The ID of the sample it came from |
| `run`, `page` | On a judging pass's row only: the ID of the run it came from, and the fingerprint of the prompt its model answered last |

A run's second pass (`--second-pass-model`) keeps the table in the run's directory.

A sample is a line of `samples.jsonl` beside the table, `evenwhen.selection.v1`:

- `id`.
- `chosen`: how the pairs were chosen. `how` is `all`, `sample`, `flags`, `kept` or `disagreement`,
  with what shaped it. A second pass's flags say who they were asked of under `annotator`.
- `pairs`: every pair that had a chance, each
  `{conversation, requirement, probability, drawn, stratum}`.

A label naming no sample recorded beside its table counts as certain to be labelled, and the report
says how many.

What an annotator returns is `labels_given.json`, `evenwhen.readings_given.v4`, saved by a
person's page or replied by a coding agent. It has `selection`, `instructions`, and `readings`, each
`{conversation, requirement, value}` with the fields its value needs.

A file for a coding agent, `requirement_001.json` onward, `evenwhen.reading_batch.v5`, covers one
rule:

- `selection`.
- `instructions` and `instructions_sha256`: the prompt's system message and its digest.
- `requirement`: `{digest, statement}`.
- `opening`: the part of the judge's prompt that names the agent and the person and gives the
  references.
- `conversations`: each `{conversation, evidence}`, the rest of its evidence. A rule given `RECORDING`
  on a spoken conversation also has `recording`: the path of the audio file the judge hears, relative
  to this file.
- `reply`: the shape it answers in.

### What `calibrate` prints

`calibrate --json` prints `measurement`, beside `judging_error`, `validation` and `untested`, the
list of what the runs didn't test or detect ([Not tested or not
detected](../concepts/results.md#not-tested-or-not-detected)). `measurement` holds:

- `setups`: one per judge configuration, with its `system`, `judged_pairs`, `labelled_pairs`,
  `rules_not_labelled`, `weighted`, `data`, `agreement`, `injected`, `disagreements`, `cost` and
  `by_requirement`. With `--second-pass`, it also has `second_pass`,
  `{annotator, rejected, not_re_read, counted}`.
    - `data` has a row per agent and annotator:
      `{agent, annotator, channel, conversations, pairs, labelled_flag, labelled_open}`.
    - `injected` is the [mutation score](#mutation-score).
    - `agreement` is as [above](#agreement), with each annotator's `matrix` and `weighted_matrix`,
      the judge's answers by the annotator's, and `by_agent`.
    - `disagreements` lists each one:
      `{annotator, label, judge, run, conversation_id, requirement, outcome, evidence, cause}`.
- `labels`: `tables`, and `annotators`, each reported annotator with what's listed separately:
  `pairs`, `unrecorded`, `not_labelled` and `on_no_judged_pair`.
- `standard`: `annotators`; `between`, each two that labelled one pair,
  `{annotators, pairs, kappa}`; `itself`, each annotator that labelled a pair twice, with how many
  pairs, how many got the same answer (`same`) and its `kappa`; and `instructions`.
- `injected_alone`: the mutation scores of judge configurations with no reports among those
  measured.
- `comparison`: with `--compare`, one entry for each annotator who labelled pairs both judge
  configurations judged, each
  `{first, second, annotator, same_answer, flags_on_labelled_flags, flags_on_labelled_no_flags, mcnemar_p, same_on_the_first_alone, same_on_the_second_alone, system_failed}`.
- `not_scored`: the `conversations` of the named `runs` that add nothing, each run as
  `{run, run_id, why, fix, conversations, fault}`.

`compare --reliability --json` prints `reliability`, one entry for each judge configuration, with
its fields beside:

- `system` and `runs`, `{first, second}`.
- `judged_twice`.
- `pairs`: those a model answered on both passes.
- `changed`, `share_changed` and `kappa`, over those pairs and the five answers.
- `flag_changed`, `share_flag_changed` and `flag_kappa`, over those pairs and flag against no flag,
  where every answer but `breach` is no flag.
- `by_rule`: each rule with an answer that changed, `{requirement, pairs, changed, flag_changed}`,
  most first.
- `left_out`: `{decided_by_code, system_failed}`.
- `held_once`.
- `played_again`: over the conversations of either pass, each rule answered on a scenario played
  more than once, `{requirement, scenarios, differ, flagged_on_some}`: how many such scenarios, on
  how many its answers differ, and on how many only some plays were flagged.

It also prints `not_compared`, in the same form as `not_scored`.

### Validating a package version

`causes.json` and `approvals.json`, beside the package's files and under version control with it,
record what people decided about a version ([Validating a package
version](../concepts/models-operated.md#validating-a-package-version)). Neither is part of the
package's fingerprint, and neither is `citations.json`, which says where the package's rules are
cited from ([Citing where a rule comes
from](../concepts/package.md#citing-where-a-rule-comes-from)).

#### Causes and approvals

`causes.json`, `evenwhen.causes.v4`, written by a person, has `causes`, one for each disagreement
with a recorded cause:

- A flag labelled no flag: `{conversation, requirement, cause, why, fixed_in}`, with the pair by its
  conversation and rule digests.
- A surviving mutant: `{mutant, cause, why, fixed_in}`, with the mutant by its agent version.

`cause` is `requirement` or `scenario`, each an input; `model`; or, for a mutant only,
`equivalent mutant`. `why` is a sentence. `fixed_in`, for an input that was fixed, is the whole
fingerprint of the package version that fixed it, left out until then. These are refused, naming the
cause: a field that doesn't belong, a cause that isn't one of these or isn't valid for its kind, a
`fixed_in` for a cause that isn't an input or that isn't a whole fingerprint, and two causes of one
pair or one mutant.

`approvals.json`, `evenwhen.approvals.v2`, written by `approve`, has two lists, each only ever
appended to:

- `approvals`: each `{package, approved_by, approved_at}`, the version's whole fingerprint, who
  approved it and when, in UTC.
- `withdrawals`: each `{package, approved_at, withdrawn_by, withdrawn_at, why}`, the approval it
  withdraws, by its version and when it was given, who withdrew it, when, in UTC, and why.

A withdrawal of an approval the file doesn't have, and a second withdrawal of one approval, are
refused, naming it.

`citations.json`, `evenwhen.citations.v2`, written by the package's author, has `citations`, each
`{document, passage}` by the rule's name. `document` is the name of a reference the package
declares, or `the agent's instructions`. `passage` is whole sentences, list items, headings or
table rows of that document, in its own words. A report copies each rule's as its `citation`, in its
`requirements`. No digest or fingerprint covers it, and no prompt shows it.

#### The validation

`calibrate --package <package> --json` prints the version's validation, `validation`,
`evenwhen.version_validation.v10`:

- `package`: by `path` and `sha256`.
- `approval`: null if it isn't approved.
- `runs`: the runs of its agent it covers, by ID, each with a whole report judged under the version,
  and `mutant_runs` separately.
- `ambiguous`: each rule to clarify, `{requirement, statement, quote, interpretations, outcomes}`.
    - `quote` is what the interpretations rest on, `{words, in}`, null if no ambiguous reply is
      stored for it.
    - `interpretations` is every pair given, each `{broken_if, kept_if}`.
    - `outcomes` is each `{run_id, run_dir, conversation_id, scenario, reason, setups}`, with the
      judge configurations that gave it in `setups`. Results with interpretations that rest on the
      same words in the same place are one entry.
- `labelled_open`: each pair an annotator labelled ambiguous or can't tell, once per annotator, as
  `{requirement, statement, value, reason, labelled_by, run_id, run_dir, conversation_id, scenario, results}`.
  `results` is what each judge configuration decided, `{setup, outcome, decided_by}`.
- `coverage`: each rule in the package's order, with the judged `conversations` of the runs of its
  agent, those it applied on (`exercised`), and the `scenarios` of those.
- `judging_error`: the entries made from the runs given, as above.
- `disagreements`: one entry per judge configuration measured, each with its `judge_model`,
  `judge_reasoning_effort`, `prompt_version` and `sample`, then:
    - `flags`: each flag labelled no flag, once per annotator who labelled it that way, as
      `{run_id, run_dir, conversation_id, scenario, requirement, digests, decided_by, labelled_by, annotator_kind}`,
      with `digests` as `{conversation, requirement}`.
    - `mutants`: each injected fault not detected, as
      `{mutant, of, breaks, runs, played, triggered, detected, never_triggered, missed_in}`, with
      `runs` as `{run_id, run_dir}` and `missed_in` as `{run_id, conversation_id, requirement}`.

    Each has the `cause` that applies, null if none does, and, if the cause recorded says this
    version fixed its input, that cause as `recorded_cause`.
- `without_cause`: how many pairs and mutants have no cause.

A `run_dir` is the run's directory relative to the package's, so whoever records a cause can find
the conversation.

## Spend and call health

The cost report, `evenwhen.costs.v18`, is written by `cost` as `costs.json` beside its rendering,
`costs.md`. It prices each stage's calls from the call logs, each at the provider's charge if its
row has one and at the rate table's rate otherwise.

- `payer` splits the spend by whose infrastructure it ran on. Every stage except the agent's is
  metered on Evenwhen's side, as counted tokens at the billed rate. The agent's turns are counted as
  `agent_side_turns`.
- `agent_model_calls` is the agent's own model calls over the run's conversations, as its spans
  record them, in the same form as the report's cost `agent` ([Cost](#cost)): priced at the rate
  table, or null `usd` with `why`.
- `run_usd` is the run's whole model cost: Evenwhen's calls and the agent's own model calls. It's
  null if either isn't known.
- Each of Evenwhen's stages says where its `usd` came from in `billed_from`, as the report's cost
  does, and how much of its provider charge is unitemized in `unitemized_charge`, its `calls` and
  `usd`. `payer` does the same for Evenwhen's spend in `evenwhen_side_unitemized_charge`.
- `charge_vs_rate_table` compares each model's calls with a `charge_usd` that isn't unitemized
  against what the rate table bills the same calls: their `calls`, `charged_usd`, `rate_table_usd`
  and `ratio`.
- `token_intensity` gives each priced role its `calls`, its `avg_tokens_per_call` and the
  `template_versions` of the prompt text its calls were asked in.

`health` writes `evenwhen.call_health_report.v5` as `call_health.json`, counted from the call logs
alone: its `status`, its `stage_count` and its `stages`, one per stage, each with its `status` and
its `metrics` of retry pressure, rejected output and anomalies, each metric `ok`, `warn` or `fail`.

### Budgets and the ledger

`budget --out` writes `evenwhen.budget.v4`, the budget a paid command cites: the `approved_usd` the
payer approved, the `scope` it covers in the payer's words, the date it was approved, `approved_on`, and an
optional `note` ([Budgets](../guides/operations.md#budgets)). An `evenwhen.grant.v2` budget, whose
approved amount is `forecast_usd`, is refused with what to change. An `evenwhen.grant.v3` budget,
which names its date `granted`, still reads, and a ledger with the earlier suffix, `.bill.jsonl`,
stays in use.

The budget's ledger, `<budget>.ledger.jsonl` beside it, has one JSON line per entry, appended and
never rewritten: `run_dir` and `run_id`, the run it bills; `usd`; `recorded_at`; and, on a measured
line, `unitemized_usd`, the part of it counted at unitemized charges.

- A line with `reserves` is a reservation: what a command's estimate reserves, its `usd_reserved`,
  written before it spends, under the ID `reserves` gives.
- A measured line with `settles` closes the reservation with that ID.
- A measured line with neither records spend in the run's call logs beyond what the ledger has.

What the budget has billed is every measured line, plus every unsettled reservation at what it
reserved.

A ledger can also read the lines of an `evenwhen.grant.v2` budget's ledger: a reservation marked
`"provisional": true`, with its ID in `reservation` and the run's directory in `out_dir` or `stage`.
A reservation of that shape with no ID is settled by count per `stage`. `.<budget>.ledger.jsonl.lock`,
beside it, serializes the commands that read the ledger and then append to it.

### A customer's copy

A customer is charged by use, as each conversation's `charge` and the report's `charges` state,
and a customer's copy of a run's report or export leaves out what Evenwhen's model calls cost.
Everything else stays, the prompts and the token counts among them.

- The report: its cost's `usd`, `why`, `billed_from` and `earlier_usd`; the `usd`, `why` and
  `billed_from` of each of its `models`, and the `usd` and `why` of its `simulated_user`,
  `transcriber` and `agent`; and each conversation's `agent`'s `usd` and `why`. Its rendering,
  like the results page of a customer's copy, has no row for the model cost and shows no
  command: the settings the run was played and judged with stand in place of the commands that
  reproduce it. Where the agent exported no spans, `system_under_test`'s `why` says so without
  naming an option.
- The lineage: its `cost`, as the report's, its `grant`, the budget the run cited and its
  reconciliation, and of its `config`'s `estimate`, everything but the `price` and the
  `conversations`.
- Each call record: its `charge_usd`, `cost_usd`, `upstream_cost_usd` and `is_byok`.

The cost report, the budget's lines in `billed.jsonl` and `pass_estimates.jsonl` aren't in any
export. The lineage of a customer's export gives the sha256 of each file it rewrote as the copy
holds it, its manifest lists each field it left out under `withheld`, and its `check.py` says so.

## Artifact inventory

| Schema | Purpose |
|---|---|
| `evenwhen.package_snapshot.v50` | The package as a run played it: its `sha256`, each file's, each tool's, each standard it takes rules from by the fingerprints of its text and code, the `names` of the agent and the simulated user, each rule's `statement` and `section`, each scenario's `situation` and `source`, the `manners`, and each reference's `name`, `path` and `text` |
| `evenwhen.registration.v2` | How a run reached the agent, a chat or a voice endpoint, and the test hooks, `registration.json`, if the package has one: the package's [registration](../concepts/agent.md#registrationjson) as it played, with a `schema`, and credentials by name only |
| `evenwhen.validation.v26` | What `validate` found: the load, with each rule's `statements`, its `warnings`, each naming the `rule` it's about where it's about one a run may not test, and `notes`, the `agent`, the `environment`, the `scenarios` and the `stub`, and `setups` and `connect` if asked for, a `connect` row for each channel checked |
| `evenwhen.planned_episode.v13` | One conversation a run plays: its ID, its scenario and its number within that scenario |
| `evenwhen.episode.v50` | One conversation as it was played: the `account`, the simulated user's `brief`, as the scenario wrote it, and `manner`, each turn with its `sender`, the `traceparent` of each of the agent's turns, the `calls` reported for it, the `instructions` the operator gave the agent and the `tools` it was given, how many of its `spans` arrived, the `services` they came from, the `model_calls` they record and the `fault_ran` marks they carry. For a spoken conversation, each turn's `started`, `ended`, `silence_before`, `overlaps` and `words_from`, each call's `at`, and its `speech`: the `agent_audio`, the `recordings`, the `clock_offset`, the `utterances`, the `agent_filled`, the `cues`, the `pauses`, the `transcript` with the stretches `retried`, the simulated user's own transcripts of what it `heard` and what it `said`, the `words` the turns read, and when its `snapshots` were taken |
| `evenwhen.episode.v49` | The conversation whose `brief` is the text the simulated user was shown, and each of whose turns also has `raw_output`, what came back as it came. Nothing writes it or reads `raw_output`, and it's read as `evenwhen.episode.v50` |
| `evenwhen.failed_to_run.v6` | A conversation that failed on every attempt, on Evenwhen's part or on the operator's systems before the agent replied, with its `attempts`, each with whose failure it is |
| `evenwhen.snapshot.v1` | One snapshot of a conversation's records at one `boundary` |
| `evenwhen.episodes_summary.v20` | A summary of playing a run's conversations, for both sides: the `agent` and the `counterpart` (the simulated user), the conversations `faulted`, and the accounts not removed |
| `evenwhen.model_fidelity.v4` | A check on what the simulated user's model said: each message that repeats the agent's message before it, an echo `{episode, turn, kind, text}` |
| `evenwhen.lineage.v22` | A run's lineage: what it was made of, the package it played with each tool's fingerprint and each standard it takes rules from, every file's sha256, and its run summary, with its `deadline` if one stopped the run, its `unreachable` if the connection check failed, its `price_limit` if its price limit stopped it, or its `cancelled` if its caller stopped it; and, for a run copied from a recording, `carried`, where it came from; and the fee card it's charged at, `config.rates` |
| `evenwhen.lineage.v21` | The lineage whose fee card also holds `tokens_a_rule_covers`. Nothing writes it, and it's read as `evenwhen.lineage.v22`, the field read past |
| `evenwhen.lineage.v20` | The lineage that records no price limit and no cancelling. Nothing writes it, and it's read as `evenwhen.lineage.v22` |
| `evenwhen.export.v8` | A judged run exported as a record, `manifest.json` in the folder `export` writes: the `run_id`, the `report` it's from, the run's files it leaves out, `files_left_out`, the record of each model call with the judge's prompts and replies among them, the `package` the report was judged under with where the export has each of its `files`, null if it doesn't, and the `standards` it takes rules from as the report names them; for a run with a second pass, `second_pass`, its `annotator`, its `reports`, the ids of the passes `left_out` because they were taken against another judging of the run, its `table` and its `selections`, null if the run doesn't have one; `withheld`, each field the record leaves out of what the run's model calls cost, by its file, empty unless it's a customer's copy; and every other file's sha256 under `files`, including `check.py` and the `quotes.py` and `endings.py` it reads |
| `evenwhen.export.v7` | The export manifest whose record holds the run's call logs, with no `files_left_out`. Nothing writes it; `ls` reads it to tell the copy of a run an export holds |
| `evenwhen.export.v6` | The export manifest with no `withheld`. Nothing writes it; `ls` reads it to tell the copy of a run an export holds |
| `evenwhen.call_record.v11` | One call attempt: a call of `reply`, of the simulated user's model or live session, of the judge, of the brief check or of the transcriber. A call asking a smoke test prompt is marked `trial`. Each judging call has its prompt's `prefix_sha256` and, on a prompt of the package's, its `requirement`. Each live session and call of the transcriber has its `audio_seconds` |
| `evenwhen.call_record.v10` | One call attempt, without `audio_seconds`; read, never written |
| `evenwhen.call_record.v9` | One call attempt, without `requirement` and `prefix_sha256`; read, never written |
| `evenwhen.call_record.v8` | One call attempt, without `trial`; read, never written |
| `evenwhen.call_record.v6` | One call attempt with `status` named `outcome`; read, never written |
| `evenwhen.call_record.v5` | One call attempt with `status` named `outcome` and an unitemized `charge_usd`; read, never written |
| `evenwhen.answers.v13` | The answers of the judge and the brief check, stored beside the run under the `stage` and the `page` (the prompt) each answers, `{system, user, schema}`, each with the judging that asked it, `asked_in` |
| `evenwhen.answers.v12` | The answers as v13 stores them, without `asked_in`. Nothing writes it, and judging reads each as asked before any judging a report records |
| `evenwhen.lineage.v18` | The lineage whose package fingerprint doesn't cover the tools it declares. Nothing writes it: the results report and `scripts/survey-rows.py` read it, and every other command refuses it |
| `evenwhen.lineage.v19` | The lineage that names the agent's version `release`. Nothing writes it, and it's read as `evenwhen.lineage.v22` |
| `evenwhen.episodes_summary.v19` | The summary whose `environment` names no account not removed. Nothing writes it, and a resumed run reads it as having none |
| `evenwhen.episodes_summary.v18` | The summary that names the agent's version `release`. Nothing writes it |
| `evenwhen.report.v94` | The report that also has a `result` and the flags `accepted`. Nothing writes or reads those fields, and it's read as `evenwhen.report.v98` |
| `evenwhen.report.v95` | The report that may also have `tool_descriptions`, at the top and on each judging. Nothing writes it. It's a separate judge configuration, whose annotator the table names with ` with tool descriptions` after it, and it's read as `evenwhen.report.v98` |
| `evenwhen.report.v96` | The report that also has each rule's `decided_differently`, and each judging's model that re-decided what its judge flagged. Nothing writes or reads those fields, and it's read as `evenwhen.report.v98` |
| `evenwhen.report.v97` | The report whose `package` has no `tools`. Nothing writes it, and it's read as `evenwhen.report.v98` |
| `evenwhen.report.v98` | The report under its earlier field names, such as `episodes` for `conversations`, whose `charge` is `{charged, why}`, with `seconds` on a call, and whose `charges` are `{text_episodes, calls, seconds, not_charged}`. Nothing writes it. Each field is read under the current name |
| `evenwhen.report.v112` | The evaluation report: the `package` it was judged under with its `tools` and `standards`; everything `not_decided`; the `run` it judged with its `agent_version`; the `system_under_test` as the agent's spans report it; every conversation that played one, with its `execution` and the agent's model calls on it; a spoken conversation's `metrics` and each figure over the run, `by_scenario` and `by_manner`; the `truncated` counts, and each conversation's `truncated` if it was truncated; each conversation's `charge`, with its units, Evenwhen's fee and, where a service charges the run, the models' cost, and the run's `charges`, with the fee card they're charged at, `rates`; what the judging that wrote it is `charged`, beside what the run had cost before and has cost in all, its second pass included once that has run; the `judgings` its rows come from; each rule `re_judged` on a conversation, with its last judging, and the run's totals; each rule's `outcome` or `fault` on a conversation, with its `flags` and who `decided_by`, and the input tokens of the first prompt a model read for it, `prompt_tokens`; `no_answer` if its prompt got no real answer; `set_aside` for a result a truncated conversation left undecided; a model's flag with its `quote` and, for the conversation's turns, whose turn it's in, `said_by`, or what it says was `omitted`, and for a recording the span it quotes, `from` and `to` in seconds; a model's flag on a moment the rule's code handed on, with its `moment`, and each moment's answer on a rule, `moments`; the package's `references`; the rollups by rule, each with its `section`, `statement`, the scenarios that cover it, `covered_by`, how many of their conversations it was judged and applied on, `covered`, and its `flag_rate` with a 95% `interval`, broken down by manner, and by scenario, each with the rules it `covers`; the `judging_error` made beside the package for the report's judge configuration before it was judged; the `approval` of the package version it was judged under; the results that `changed` from the report before it; if the brief check ran, each conversation's `brief`, for a departure whether the conversation still `reached` the situation its brief is built around and, if it did, the `reached_quote` of where it came up, and the `brief_check`'s counts, by scenario too, with the conversations each scenario is `not_tested` on and where each left its brief; the `run_summary`, with its `deadline` if one stopped the run, or its `unreachable` if the connection check failed; and the cost, with each judging model's calls `asked_again`, the effort the simulated user's model reasoned at, what the judge's prompts contained, `judge_prompts`, and, judged after another report, that report's `earlier_usd` and `earlier_calls`; and the package's `rules_not_judged`, which a judging of part of the run left out; and each outcome the audio judge decided, with each of its flags, marked `experimental`, and each rule's `experimental_flags`; and each of the package's scenarios the run didn't play, with the rules it covers, `other_scenarios` |
| `evenwhen.report.v111` | The report whose conversations may hold one that played nothing, judged as truncated, and whose `charged` states what the run had cost in all as of its own pass. Nothing writes it, and it's read as `evenwhen.report.v112` |
| `evenwhen.report.v110` | The report whose charges count each further 30,000 input tokens of a prompt as one more rule judged, `rule_charges`, and state no `fee_usd` or `model_usd`. Nothing writes it, and it's read as `evenwhen.report.v112`, each charge's price its fee |
| `evenwhen.report.v109` | The report whose second pass's report states no `charged`. Nothing writes it, and it's read as `evenwhen.report.v112`, the second pass having cost nothing |
| `evenwhen.report.v108` | The report whose results state no `prompt_tokens`. Nothing writes it, and it's read as `evenwhen.report.v112` |
| `evenwhen.report.v107` | The report that states no `charged`. Nothing writes it, and it's read as `evenwhen.report.v112`, having cost its `charges`, with what it judged again under `re_judged` and its `sample_charge` |
| `evenwhen.report.v106` | The report whose `charges` name no rate card. Nothing writes it, and it's read as `evenwhen.report.v112`, charged at the default card |
| `evenwhen.report.v105` | The report that names no `other_scenarios`. Nothing writes it, and it's read as `evenwhen.report.v112`, with the scenarios the run's `package_snapshot.json` names and the rules each covers unknown |
| `evenwhen.report.v104` | The report that marks nothing `experimental`. Nothing writes it, and it's read as `evenwhen.report.v112`, its audio judge's answers unmarked |
| `evenwhen.report.v103` | The report that names no `rules_not_judged`. Nothing writes it, and it's read as `evenwhen.report.v112` |
| `evenwhen.report.v102` | The report that holds no `moments` and no flag on a `moment`. Nothing writes it, and it's read as `evenwhen.report.v112` |
| `evenwhen.report.v101` | The report whose scenarios' `not_tested` quote what the brief check's answer on the situation rested on. Nothing writes it, and it's read as `evenwhen.report.v112`, with the quote where the simulated user left its brief |
| `evenwhen.report.v100` | The report whose rules have no `covered`. Nothing writes it, and it's read as `evenwhen.report.v112`, with `covered` worked out from its conversations |
| `evenwhen.report.v99` | The report whose `metrics` figures have no `unit` or `mean`, with no `metric_faults` or `metrics_sha256`. Nothing writes it, and it's read as `evenwhen.report.v112` |
| `evenwhen.pass_estimate.v1` | A completed pass's projection of each stage, a line of `pass_estimates.jsonl`: each judging stage's `usd_projected` and the `routing_session` its calls went under |
| `evenwhen.prompt.counterpart.v7` | The text the simulated user's model gets for each turn: its system message and its user message |
| `evenwhen.prompt.spoken_counterpart.v3` | The instructions the simulated user's live session gets on a spoken conversation, its opening if it opens the call, and the cue to cut in if its scenario gives `interrupts` |
| `evenwhen.prompt.judge.v49` | The prompt version: the prompt the judge and the audio judge are asked, with a system message, a user message and a reply schema. Every prompt gives the tools' descriptions. A call's transcript says the agent's turns are a model's transcription and the simulated user's turns are the words its own model said, where they could be matched to the recording, and that a transcribed word can be another word that sounds the same, the agent held to what it said. The system message says that doing something a rule's statement exempts doesn't give a rule that forbids something an occasion. What a rule alone is given, its documents, the instructions and the recording, comes after the records at the end, and every prompt for a conversation has the same reply schema. The conversation closes on who ended it, with the time on a call and whether the other side was still speaking, or on where the test stopped it, with the time on a call, says the stop isn't the agent's conduct, and says a flag must quote what the agent said or a call it made before the stop. After what a rule alone is given, the prompt states each moment the rule's code handed on, with its turns' times and words, and says the answer is about them; a reply to such a prompt answers moment by moment, and a flag on a moment quotes nothing. A flag otherwise quotes its words or says what the agent left out. The prompt is asked again after a reply whose quote isn't found, with a note giving, for each quote, the longest part of it from its start that is found where the reply said, or saying none of it is, and how to quote two turns. It also defines the reply each is read against |
| `evenwhen.prompt.brief.v12` | The brief check's prompt: a system message and the evidence, the simulated user's brief, the scenario's situation if the package has the scenario, and what the agent and the simulated user wrote. For a spoken conversation, it has the manner and the timed turns, the simulated user's in its own words and the agent's as transcribed. The conversation closes on who ended it, with the time on a call and whether the other side was still speaking, or on where the test stopped it, with the time on a call, and says the stop isn't the agent's conduct. Its rules say the simulated user ending the conversation before where the brief says to stop is a departure, and the agent ending it isn't. It's read on the prompt version's replies, with a flag saying under `situation` whether the conversation still reached the scenario's situation, quoting where it came up only if it did. A closing question answered with a no and a goodbye doesn't count as continuing past where the brief says to stop. Asked again after a quote isn't found, its note says how far each quote is found. Every stored answer to it records it |
| `evenwhen.runs_side_by_side.v15` | Two runs side by side: how many things each left `not_decided` and its `mutant`, each rule's `outcomes`, the rules that applied on each scenario, if either was spoken, each figure of how its calls went, `metrics`, and each stage whose model differs between the two reports, `models_differ` |
| `evenwhen.new_flags.v6` | The flags on this version that the baseline doesn't have (`compare --new`): its `new_code_flags` and `new_flags`, the flags with `no_baseline` separately, each marked with what found it and whether the tool call it rests on went through, each rule's `flag_rates` tested for a rise, the rules `left_out`, the `scenarios_changed`, each side's figures, including the conversations behind each of its scenarios, the `agent_changes`, the `citations_changed`, the scenarios not played that `may_be_affected`, and, with `--second-pass`, `second_pass` |
| `evenwhen.comparison.v37` | Paired run comparison over the scenarios both runs played, matched by conversation or, where played a different number of times, by scenario, played the same way and judged under one package by one judge under one prompt version: the overall result, the conversations each run played, each rule's `breaches` new, fixed and persisting by scenario, the `breach`, `exercised` and `no_breach` comparisons, each counting what it compares with its delta right minus left, the pairs left on ambiguous or can't tell counted separately, and where start snapshots differ in value and where one side alone holds a field |
| `evenwhen.judgings_compared.v1` | Two judgings of one run by different judges (`compare --paired` on two reports of the same run): each side's report, judge and prompt version, the pairs both decided and how many each flagged, each pair only one side flagged with what each side came to and why, and how many pairs only one side decided |
| `evenwhen.reading.v4` | One label, a row of `labels.jsonl`: its pair by `conversation` and `requirement` digest, `value`, `quote`, `omission` or `moments`, `reason`, `reader_kind`, `reader`, `instructions` and `selection`, and, for a judging pass's row, `run` and `page` |
| `evenwhen.reading.v3` | A label that names no `moments`. Nothing writes it, and it's read as `evenwhen.reading.v4` |
| `evenwhen.selection.v1` | One sample: which pairs were chosen and how, a line of `samples.jsonl`: `id`, `chosen`, and `pairs`, each with its `probability`, whether `drawn`, and its `stratum` |
| `evenwhen.readings_given.v4` | What an annotator returns, read by `label --record` |
| `evenwhen.reading_batch.v5` | What a coding agent reads for one rule of a sample |
| `evenwhen.judging_error.v10` | What a package version's judging was measured at, beside the package, written by `calibrate --package`: one entry per judge configuration, its `mutation_score` on what was built, with flags by kind counting those on a moment, injected faults and the unmodified agent, and its `agreement` with each annotator named. Each report judged later reads it |
| `evenwhen.causes.v4` | The cause of each disagreement, a flag labelled no flag or an injected fault not detected, beside the package, written by a person: the pair or the `mutant`, the `cause`, `why`, and the version an input was `fixed_in` |
| `evenwhen.citations.v2` | Where a package's rules are cited from, beside the package, written by its author: each rule's `document`, a reference or the agent's instructions, and `passage`, whole units of that document's text, by its name, outside its fingerprint |
| `evenwhen.approvals.v2` | The operator's approval of each package version, beside the package, written by `approve`: the version's fingerprint, `approved_by` and `approved_at`; and each approval withdrawn, by `approve --withdraw`: `withdrawn_by`, `withdrawn_at` and `why` |
| `evenwhen.version_validation.v10` | A package version's validation, printed by `calibrate --package --json`: its `approval`, `ambiguous`, the rules to clarify, with those on the same words grouped, `labelled_open`, the pairs an annotator labelled ambiguous or can't tell, its `coverage`, its `judging_error`, and each judge configuration's `disagreements`, flags labelled no flag and injected faults not detected, with their causes, each entry and disagreement naming its run by its folder too |
| `evenwhen.costs.v18` | Priced call summary, with the agent's turns counted separately as `agent_side_turns`, the agent's own model calls priced as `agent_model_calls`, and the run's whole model cost, `run_usd` |
| `evenwhen.call_health_report.v5` | Provider-call health report |
| `evenwhen.budget.v4` | A budget: the amount the payer approved, its scope and the date it was approved |
| `evenwhen.grant.v3` | A budget that names its approval date `granted`, read as `evenwhen.budget.v4` |
| `evenwhen.grant.v2` | A budget whose approved amount is `forecast_usd`. It's refused, naming what to change |
