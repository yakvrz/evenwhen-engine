# How a conversation is played

A run needs the package and the credentials its `registration.json` names. The `order_desk`
registration reaches the agent's chat endpoint, and its `set_up` hook creates a fresh customer for
each conversation with the token in `HOOKS_TOKEN`:

```bash
export HOOKS_TOKEN=<the token>
evenwhen run --package order_desk --agent-version order-desk-v1 \
  --out-dir .evenwhen/runs/order_desk/first --max-cost 5
```

The run plays one conversation of each scenario, or `--per-scenario N`. For each conversation,
Evenwhen:

1. creates an account, through the `set_up` hook or `create_account`, called with the attempt's
   session id and the conversation's seed;
2. runs the scenario's body on that account, which calls `brief`;
3. takes the start snapshot;
4. plays the conversation, taking a snapshot after each agent response and at the end, and recording
   every call and the instructions that arrive in a reply or a span;
5. runs every rule on it: on the whole conversation if it ended on its own, or on what came before
   the stop if the test truncated it ([A truncated
   conversation](results.md#a-truncated-conversation)).

## The agent and the simulated user

A written conversation is played in turns: the agent goes first if `agent.py` sets
`AGENT_OPENS = True`, the simulated user otherwise. A spoken one is played on one live audio line,
where neither side waits for the other ([A spoken conversation](#a-spoken-conversation)).

**The agent** is the system under test. Each of its turns is one call of `reply`, or one request to
its registered endpoint, with the messages so far, the attempt's session id, the account and a fresh
`traceparent`. It returns one response: its text, its calls, its instructions, and whether it ended
the conversation ([Reaching the agent](agent.md)).

**The simulated user** is a model playing from the scenario's `brief`. Each turn it gets a system
message that is the same for every scenario, and a user message with the values the brief gives it,
the brief's text, the manner its conversation picked if the package declares `MANNERS`, the
conversation so far, and the shape of its answer: a message, or a stop. Its first answer is never a
stop ([Scenarios](scenarios.md#what-the-simulated-user-sees)). On a call it speaks for itself in its
own live session.

## How a conversation ends

The conversation's `stop_reason` says why it ended, and `stopped_by` whose turn stopped it, `agent`
or `counterpart` (the simulated user):

- `done`: the agent's `Reply` said it's done, or the simulated user's model answered with a stop. A
  stop isn't a message, so it appears nowhere in the conversation a rule reads.
- `repeated`: one side sent the same message three times in a row.
- `turn_limit`: a text conversation reached `--max-turns`, counting both sides. A call is limited by
  `--max-call-seconds` instead.
- `hung_up`: on a call, the simulated user said goodbye and neither side spoke for 3 seconds after
  the agent's answer, or 8 if the agent didn't answer.
- `silence`: on a call, neither side spoke for the voice endpoint's `done_after_silence`. If the
  simulated user was meant to start the call and has said nothing by then, no call happened: the
  attempt fails on Evenwhen's side and is played again.
- `time_limit`: a call lasted `--max-call-seconds`.
- `failed`: a turn failed.
- `snapshot_failed`: a snapshot of your systems failed after the agent replied.

A conversation that ended on its own (`done`, `hung_up`, `silence`) is judged whole. One stopped by a
limit or a repetition, or where an agent turn or a snapshot failed, was truncated by the test and is
judged on what came before the stop. One where a turn failed on Evenwhen's side, or your systems
failed before the agent replied, is played again ([Failures](#failures)).

## A spoken conversation

A package that declares [`speaks`](agent.md#speaks), or a registered voice agent, plays its
conversations as calls: one websocket to the agent per conversation, connected to the simulated
user's own live session ([Configuring the models](models-operated.md)). Evenwhen calls over that
websocket only, never a phone number or SIP address.

1. Evenwhen opens the simulated user's session with its instructions, its brief and the manner, and
   sends it silence from the start, so the session runs on wall time. Once the session has started
   it opens the websocket. The call starts when the agent's `ready` frame arrives.
2. Evenwhen connects the two in real time on one clock. Each side's audio is written to its own
   track as it arrives and sent to the other side as it plays, converted to and from the agent's
   format. Neither waits for the other, so the simulated user can speak while the agent speaks.
3. Each speaker's utterances are detected from its track. An utterance ends after the endpoint's
   `turn_silence`, and each utterance is a turn. The snapshot after an agent utterance is taken as
   it ends.
4. The call ends at the first of: the agent's `done` frame or a close with code 1000, once its audio
   has played; the simulated user hanging up; `done_after_silence` with neither side speaking; or
   `--max-call-seconds`. The number of utterances never ends it.
5. Each track is written as a WAV file under `recordings/`, and the transcriber hears each whole
   track. The turns come from the timing detected in the recording, with words placed into them by
   time ([A spoken conversation](language.md#a-spoken-conversation)): the agent's as the transcriber
   heard them, the simulated user's as its session says it said them ([The words of a
   call](#the-words-of-a-call)). The agent's calls and instructions are those it reported in frames,
   or else those in its spans, each placed by when it was made.

These fail the conversation as the agent's failure: an address or secret header that can't be
read; a websocket that doesn't open; a first frame that isn't `ready` or gives an unsupported
format; a frame outside the protocol; a close before `done` with a code other than 1000; a redirect
on an endpoint with secret headers. The failure says what the websocket returned, with secret values
written `[redacted]`.

These fail it as Evenwhen's failure, and it's played again: a session that can't be opened (the
websocket is then never opened), a session that fails, and a simulated user that was meant to start
the call and said nothing.

A transcriber that returns nothing usable after its retries is tried again on the kept recording 30
seconds later, up to 3 times in all. If every try fails, the conversation fails on Evenwhen's side
and isn't played again, since a new call would reach the same transcriber; `run --resume` plays it
again.

### The words of a call

The agent's words are known only from the recording, so its turns read the transcriber's words. The
simulated user's words are generated, and its live session reports exactly what it said, where a
transcriber can mishear an order number. So the simulated user's turns read the session's words
wherever they played on the line.

The session's report is on its own clock and can hold words that never played, such as the rest of
a reply the agent cut in on. So its words are aligned, in order, to the transcriber's words of the
simulated user's track, as word error rate is counted, ignoring case and punctuation:

- A word paired with a transcribed word, the same or one heard in its place, takes that word's
  times.
- An unpaired word between two paired words of one utterance played between them.
- An unpaired word at the start or end of an utterance played only if the track has at least 0.2
  seconds of speech no transcribed word covers, from half a second before to a second after where
  the session put it. Otherwise it never played and no turn holds it.

A code spelled out, such as "W, seven, one, oh, six", is written as one word, W7106, as the
transcriber writes it.

An utterance reads the session's words where the two line up: at least half the transcriber's words
in it match the report, and at most two in a row have nothing against them. Otherwise it reads the
transcriber's words. Each turn says which it reads in `words_from`, and the row keeps the words in
its `speech`'s `words`. Everything this uses is kept in the run, so `evenwhen recheck` makes the
words again and checks them.

## Failures

A failed turn records its `reason` and whose failure it is, `charged_to`. So does each attempt that
failed and was played again.

- **The agent's failure** (`the agent`): anything `reply` raises, a return that isn't a valid
  `Reply`, and spans that give the turn something JSON can't carry. The conversation is stored as it
  ended and not played again, because the agent may have acted on your systems. It's judged on what
  came before the failure, unless the agent failed before it ever replied, or a call's line never
  opened: then nothing was played, and the report lists it among the conversations not played. A
  turn that fails because of its spans is found only after the conversation finished, so it's judged
  on everything recorded. If no conversation reached its end, the report lists each, and with
  `--no-judge` the run exits 1.
- **Evenwhen's failure** (`Evenwhen`): the simulated user's model is asked up to 3 times for its
  turn, retrying on a malformed answer or a provider error. If none gives a usable turn, the
  conversation is played again from the start under a fresh session id on a fresh account, for at
  most two attempts.
- **Your systems' failure** (`the operator's systems`): a hook, `create_account` or `snapshot` that
  failed or returned something JSON or `RECORDS` doesn't allow, or an account the scenario's body
  left holding something JSON can't carry.
    - Before the agent replied, the attempt is dropped and the conversation played again. If every
      attempt failed this way, the run checks the connection again before another conversation
      ([If the agent can't be reached](#a-conversation-held-and-the-agent-reached-again)).
    - After the agent replied, a failed snapshot ends the conversation with `snapshot_failed`. It's
      stored, not played again, and judged on what came before.
- **The package's failure**: an error in a scenario's body. The conversation isn't played, and the
  report lists the fault under its scenario.
- **An account not removed**: a `delete_account` or `tear_down` that fails changes no result and no
  exit code. The run names each such account at the end, under `environment.accounts_not_removed`
  in `episodes_summary.json` ([Removing the accounts a run
  makes](agent.md#removing-the-accounts-a-run-makes)).

A conversation that fails on both attempts, on Evenwhen's side or on your systems before the agent
replied, is written to `failed_to_run.jsonl` with each attempt's error, and nothing is made up to
replace it. If no planned conversation was played, the run measured nothing and says so.

## Files in a run directory {#what-a-run-keeps}

In these files, `episode` means a conversation and `counterpart` the simulated user.

| File | Contents |
| --- | --- |
| `lineage.json` | what the run was made of: the package, the agent version, the models, the run summary (`receipt`), each judging, the cost, and the path and sha256 of every file. The evidence is recorded once the conversations are played, each report when it's judged. Judging again fails if the evidence doesn't match |
| `package_snapshot.json` | the package as the run used it: its fingerprint and each file's and tool's, each standard it takes rules from, the words for the agent and the simulated user, each rule's name, statement and section, and each scenario's name, situation and source |
| `registration.json` | a copy of the package's [registration](agent.md#registrationjson), if it has one, with the addresses the run reached and credentials by name only |
| `planned_episodes.jsonl` | the conversations the run plays, each with its id, scenario and number |
| `episodes.jsonl` | every conversation as played: its `episode` id, `session_id`, `scenario`, `account`, `brief`, `manner`, `status`, `stop_reason`, `stopped_by`, `latency_ms`, its `failed_attempts`, its count of `snapshots`, and its `turns`. Each turn has its `sender`, `status`, `text`, `calls`, `done` and `latency_ms`, the `traceparent` on the agent's turns, and `charged_to` and `reason` on a failed turn. Each call has its `name`, `arguments`, `result`, `error` and `via` |
| `snapshots.jsonl` | every snapshot, each with its conversation, its point (`start`, `after_turn` with the turn it follows, or `end`) and the records |
| `snapshots/` | each attempt's own snapshots: `<conversation>__attempt_<n>.jsonl` |
| `recordings/` | each spoken attempt's two tracks: `<conversation>__attempt_<n>.agent.wav` and `<conversation>__attempt_<n>.counterpart.wav`, each listed with its sha256 and length in the row's `speech` |
| `failed_to_run.jsonl` | the conversations that failed on every attempt, with each attempt's error and whose failure it is |
| `episodes_summary.json`, `episodes_summary.md` | a summary of playing: the `agent_version`, turns and failures, and the agent's `calls` (`declared_tools`, how many were `reported`, `by_channel`, `in_spans_without_arguments_or_results`, `spans_outside_any_turn`, `spans_after_their_episode`, `naming_no_declared_tool`, `declared_tools_never_called`); the simulated user's `model` and settings; the counts; the conversations that `faulted`; and the `accounts_not_removed` |
| `model_fidelity.json` | a code check on the simulated user's model: each message that repeats the agent's message before it word for word |
| `connection_pool_log.jsonl` | the pooled HTTP connections to the model provider, sampled as each conversation completes |
| `answers.json` | every answer a judging model gave, under its stage and its prompt, so judging again pays only for prompts not yet answered. A pass appends each answer to `.answers.jsonl` as it arrives |
| `report.json`, `report.md` | the judged run |
| `report.<judge>.json`, `report.<judge>.md` | a judging with another judge or a changed package, or the second pass's sample of the judge's flags, beside the run's own report. `<judge>` is the model id, percent-encoded, followed by `+reasoning-<effort>` if the judge reasons and `+selection-<id>` for a sample. Given a run directory, `show`, `report` and `compare` read the latest whole report, never a sample's |
| `labels.jsonl`, `samples.jsonl` | the second pass's answers and the samples of flags it was asked about |
| `set_aside/` | each report that `judge --requirements` moved aside instead of overwriting, because it was judged under another package version, other models or another version of Evenwhen, with its rendering: `<began>.<report>`, `<began>` in UTC without separators. Judging the run again reads each rule's last judging from these ([Judging again](results.md#judging-again)). `run --resume` removes them with the run's reports |
| `pass_estimates.jsonl` | one line per completed pass: each judging stage's projected dollars and the routing session its calls went under, which later estimates compare with what was billed |
| `call_logs/` | one log per role: `agent.jsonl`, every call of `reply`, counted and never priced; `counterpart.jsonl`, every call of the simulated user's model, or on a call each live session; `judge.jsonl`; `brief_check.jsonl`; and on a spoken run `transcriber.jsonl` |
| `.attempts.jsonl` | each attempt a pass began, so `run --resume` numbers its attempts after them |
| `.run.lock`, `.lineage.json.lock` | lock files. `run`, `run --resume` and `judge` hold the run's lock for their whole pass |

### If the agent can't be reached {#a-conversation-held-and-the-agent-reached-again}

A conversation counts as held once the agent has replied at least once. The run checks the
connection again before starting another conversation when the agent never replied in one (its
connection was refused, every turn failed, or on a call it never spoke), or when every attempt at a
conversation failed on your systems before the agent replied.

It checks as `validate --connect` does: it creates an account, then reaches the agent the way the
run does. If the check passes, the run goes on. If it fails, the run starts no more conversations,
lets those in progress finish, and writes what finished as a complete run. Its run summary's
`unreachable` says what failed and how many planned conversations weren't played. The run judges
nothing and exits 1. Once that's fixed, `run --resume` plays the rest, and again any conversation
that failed before the agent replied.

### If a run reaches its deadline

`run` and `judge` stop at `deadline_seconds` under `[limits]` in the profile, 1800 by default. A run
stopped by its deadline keeps the conversations that finished and nothing from those in progress:
a pass stores its attempts' snapshots and recordings under `.staged/` and moves them in only once
they're recorded, and a call that returns more than 20 seconds after the deadline isn't in any call
log. The run summary's `deadline` says how many planned conversations weren't played, and
`run --resume` plays them into the same files. Once a few conversations have finished, the run
prints when the playing will end at its pace and, if that's past the deadline, the
`deadline_seconds` it needs.

A run that reaches its `--max-cost` stops too, keeping what it paid for.

### Other commands that write into a run

Only `run`, `run --resume` and `judge` write into a run. `verify` and `recheck` finish publishing
a pass that stopped part way through writing its files, if the run can be written, and otherwise
only read. `show`, `report`, `compare` and `calibrate` only read it: `report` and `compare` write to
the directory you name.

### What needs a fresh run

A run's files are evidence from one package, agent version, model configuration and prompt version.
Changing what plays the conversations needs a fresh run: the scenarios, `agent.py`,
`environment.py`, the agent version or the simulated user's model. A changed rule, another judge or
another reasoning effort can be judged over the same conversations with `judge`, and its report sits
beside the run's own.
