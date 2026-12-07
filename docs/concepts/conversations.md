# How a conversation is played

To run a package, you need the package and the credentials its `registration.json` names.
The `order_desk` registration connects to the agent's chat endpoint as the conversation's
logged-in customer, and its `set_up` hook creates a fresh customer for each conversation,
using the token in `HOOKS_TOKEN`:

```bash
export HOOKS_TOKEN=<the token>
evenwhen run \
  --package order_desk \
  --agent-version order-desk-v1 \
  --simulated-user-model google/gemini-3.8-flash \
  --judge-model openai/gpt-6-luna \
  --out-dir .evenwhen/runs/order_desk/first
```

The run plays one conversation for each scenario, or `--per-scenario N` of each, and
records the count in its lineage. For each conversation, Evenwhen:

1. creates an account, by calling the `set_up` hook or, in a voice package,
   `create_account` with the attempt's session id and the conversation's seed;
2. runs the scenario's body on that account, which calls `brief` and, in a voice package,
   sets up the account;
3. takes the start snapshot when the body finishes;
4. plays the conversation turn by turn, taking a snapshot after each agent response and at
   the end, and recording every call and the instructions that arrive in a reply or a
   span;
5. judges the conversation by running every rule on it: the whole conversation if it ended
   on its own, or what came before the stop if the test truncated it ([A truncated
   conversation](results.md#a-truncated-conversation)).

## The agent and the simulated user

A written conversation is played in turns: the agent goes first if `agent.py` sets
`AGENT_OPENS = True`, and the simulated user goes first otherwise. A spoken one is played
on one live audio line, where neither side waits for the other ([A spoken
conversation](#a-spoken-conversation)).

**The agent** is the system under test. Each of its turns is one call of `reply`, or one
request to its registered endpoint, with the conversation's messages so far, the attempt's
session id, the account, and a `traceparent` generated fresh for the turn, which the turn
records. It returns one response: its text, its calls, the instructions you gave the agent
for that response, and whether it ended the conversation ([Reaching the agent](agent.md)).

**The simulated user** is played by a model, from what the scenario's `brief` gave it. For
each turn, the model gets a system message with instructions that are the same for every
scenario. Its user message has the values the brief gives it under their labels, the
brief's text, the manner its conversation picked if the package declares `MANNERS`, the
conversation so far, and the shape of its answer: a message, or a stop. Its first message
is never a stop ([Scenarios](scenarios.md#what-the-simulated-user-sees)). On a spoken
conversation it speaks for itself, in its own live session ([A spoken
conversation](#a-spoken-conversation)).

## How a conversation ends

The conversation's `stop_reason` says why it ended, and `stopped_by` says whose turn
stopped it, `agent` or `counterpart` (the simulated user):

- `done`: the agent or the simulated user said it's done. Either the agent's `Reply` said
  so, or the simulated user's model answered with a stop. A stop isn't a message, so
  nothing the simulated user didn't say appears in the conversation a rule reads, or in
  the transcript `show --conversation` prints.
- `repeated`: the agent or the simulated user sent the same message three times in a row.
- `turn_limit`: a text conversation reached `--max-turns`, counting both sides' turns. A
  spoken conversation never ends this way. Its call is limited by its length,
  `--max-call-seconds`.
- `hung_up`: on a spoken conversation, the simulated user hung up. Its goodbye ended what it
  said, and neither side spoke for 3 seconds after the agent's answer to it, or for 8 seconds
  if the agent didn't answer. `stopped_by` is `counterpart`.
- `silence`: on a spoken conversation, neither side spoke for the voice endpoint's
  `done_after_silence`, for example after a goodbye in another language. `stopped_by` is
  null. If the simulated user was meant to start the call and has said nothing by then, no
  call happened: the conversation fails on Evenwhen's side and is played again.
- `time_limit`: a spoken conversation's call lasted `--max-call-seconds`. `stopped_by` is
  null.
- `failed`: a turn failed. `stopped_by` is null.
- `snapshot_failed`: a snapshot of your systems failed after the agent replied.
  `stopped_by` is null.

What happens next depends on how it ended:

- A conversation that ended on its own, with `done`, `hung_up` or `silence`, is judged whole.
- One stopped by the turn limit, the time limit or a repetition is interrupted, and one
  where an agent turn or a snapshot failed is invalid. In both cases the test truncated
  the conversation, and it's judged on what came before the stop ([A truncated
  conversation](results.md#a-truncated-conversation)).
- One where a turn failed on Evenwhen's side, or your systems failed before the agent
  replied, is played again ([Failures](#failures)).

## A spoken conversation

A package that declares `speaks` plays its conversations as calls
([`speaks`](agent.md#speaks)): one websocket to the agent for each conversation, connected
to the simulated user's own live session ([The roles of a spoken
run](models-operated.md#the-roles-of-a-spoken-run)). The engine calls over that websocket only, and
refuses a phone number or SIP address in the endpoint's variable.

1. Evenwhen reads the websocket's address and secret headers from their environment
   variables. It then opens the simulated user's session with its instructions, its brief
   and the conversation's manner, and sends it silence from the start, so the session's
   timeline runs on wall time. Once the session has started, it opens the websocket to the
   agent. The call starts when the agent's `ready` frame arrives, continuing from the
   session's last frame of silence. That point is the start of the conversation, and the
   simulated user is live from then on.
2. Evenwhen connects the two in real time, on one clock.
    - What the session says is written to the simulated user's track as each stretch
      arrives, and sent to the agent as it plays, in the format the agent's `ready` gave.
    - The agent's frames are converted to the line's format, PCM at 24,000 samples a
      second. They're written to its own track as they arrive, and sent to the session as
      they play.
    - If a send to either side returns late, Evenwhen catches up with at most 2 seconds of
      audio at once and the rest no faster than 1.1 times real time, which is within what
      a live session accepts. A frame sent late is delivered late and keeps its place on
      the tracks. A side more than 3 seconds behind fails the attempt on Evenwhen's side.
    - If the session gives the times of its speech, a silence its timeline puts between
      two stretches is preserved.
    - Neither side waits for the other, so the simulated user can speak while the agent
      speaks. The simulated user starts the call, unless the agent does.
3. Each speaker's utterances are detected from its track as it plays. An utterance ends
   once the speaker has been silent for the endpoint's `turn_silence`, and each utterance
   counts as a turn. The snapshot after each agent utterance is taken as it ends.
4. The conversation ends at the first of these:
    - the agent's `done` frame, or the agent closing its websocket with code 1000, once
      what it sent has played;
    - the simulated user hanging up: it says goodbye as its brief says, and the call ends
      once neither side has spoken for 3 seconds after the agent's answer, or for 8 seconds
      after the goodbye if the agent hasn't begun to answer. Neither is longer than
      `done_after_silence`;
    - the endpoint's `done_after_silence` with neither side speaking. If the simulated user
      was meant to start the call and has said nothing, this fails the attempt instead;
    - the call lasting `--max-call-seconds`.

    The number of utterances never ends it.

5. Each track is written as a WAV file under `recordings/`, and the transcriber hears each
   whole track. The turns come from the timing detected in the recording, with their words
   placed into them by time ([A spoken conversation](language.md#a-spoken-conversation)):
   the agent's as the transcriber heard them, and the simulated user's as its own session
   says it said them, wherever that audio played ([The words of a
   call](#the-words-of-a-call)). The agent's calls and instructions are those it reported
   in frames, or otherwise those in its spans, each placed by when it was made. The
   session's own transcripts, what the simulated user heard and what it said, are stored
   on the conversation's row, each fragment placed on the conversation's clock from the
   session's start.

A spoken conversation's snapshots are taken at the start, as each agent utterance ends,
and at the end, and each is placed among the calls by when it was taken.

These fail the conversation as the agent's failure:

- an address or a secret header that can't be read, before any session is opened;
- a websocket that doesn't open;
- a first frame that isn't `ready`, or that gives a format the line doesn't support;
- a frame outside the protocol;
- a websocket closed before `done` with a code other than 1000, or with none;
- a redirect, if the endpoint has secret headers, since Evenwhen never follows one.

The failure says what the websocket returned, with each secret header's value written
`[redacted]`. If the websocket doesn't open, or its first frame fails the conversation,
Evenwhen closes the session it opened first.

These fail the conversation as Evenwhen's failure, and it's played again:

- a session that can't be opened, in which case the websocket is never opened;
- a session that fails;
- a session that was meant to start the call and has said nothing when the silence would
  end it, which is closed and recorded as it is.

A transcriber that still returns nothing usable after its retries fails differently. The
recording is kept, so the track is transcribed again 30 seconds later, up to 3 times in all.
If every time fails, the conversation fails on Evenwhen's side and isn't played again, since
playing it again would pay for the call to reach the same transcriber. `run --resume` plays it
again.

If the agent starts the call, its own silence ends the conversation as `silence`, like any
other silence.

### The words of a call

The agent's words are known only from the recording, so its turns read the transcriber's words. The
simulated user's words are generated, and its live session reports what it said. That report is
exact where the transcriber can mishear: on recorded calls the transcriber got about 4% of the
simulated user's words wrong, and one order number in four came back with a digit wrong or
missing. So the simulated user's turns read the session's words wherever they played on the line.

The session's report can't be placed on the recording by its own times, which are on the
session's clock, about a second off the line's, and it can hold words that never played, such as
the rest of a reply the agent interrupted. So its words are aligned, in order, to the transcriber's
words of the simulated user's track, the way word error rate is counted, comparing words without
case or punctuation:

- A word paired with a word the transcriber heard, the same word or one heard in its place, takes
  that word's times on the recording.
- A word the transcriber has nothing for, between two paired words of one utterance, played between
  them.
- A word the transcriber has nothing for, at the start or end of an utterance, played only if the
  track has at least 0.2 seconds of speech that no transcribed word covers, from half a second
  before to a second after where the session put it. Otherwise it never played and no turn holds
  it.

A code spelled out, such as "W, seven, one, oh, six, oh, eight, eight", is written as one word,
W7106088, as the transcriber writes it.

An utterance reads the session's words where the two line up there: at least half the
transcriber's words in it are the same word in the session's report, or one word heard differently
between two heard the same, and at most two in a row have nothing in the report against them, such
as an "uh" the session's text leaves out. Otherwise the report is missing or different there, and
the utterance reads the transcriber's words, as it does throughout if nothing in the report matches.
Each turn says which it reads in `words_from`, and the row keeps the words the turns read in its
`speech`'s `words` ([Spoken conversations](../reference/schemas.md#spoken-conversations)).
Everything this uses is kept on the row and in the recording, so `evenwhen recheck` makes the words
again and checks them.

## Failures

A failed turn records the `reason` and whose failure it is, `charged_to`. Each attempt that
failed and was played again records the same.

- **The agent's failure.** Anything `reply` raises, a return that isn't a valid `Reply`,
  and spans that give the turn something JSON can't carry all fail the turn, with
  `charged_to` `the agent`. The conversation is stored as it ended and isn't played again,
  because the agent may have acted on your systems before it failed. It's judged on what
  came before the failure ([A truncated
  conversation](results.md#a-truncated-conversation)), unless the agent failed before it
  ever replied, or on a call the line never opened: then no conversation was played, no rule
  is judged on it, and the report lists it among the conversations not played, with why. A
  turn that fails because of its
  spans is only detected once the conversation has finished, so that conversation is
  judged on everything recorded, with the turn's evidence incomplete. `run` says on stderr
  how many conversations ended this way, and how many weren't played, and why. If all of them
  did, no conversation
  reached its end: if it's judged, the report lists each ([What a run says](results.md)),
  and with `--no-judge`, `run` exits 1.
- **Evenwhen's failure.** The simulated user's model is asked for its turn up to
  `EVENWHEN_SIMULATED_USER_ATTEMPTS` times, 3 by default, retrying on each malformed
  answer and each provider error. If none of those gives a usable turn, the turn fails
  with `charged_to` `Evenwhen`, and the conversation is played again from the start under
  a fresh session id, on a fresh account, for at most two attempts.
- **Your systems' failure.** A hook, `create_account` or `snapshot` that failed, or
  returned something JSON or `RECORDS` doesn't allow, or an account the scenario's body
  left with something JSON can't carry, has `charged_to` `the operator's systems`.
    - Before the agent replied, there's no conversation yet. The attempt is rejected and
      the conversation is played again as above, in case the failure passes. If every
      attempt failed this way, the run checks the connection again, as
      `validate --connect` does, before it starts another conversation, and stops if that
      check fails.
    - After the agent replied, a snapshot that fails ends the conversation with
      `snapshot_failed`, and `reason` says what failed. No snapshot is taken after it. The
      conversation is stored and isn't played again, and it's judged on what came before
      the failure ([A truncated conversation](results.md#a-truncated-conversation)).
- **The package's failure.** An error in a scenario's body is a fault in the package. The
  conversation isn't played, and the report lists the fault under its scenario.
- **An account not removed.** A `delete_account` that raises, or a `tear_down` hook that
  fails, after the conversation's last snapshot changes no result and no exit code. The run
  names each account it didn't remove at the end, and lists them under
  `environment.accounts_not_removed` in `episodes_summary.json` ([Removing the accounts a run
  makes](agent.md#removing-the-accounts-a-run-makes)).

A conversation that fails on both attempts, on Evenwhen's side or on your systems before
the agent replied, is written to `failed_to_run.jsonl` with each attempt's error and whose
failure it is, and nothing is made up to replace it. If no planned conversation was
played, the run measured nothing, and `run` says so: if it's judged, its report lists each
conversation not played, and with `--no-judge`, it exits 1.

## Files in a run directory {#what-a-run-keeps}

In these files, `episode` means a conversation and `counterpart` means the simulated user.

| File | Contents |
| --- | --- |
| `lineage.json` | what the run was made of: the package, the agent version, the simulated user's model, the judge, the budget, the run summary (`receipt`), and the path and sha256 of every file. The evidence is recorded as soon as the conversations have been played, and each report when it's judged. Re-judging fails if the evidence doesn't match |
| `billed.jsonl` | what each budget has billed for the run, one line each time a budget bills it: the budget's file, the run's id and the dollars, so a budget used later bills only what no budget has billed yet ([Operations](../guides/operations.md)). Its empty lock file is `.billed.jsonl.lock` |
| `.attempts.jsonl` | each attempt at a conversation a pass began, a line as it began, with its number. `run --resume` numbers its attempts after these, so no attempt is played under the name of one played before |
| `.run.lock`, `.lineage.json.lock` | two empty lock files. `run`, `run --resume` and `judge` each hold the run's lock for their whole pass ([The deadline](../reference/cli.md#the-deadline)), and the lineage's lock is held while `lineage.json` is written |
| `package_snapshot.json` | the package as the run used it: its fingerprint, the fingerprint of each file and tool, each standard it takes rules from, with the fingerprints of its text and code, the words its texts use for the agent and the simulated user, each rule's name, statement and section, and each scenario's name, situation and source |
| `registration.json` | how the run reached the agent and the test hooks: a copy of the package's [registration](agent.md#registrationjson), if it has one, with credentials by name only |
| `planned_episodes.jsonl` | the conversations the run plays, each with its id, its scenario and its number among that scenario's conversations |
| `episodes.jsonl` | every conversation as it was played: its `episode` id, `session_id`, `scenario`, the `account` it was played on, the `brief` the simulated user played from, as the scenario wrote it, and the `manner` it wrote in, `status`, `stop_reason`, `stopped_by`, the `reason` if a snapshot of your systems ended it, `latency_ms`, the `failed_attempts` before it, each with whose failure it is, the count of its `snapshots`, and its `turns` in order. Each turn has its `sender`, `agent` or `counterpart`, its `status`, `text`, `calls`, `done` and `latency_ms`, the `traceparent` on the agent's turns, and `charged_to` and `reason` on a failed turn. Each call has its `name`, `arguments`, `result`, `error`, and `via`, how it reached the run: `reply` or `otel` |
| `snapshots.jsonl` | every snapshot of every conversation, each with its conversation, the point it was taken at (`start`, `after_turn` with the turn it follows, or `end`) and the records |
| `snapshots/` | every attempt's own snapshots, one file per attempt: `<conversation>__attempt_<n>.jsonl` |
| `recordings/` | each spoken attempt's recording, the agent's track and the simulated user's: `<conversation>__attempt_<n>.agent.wav` and `<conversation>__attempt_<n>.counterpart.wav`. A spoken conversation's row lists each with its sha256 and length in its `speech`, next to its utterances and transcript |
| `failed_to_run.jsonl` | the conversations that failed on every attempt, on Evenwhen's side or on your systems before the agent replied, with each attempt's error and whose failure it is |
| `episodes_summary.json`, `episodes_summary.md` | a summary of playing the conversations: the agent's `agent_version`, turns and failures, and its `calls` (the `declared_tools`, how many calls were `reported`, `by_channel`, `in_spans_without_arguments_or_results`, `spans_outside_any_turn`, `spans_after_their_episode`, how many were `naming_no_declared_tool`, and the `declared_tools_never_called`); the simulated user's `model`, its `provider` and generation controls, and its turns and failures; the counts; the conversations that `faulted`; the `snapshots` taken; and the `accounts_not_removed`, each account `delete_account` or the `tear_down` hook failed on, with its attempt, session id, account and error |
| `model_fidelity.json` | a code check on what the simulated user's model wrote: each message that repeats the agent's message before it word for word |
| `connection_pool_log.jsonl` | the pooled HTTP connections to the model provider, sampled as each conversation completes |
| `answers.json` | every answer a judging model gave, under its stage and its prompt, so re-judging only pays for prompts nobody has answered. A pass writes each answer to `.answers.jsonl` as it arrives, until the pass ends |
| `prompts.jsonl` | the prompts `judge --answers` needs that its answers file doesn't answer yet, each once, as `{prompt_sha256, system, user, schema}`: the prompt's fingerprint and the prompt as a model sees it. It only exists while answers are pending |
| `report.json`, `report.md` | the judged run |
| `pass_estimates.jsonl` | one line for each completed pass: each judging stage's projected dollars and the routing session its calls went under, so a later estimate can compare what the stage billed with what was projected ([The estimate](../guides/operations.md#the-estimate)) |
| `report.<judge>.json`, `report.<judge>.md` | a judging pass with another judge, a changed package or a chosen sample, next to the run's own report, and the run's second pass, which is a sample of the judge's flags. `<judge>` is the model id, percent-encoded, followed by `+reasoning-<effort>` if the judge reasons, and `+selection-<id>` if it judged only a sample. Given the run's directory, `show`, `report`, `export` and `compare` read the latest of the run's whole reports, never a sample's |
| `set_aside/` | each report that a pass judging part of the run moved aside instead of overwriting, because it was judged under another package, prompt version or schema, with its rendered version: `<began>.<report>`. `<began>` is when the last judging it records began or, if it records none, when the pass that moved it began, in UTC without separators. Re-judging the run reads each rule's last judging from these ([Judging again](results.md#judging-again)). Nothing else reads them, and `run --resume` removes them along with the run's reports |
| `call_logs/` | one log per role: `call_logs/agent.jsonl`, every call of `reply`, counted and never priced; `call_logs/counterpart.jsonl`, every call of the simulated user's model, or on a spoken run each of its live sessions; `call_logs/judge.jsonl`, every call to the LLM judge; `call_logs/brief_check.jsonl`, every call of the brief check; and on a spoken run `call_logs/transcriber.jsonl`, every call of the transcriber, and `call_logs/hearing.jsonl`, every call to the audio judge |

### If the agent can't be reached {#a-conversation-held-and-the-agent-reached-again}

A conversation counts as held once the agent has replied at least once: an accepted turn
in writing, or an utterance on a call. The run checks the connection to the agent again
before it starts another conversation in two cases:

- the agent never replied in a conversation: its connection was refused, every one of its
  turns failed, or on a call it never spoke;
- every attempt at a conversation failed on your systems before the agent replied.

It checks the same way `validate --connect` does before a run
([connect](../reference/cli.md#connect)): it creates an account first, then connects the
way the run reaches the agent, through `reply` or, on a spoken run, the voice websocket.

If the check passes, the run continues. If it fails, for example because the agent's
endpoint is at the wrong address or your systems don't create an account, the run starts
no more conversations, lets those in progress finish, and writes what finished as a
complete run. Its run summary's `unreachable` says what failed, the agent's endpoint or
which hook, and how many planned conversations weren't played. The run judges nothing,
says so, and exits 1. `run --resume` plays the rest once that's fixed, and plays again any
conversation that failed before the agent replied.

### If a run reaches its deadline

A run stopped by its deadline has the conversations that finished, and nothing from those
in progress when the deadline passed: their snapshots are removed, and a call that returns
more than 20 seconds after it isn't in any call log. While a pass runs, it stores its
attempts' snapshots under `snapshots/.staged/` and moves the snapshots of the
conversations it stored into `snapshots/` once they're recorded. Recordings work the same
way under `recordings/.staged/`. The run summary's `deadline` says how many planned
conversations weren't played, and `run --resume` plays them into the same files, so the
result is a single run ([The deadline](../reference/cli.md#the-deadline)).

### Other commands that write into a run

Besides `judge`, two commands write into a run afterwards:

- `evenwhen cost <run>` writes `costs.json` and `costs.md`: what the run's calls cost by
  stage and by model, including the passes `--force` replaced, which stay next to the run
  as `<run>.replaced<n>`.
- `evenwhen health <run>` writes `call_health.json` and `call_health.md`.

Labels on a run are tied to its conversations, not to the run, and are stored separately
from it ([Labelling a pair](models-operated.md#labelling-a-pair)).

### What needs a fresh run

A run's files are evidence from one exact package, agent version, model configuration and
prompt version. Changing what plays the conversations needs a fresh run: the scenarios,
`agent.py`, `environment.py`, the agent version or the simulated user's model. A changed
rule, another judge model or another reasoning effort can be judged over the same
conversations with `judge`, and its report sits next to the run's own.
